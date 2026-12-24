"""Named traffic-signal rewards for simulation and offline decision replay."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from math import fsum, isfinite
from statistics import pvariance
from types import MappingProxyType

from .reward_catalog_measurements import RewardMeasurements, number
from .rewards import queue_squared, queue_sum, queue_with_incentive, total_delay

HISTORICAL = "Archived VISSIM controller"
VEHICLE_STUDY = "Cabrejas Egea et al. (2020), arXiv:2008.11634"
MODAL_STUDY = "Cabrejas Egea and Connaughton (2020), arXiv:2010.08819"
PROPOSED = "Project reward variant"

Evaluator = Callable[[RewardMeasurements, Mapping[str, float]], float]


@dataclass(frozen=True, slots=True)
class RewardParameter:
    default: float | None
    minimum: float = 0.0
    maximum: float | None = None
    positive: bool = False

    def resolve(self, value, name):
        if value is None:
            raise ValueError(f"Provide a value for parameter {name!r}")
        value = number(value, name, positive=self.positive)
        if value < self.minimum or (self.maximum is not None and value > self.maximum):
            raise ValueError(f"{name} is outside its allowed range")
        return value


@dataclass(frozen=True, slots=True)
class RewardSpec:
    name: str
    source: str
    equation: str
    required_fields: frozenset[str]
    positive_fields: frozenset[str]
    parameters: Mapping[str, RewardParameter]
    _evaluate: Evaluator = field(repr=False, compare=False)

    def _parameters(self, supplied):
        unknown = set(supplied) - self.parameters.keys()
        if unknown:
            raise ValueError(f"Unknown parameters for {self.name}: {', '.join(sorted(unknown))}")
        return {
            name: parameter.resolve(supplied.get(name, parameter.default), name)
            for name, parameter in self.parameters.items()
        }


def _spec(name, source, equation, required_fields, evaluate, *, positive_demand=False, **parameters):
    return RewardSpec(
        name, source, equation, frozenset(required_fields.split()),
        frozenset({"demand"}) if positive_demand else frozenset(),
        MappingProxyType(parameters), evaluate,
    )


def _by_demand(reward, demand):
    if demand <= 0:
        raise ValueError("Dividing by demand requires a positive demand estimate")
    return reward / demand


def _speed(measurements):
    if measurements.vehicle_count == 0:
        return 0.0
    return measurements.normalized_speed_sum / measurements.vehicle_count


def _vehicle_delta(measurements):
    return fsum(measurements.previous_queues) - fsum(measurements.queues)


def _pedestrian_delta(measurements):
    return fsum(measurements.previous_pedestrian_queues) - fsum(measurements.pedestrian_queues)


def _modal(vehicle, pedestrian, parameters):
    pedestrian_weight = parameters["pedestrian_weight"]
    return (1 - pedestrian_weight) * vehicle + pedestrian_weight * pedestrian


_MODAL_WEIGHT = RewardParameter(0.5, maximum=1.0)
_REQUIRED_POSITIVE = RewardParameter(None, positive=True)
_BONUS = RewardParameter(10.0)
_PENALTY = RewardParameter(1.0)


_FAIR = "Raeis and Leon-Garcia (2021), arXiv:2107.10146"
_MOMENTUM = "Mundane, Manoharan and Singh (2026), arXiv:2605.29693"

_BASE_SPECS = (
    _spec("delay_fairness", _FAIR, "(4), stopped vehicles at the sampling instant",
          "queues stopped_age_sum_s",
          lambda m, p: -(fsum(m.queues) + p["alpha"] * (2*m.stopped_age_sum_s - fsum(m.queues))),
          alpha=RewardParameter(1.0)),
    _spec("throughput_fairness", _FAIR, "(10), supply the running imbalance from (9)",
          "queues fairness_deviation_abs",
          lambda m, p: -fsum(m.queues) - p["beta"] * m.fairness_deviation_abs,
          beta=RewardParameter(1.0)),
    _spec("mean_momentum", _MOMENTUM, "(2), class masses in kg",
          "momentum_kg_m_s vehicle_count",
          lambda m, p: m.momentum_kg_m_s / m.vehicle_count if m.vehicle_count else 0.0),
    _spec("unit_mass_speed", _MOMENTUM, "(2), unit mass",
          "speed_sum vehicle_count",
          lambda m, p: m.speed_sum / m.vehicle_count if m.vehicle_count else 0.0),
    _spec("queue_sum", HISTORICAL, "Negative sum of approach queues", "queues",
          lambda m, p: queue_sum(m.queues)),
    _spec("queue_squared", HISTORICAL, "Negative sum of squared approach queues", "queues",
          lambda m, p: queue_squared(m.queues)),
    _spec("queue_with_incentive", HISTORICAL, "Negative queues plus bonus per empty approach",
          "queues", lambda m, p: queue_with_incentive(m.queues, bonus=p["bonus"]), bonus=_BONUS),
    _spec("total_delay", HISTORICAL, "Negative native delay with missing readings scoring zero",
          "", lambda m, p: total_delay(m.delay)),

    _spec("queue_length", VEHICLE_STUDY, "(3), thesis (6.3)", "queues",
          lambda m, p: queue_sum(m.queues)),
    _spec("queue_total_squared", VEHICLE_STUDY, "(4), thesis (6.4)", "queues",
          lambda m, p: -(fsum(m.queues) ** 2)),
    _spec("delta_queue", VEHICLE_STUDY, "(5), thesis (6.5)", "queues previous_queues",
          lambda m, p: _vehicle_delta(m)),
    _spec("wait_time", VEHICLE_STUDY, "(6), thesis (6.6)", "wait_seconds",
          lambda m, p: -m.wait_seconds),
    _spec("delta_wait_time", VEHICLE_STUDY, "(7), thesis (6.7)",
          "wait_seconds previous_wait_seconds", lambda m, p: m.previous_wait_seconds - m.wait_seconds),
    _spec("wait_time_ad", VEHICLE_STUDY, "(8), thesis (6.8)", "wait_seconds demand",
          lambda m, p: _by_demand(-m.wait_seconds, m.demand), positive_demand=True),
    _spec("time_lost", VEHICLE_STUDY, "(9), thesis (6.9)", "time_loss_seconds",
          lambda m, p: -m.time_loss_seconds),
    _spec("delta_time_lost", VEHICLE_STUDY, "(10), thesis (6.10)",
          "time_loss_seconds previous_time_loss_seconds",
          lambda m, p: m.previous_time_loss_seconds - m.time_loss_seconds),
    _spec("time_lost_ad", VEHICLE_STUDY, "(11), thesis (6.11)", "time_loss_seconds demand",
          lambda m, p: _by_demand(-m.time_loss_seconds, m.demand), positive_demand=True),
    _spec("average_speed", VEHICLE_STUDY, "(12), thesis (6.12)",
          "normalized_speed_sum vehicle_count", lambda m, p: _speed(m)),
    _spec("average_speed_ad", VEHICLE_STUDY, "(13), thesis (6.13)",
          "normalized_speed_sum vehicle_count demand", lambda m, p: _speed(m) * m.demand),
    _spec("throughput", VEHICLE_STUDY, "(14), thesis (6.14)", "throughput",
          lambda m, p: m.throughput),

    _spec("modal_queue_length", MODAL_STUDY, "(8), thesis (7.7)", "queues pedestrian_queues",
          lambda m, p: queue_sum(m.queues) + queue_sum(m.pedestrian_queues)),
    _spec("modal_queue_total_squared", MODAL_STUDY, "(9), thesis (7.8)", "queues pedestrian_queues",
          lambda m, p: -(fsum(m.queues) ** 2 + fsum(m.pedestrian_queues) ** 2)),
    _spec("modal_queue_pln", MODAL_STUDY, "(10), thesis (7.9), printed equation",
          "queues pedestrian_queues duration_seconds",
          lambda m, p: queue_sum(m.queues) / m.duration_seconds + queue_sum(m.pedestrian_queues)),
    _spec("modal_delta_queue", MODAL_STUDY, "(11), thesis (7.10)",
          "queues previous_queues pedestrian_queues previous_pedestrian_queues",
          lambda m, p: _vehicle_delta(m) + _pedestrian_delta(m)),
    _spec("modal_delta_queue_pln", MODAL_STUDY, "(12), thesis (7.11), printed equation",
          "queues previous_queues pedestrian_queues previous_pedestrian_queues duration_seconds",
          lambda m, p: (_pedestrian_delta(m) - _vehicle_delta(m)) / m.duration_seconds),
    _spec("modal_wait_time", MODAL_STUDY, "(13), thesis (7.12)",
          "wait_seconds pedestrian_wait_seconds",
          lambda m, p: -_modal(m.wait_seconds, m.pedestrian_wait_seconds, p),
          pedestrian_weight=_MODAL_WEIGHT),
    _spec("modal_delta_wait_time", MODAL_STUDY, "(14), thesis (7.13)",
          "wait_seconds previous_wait_seconds pedestrian_wait_seconds previous_pedestrian_wait_seconds",
          lambda m, p: _modal(m.previous_wait_seconds - m.wait_seconds,
                              m.previous_pedestrian_wait_seconds - m.pedestrian_wait_seconds, p),
          pedestrian_weight=_MODAL_WEIGHT),
    _spec("modal_wait_time_ad", MODAL_STUDY, "(15), thesis (7.14)",
          "wait_seconds pedestrian_wait_seconds demand",
          lambda m, p: _by_demand(-_modal(m.wait_seconds, m.pedestrian_wait_seconds, p), m.demand),
          pedestrian_weight=_MODAL_WEIGHT, positive_demand=True),
    _spec("modal_delay", MODAL_STUDY, "(16), thesis (7.15)",
          "entry_time_loss_seconds pedestrian_wait_seconds",
          lambda m, p: -_modal(m.entry_time_loss_seconds, m.pedestrian_wait_seconds, p),
          pedestrian_weight=_MODAL_WEIGHT),
    _spec("modal_delta_delay", MODAL_STUDY, "(17), thesis (7.16) sensor-entry window",
          "entry_time_loss_seconds previous_entry_time_loss_seconds pedestrian_wait_seconds "
          "previous_pedestrian_wait_seconds",
          lambda m, p: _modal(m.previous_entry_time_loss_seconds -
                              (m.entry_time_loss_seconds - m.previous_entry_time_loss_seconds),
                              m.previous_pedestrian_wait_seconds - m.pedestrian_wait_seconds, p),
          pedestrian_weight=_MODAL_WEIGHT),
    _spec("modal_delta_delay_action_windows", MODAL_STUDY, "(17) action windows",
          "time_loss_seconds previous_time_loss_seconds pedestrian_wait_seconds previous_pedestrian_wait_seconds",
          lambda m, p: _modal(m.previous_time_loss_seconds - m.time_loss_seconds,
                              m.previous_pedestrian_wait_seconds - m.pedestrian_wait_seconds, p),
          pedestrian_weight=_MODAL_WEIGHT),
    _spec("modal_delay_ad", MODAL_STUDY, "(18), thesis (7.17)",
          "time_loss_seconds pedestrian_wait_seconds demand",
          lambda m, p: _by_demand(-_modal(m.time_loss_seconds, m.pedestrian_wait_seconds, p), m.demand),
          pedestrian_weight=_MODAL_WEIGHT, positive_demand=True),
    _spec("modal_average_speed_wait", MODAL_STUDY, "(19), thesis (7.18)",
          "normalized_speed_sum vehicle_count pedestrian_wait_seconds",
          lambda m, p: _speed(m) + min(m.pedestrian_wait_seconds / p["max_wait_seconds"], 1),
          max_wait_seconds=_REQUIRED_POSITIVE),
    _spec("modal_average_speed_occupancy", MODAL_STUDY, "(20), thesis (7.19)",
          "normalized_speed_sum vehicle_count pedestrian_queues",
          lambda m, p: _speed(m) + min(fsum(m.pedestrian_queues) / p["max_pedestrians"], 1),
          max_pedestrians=_REQUIRED_POSITIVE),
    _spec("modal_average_speed_ad_wait", MODAL_STUDY, "Sec. V.D.3, thesis Sec. 7.5.4.3",
          "normalized_speed_sum vehicle_count pedestrian_wait_seconds demand",
          lambda m, p: m.demand * (_speed(m) + min(m.pedestrian_wait_seconds / p["max_wait_seconds"], 1)),
          max_wait_seconds=_REQUIRED_POSITIVE),
    _spec("modal_average_speed_ad_occupancy", MODAL_STUDY, "Sec. V.D.3, thesis Sec. 7.5.4.3",
          "normalized_speed_sum vehicle_count pedestrian_queues demand",
          lambda m, p: m.demand * (_speed(m) + min(fsum(m.pedestrian_queues) / p["max_pedestrians"], 1)),
          max_pedestrians=_REQUIRED_POSITIVE),
    _spec("modal_throughput", MODAL_STUDY, "(21), thesis (7.20)", "throughput pedestrian_throughput",
          lambda m, p: _modal(m.throughput, m.pedestrian_throughput, p),
          pedestrian_weight=_MODAL_WEIGHT),

    _spec("queue_pln", PROPOSED, "Negative ending queue divided by decision duration",
          "queues duration_seconds", lambda m, p: queue_sum(m.queues) / m.duration_seconds),
    _spec("delta_queue_pln", PROPOSED, "Ending queue improvement divided by decision duration",
          "queues previous_queues duration_seconds", lambda m, p: _vehicle_delta(m) / m.duration_seconds),
    _spec("queue_integral", PROPOSED, "Negative integral of total queue", "queue_seconds",
          lambda m, p: -m.queue_seconds),
    _spec("queue_squared_integral", PROPOSED, "Negative integral of the sum of squared approach queues",
          "queue_squared_seconds", lambda m, p: -m.queue_squared_seconds),
    _spec("queue_total_squared_integral", PROPOSED, "Negative integral of the squared total queue",
          "queue_total_squared_seconds", lambda m, p: -m.queue_total_squared_seconds),
    _spec("queue_mean", PROPOSED, "Negative time-weighted mean total queue",
          "queue_seconds duration_seconds", lambda m, p: -m.queue_seconds / m.duration_seconds),
    _spec("queue_integral_with_incentive", PROPOSED, "Negative queue integral plus bonus per empty approach-second",
          "queue_seconds empty_seconds", lambda m, p: -m.queue_seconds + p["bonus"] * m.empty_seconds,
          bonus=_BONUS),
    _spec("queue_with_switch_penalty", PROPOSED, "Negative ending queue plus a cost per actual switch",
          "queues switches", lambda m, p: queue_sum(m.queues) - p["penalty"] * m.switches,
          penalty=_PENALTY),
    _spec("switch_penalty", PROPOSED, "Negative cost per actual switch", "switches",
          lambda m, p: -p["penalty"] * m.switches, penalty=_PENALTY),
    _spec("pressure", PROPOSED, "Negative absolute aggregate incoming-outgoing queue imbalance",
          "queues downstream_queues", lambda m, p: -abs(fsum(m.queues) - fsum(m.downstream_queues))),
    _spec("movement_pressure", PROPOSED, "Negative sum of absolute movement queue imbalances",
          "queues downstream_queues",
          lambda m, p: -fsum(abs(q - d) for q, d in zip(m.queues, m.downstream_queues, strict=True))),
    _spec("max_queue", PROPOSED, "Negative longest queue", "queues",
          lambda m, p: -max(m.queues, default=0.0)),
    _spec("queue_imbalance", PROPOSED, "Negative longest-minus-shortest queue", "queues",
          lambda m, p: min(m.queues, default=0.0) - max(m.queues, default=0.0)),
    _spec("queue_variance", PROPOSED, "Negative population variance of queues", "queues",
          lambda m, p: -pvariance(m.queues) if m.queues else 0.0),
    _spec("max_wait", PROPOSED, "Negative maximum individual vehicle wait", "max_wait_seconds",
          lambda m, p: -m.max_wait_seconds),
    _spec("wait_variance", PROPOSED, "Negative population variance of individual vehicle waits",
          "wait_variance_seconds_squared", lambda m, p: -m.wait_variance_seconds_squared),
    _spec("network_pressure", PROPOSED, "Negative sum of junction absolute pressures",
          "network_pressure", lambda m, p: -m.network_pressure),
    _spec("downstream_occupancy", PROPOSED, "Negative summed downstream occupancy fractions",
          "downstream_occupancy", lambda m, p: -fsum(m.downstream_occupancy)),
    _spec("spillback", PROPOSED, "Negative downstream seconds at or beyond storage capacity",
          "spillback_seconds", lambda m, p: -m.spillback_seconds),
    _spec("stop_count", PROPOSED, "Negative number of new vehicle stops", "stops",
          lambda m, p: -m.stops),
    _spec("clearance_penalty", PROPOSED, "Negative cost per second in intergreen",
          "clearance_seconds", lambda m, p: -p["penalty"] * m.clearance_seconds,
          penalty=_PENALTY),
    _spec("pedestrian_delay", PROPOSED, "Negative pedestrian delay", "pedestrian_delay_seconds",
          lambda m, p: -m.pedestrian_delay_seconds),
    _spec("pedestrian_max_wait", PROPOSED, "Negative maximum individual pedestrian wait",
          "pedestrian_max_wait_seconds", lambda m, p: -m.pedestrian_max_wait_seconds),
    _spec("person_delay", PROPOSED, "Negative aggregate delay weighted by counted passengers",
          "person_delay_seconds", lambda m, p: -m.person_delay_seconds),
    _spec("person_throughput", PROPOSED, "Number of people who cleared the intersection",
          "person_throughput", lambda m, p: m.person_throughput),
    _spec("class_weighted_delay", PROPOSED, "Negative aggregate delay under declared class weights",
          "class_weighted_delay_seconds", lambda m, p: -m.class_weighted_delay_seconds),
    _spec("class_weighted_throughput", PROPOSED, "Throughput under declared class weights",
          "class_weighted_throughput", lambda m, p: m.class_weighted_throughput),
    _spec("modal_queue_pln_all_modes", PROPOSED, "Both modal queue counts divided by duration",
          "queues pedestrian_queues duration_seconds",
          lambda m, p: (queue_sum(m.queues) + queue_sum(m.pedestrian_queues)) / m.duration_seconds),
    _spec("modal_delta_queue_pln_all_modes", PROPOSED, "Both modal queue improvements divided by duration",
          "queues previous_queues pedestrian_queues previous_pedestrian_queues duration_seconds",
          lambda m, p: (_vehicle_delta(m) + _pedestrian_delta(m)) / m.duration_seconds),
)


def _catalog():
    specs = {spec.name: spec for spec in _BASE_SPECS}
    for spec in _BASE_SPECS:
        if "pedestrian_weight" in spec.parameters:
            for suffix, weight in (("p80", 0.8), ("p95", 0.95)):
                name = f"{spec.name}_{suffix}"
                parameters = dict(spec.parameters)
                parameters["pedestrian_weight"] = replace(_MODAL_WEIGHT, default=weight)
                specs[name] = replace(spec, name=name, parameters=MappingProxyType(parameters))
    return MappingProxyType(specs)


REWARD_CATALOG: Mapping[str, RewardSpec] = _catalog()


def _require_fields(name, available_fields):
    try:
        spec = REWARD_CATALOG[name]
    except KeyError as exc:
        raise ValueError(f"Unknown reward {name!r}") from exc
    missing = spec.required_fields.difference(available_fields)
    if missing:
        raise ValueError(f"Reward {name!r} requires measurements {', '.join(sorted(missing))}")
    return spec


def validate_reward(name: str, available_fields: Iterable[str], **parameters) -> RewardSpec:
    """Check a reward configuration against a producer's available measurements."""
    spec = _require_fields(name, available_fields)
    spec._parameters(parameters)
    return spec


def score_reward(name: str, measurements: RewardMeasurements | Mapping, **parameters) -> float:
    """Score a decision using measurements from a simulator or a saved record."""
    if isinstance(measurements, Mapping):
        measurements = RewardMeasurements.from_dict(measurements)
    if not isinstance(measurements, RewardMeasurements):
        raise TypeError("Provide RewardMeasurements or a versioned record")
    spec = _require_fields(name, measurements.available_fields)
    try:
        score = float(spec._evaluate(measurements, spec._parameters(parameters)))
    except OverflowError as exc:
        raise ValueError(f"Reward {name!r} exceeds the finite numeric range") from exc
    if not isfinite(score):
        raise ValueError(f"Reward {name!r} must be finite")
    return score


def score_composite(
    measurements: RewardMeasurements | Mapping,
    components: Iterable[tuple[str, float, Mapping[str, float]]],
) -> float:
    """Score a weighted sum of named rewards using the same decision record."""
    if isinstance(measurements, Mapping):
        measurements = RewardMeasurements.from_dict(measurements)
    try:
        score = fsum(
            number(weight, "component weight") * score_reward(name, measurements, **parameters)
            for name, weight, parameters in components
        )
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"Invalid composite reward. {exc}") from exc
    if not isfinite(score):
        raise ValueError("Composite reward must be finite")
    return score
