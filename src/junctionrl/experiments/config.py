"""Configuration for repeatable SUMO training and evaluation."""

import json
import math
from pathlib import Path

from ..corridor_network import SCENARIOS as CORRIDORS
from ..demand import APPROACHES, PROFILES, DemandProfile
from ..junctions import JUNCTIONS
from ..scenarios import SCENARIOS as CROSSROADS
from ..sumo import MAX_SEED
from .algorithms import REGISTRY


_SCENARIOS_BY_KIND = {"junction": JUNCTIONS, "single_cross": CROSSROADS, "corridor": CORRIDORS}
_MAX_TRAFFIC_SEED_RANGE = 1_000_000


def scenario_kind(scenario):
    for kind, scenarios in _SCENARIOS_BY_KIND.items():
        if scenario in scenarios:
            return kind
    names = ", ".join(name for scenarios in _SCENARIOS_BY_KIND.values() for name in scenarios)
    raise ValueError(f"Unknown scenario {scenario!r}. Choose from {names}")


def native_rewards(kind):
    return ("network", "local") if kind == "corridor" else ("queue_sum", "queue_squared")


DEFAULTS = {name: dict(spec.defaults) for name, spec in REGISTRY.items()}


def _interval_reward(settings):
    fields = {"objective", "discount_s", "scale"}
    _mapping(settings, "interval_reward", allowed=fields, required=fields)
    if settings["objective"] not in ("queue", "squared", "total_squared", "speed", "loss"):
        raise ValueError("Choose queue, squared, total_squared, speed or loss for the interval objective")
    for field in ("discount_s", "scale"):
        value = settings[field]
        if type(value) not in (float, int) or not 0 < value < math.inf:
            raise ValueError(f"interval_reward.{field} must be positive and finite")
    return dict(settings)


def _recording(value):
    _mapping(value, "training.recording", allowed={"profile", "every_episodes", "byte_limit"})
    profile = value.get("profile", "research")
    if profile not in ("minimal", "research", "diagnostic"):
        raise ValueError("Choose minimal, research or diagnostic for training.recording.profile")
    limit = _positive(value.get("byte_limit", 1_000_000_000), "training.recording.byte_limit")
    if not 65_536 <= limit <= 100_000_000_000:
        raise ValueError("byte_limit must be between 65,536 and 100,000,000,000")
    frequency = _positive(value.get("every_episodes", 1), "training.recording.every_episodes")
    return dict(profile=profile, every_episodes=frequency, byte_limit=limit)


def _mapping(value, name, *, allowed, required=()):
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a mapping")
    unknown = value.keys() - allowed
    missing = set(required) - value.keys()
    if unknown:
        raise ValueError(f"Unknown {name} keys: {', '.join(sorted(map(str, unknown)))}")
    if missing:
        raise ValueError(f"Missing {name} keys: {', '.join(sorted(missing))}")
    return value


def _positive(value, name):
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _seed_list(value, name):
    if not isinstance(value, list) or not value:
        raise ValueError(f"{name} must be a nonempty list")
    if any(type(seed) is not int or not 0 <= seed <= MAX_SEED for seed in value):
        raise ValueError(f"{name} must contain integers between 0 and {MAX_SEED}")
    if len(set(value)) != len(value):
        raise ValueError(f"{name} must contain distinct seeds")
    return list(value)


def _traffic_seeds(value, name):
    if isinstance(value, dict):
        fields = {"start", "count"}
        _mapping(value, name, allowed=fields, required=fields)
        start = value["start"]
        count = _positive(value["count"], f"{name}.count")
        if count > _MAX_TRAFFIC_SEED_RANGE:
            raise ValueError(f"{name}.count must be at most {_MAX_TRAFFIC_SEED_RANGE:,}")
        if type(start) is not int or start < 0 or start + count - 1 > MAX_SEED:
            raise ValueError(f"{name} must generate seeds between 0 and {MAX_SEED}")
        return list(range(start, start + count))
    return _seed_list(value, name)


def demand_profile(demand):
    if isinstance(demand, str):
        if demand not in PROFILES:
            raise ValueError(f"demand must be one of {', '.join(PROFILES)} or an N/E/S/W mapping")
        return PROFILES[demand]
    demand = _mapping(demand, "demand", allowed=set(APPROACHES), required=APPROACHES)
    if any(not isinstance(demand[approach], list) for approach in APPROACHES):
        raise ValueError("Each demand approach must supply a list of hourly rates")
    return DemandProfile(tuple(tuple(demand[approach]) for approach in APPROACHES))


def normalize_environment(value):
    value = _mapping(
        value, "environment",
        allowed={
            "kind", "scenario", "duration_s", "demand", "reward", "spacing_m",
            "decision_s", "interval_reward", "focus_junction", "stage_indices", "composition", "pedestrians", "reward_parameters",
        },
        required={"kind", "scenario", "duration_s"},
    )
    kind, scenario = value["kind"], value["scenario"]
    if not isinstance(scenario, str):
        raise ValueError("environment.scenario must be a name")
    if not isinstance(kind, str) or kind not in _SCENARIOS_BY_KIND:
        raise ValueError("environment.kind must be single_cross, junction or corridor")
    scenarios = _SCENARIOS_BY_KIND[kind]
    if scenario not in scenarios:
        raise ValueError(f"environment.scenario must be one of {', '.join(scenarios)}")
    if kind != "corridor" and {"spacing_m", "focus_junction"} & value.keys():
        raise ValueError("spacing_m and focus_junction require the corridor environment")
    if kind != "junction" and "stage_indices" in value:
        raise ValueError("stage_indices requires the junction environment")
    rewards = native_rewards(kind)
    reward = value.get("reward", rewards[0])
    parameters = value.get("reward_parameters", {})
    if not isinstance(parameters, dict) or (parameters and reward in rewards):
        raise ValueError("reward_parameters requires a parameterised catalogue reward")
    if reward not in rewards:
        from ..online_rewards import validate_online_reward
        validate_online_reward(reward, value.get("pedestrians", 0), parameters)
    demand = value.get("demand", "arterial" if kind == "corridor" else "balanced")
    demand_profile(demand)
    environment = {
        "kind": kind, "scenario": scenario,
        "duration_s": _positive(value["duration_s"], "environment.duration_s"),
        "demand": demand, "reward": reward,
    }
    if kind != "junction" and {"decision_s", "interval_reward"} & value.keys():
        raise ValueError("decision_s and interval_reward require the junction environment")
    if "decision_s" in value:
        environment["decision_s"] = _positive(value["decision_s"], "environment.decision_s")
    if "interval_reward" in value:
        if reward != "queue_sum" or parameters:
            raise ValueError("interval_reward replaces the default junction reward")
        environment["interval_reward"] = _interval_reward(value["interval_reward"])
    if parameters:
        environment["reward_parameters"] = parameters
    if "composition" in value:
        from ..fleet import shares
        shares(value["composition"])
        environment["composition"] = value["composition"]
    if "pedestrians" in value:
        from ..pedestrians import validate_rate
        environment["pedestrians"] = validate_rate(value["pedestrians"])
    if kind == "corridor":
        spacing = value.get("spacing_m")
        if spacing is not None and (type(spacing) not in (int, float) or not 25 <= spacing < float("inf")):
            raise ValueError("environment.spacing_m must be at least 25 metres")
        focus = value.get("focus_junction", 0)
        if type(focus) is not int or not 0 <= focus < scenarios[scenario]:
            raise ValueError("environment.focus_junction must be a valid zero-based corridor index")
        environment.update(spacing_m=spacing, focus_junction=focus)
    if "stage_indices" in value:
        count = len(scenarios[scenario].stages)
        indices = value["stage_indices"]
        if (
            not isinstance(indices, list) or len(indices) < 2
            or any(type(index) is not int or not 0 <= index < count for index in indices)
            or len(set(indices)) != len(indices)
        ):
            raise ValueError("environment.stage_indices must contain at least two distinct valid stage indices")
        environment["stage_indices"] = indices
    return environment


def _algorithm(value, kind):
    value = _mapping(value, "algorithm", allowed={"name", "device", "parameters", "inputs"}, required={"name"})
    name = value["name"]
    if not isinstance(name, str) or name not in REGISTRY:
        raise ValueError("Choose algorithm.name from " + ", ".join(sorted(REGISTRY)))
    spec = REGISTRY[name]
    if kind not in spec.kinds:
        raise ValueError(f"{name} does not support the {kind} action space. Choose " + ", ".join(spec.kinds))
    device = value.get("device", "cpu")
    if not isinstance(device, str) or not device:
        raise ValueError("algorithm.device must be a PyTorch device or auto")
    parameters = _mapping(
        value.get("parameters", {}), "algorithm.parameters",
        allowed=spec.parameters,
    )
    if spec.off_policy and "train_freq" in parameters:
        _positive(parameters["train_freq"], "algorithm.parameters.train_freq")
    inputs = value.get("inputs", "traffic_v1")
    if inputs not in ("traffic_v1", "raw"):
        raise ValueError("algorithm.inputs must be traffic_v1 or raw")
    return {"name": name, "device": device, "inputs": inputs, "parameters": {**spec.defaults, **parameters}}


def normalize(config):
    """Validate a YAML document and fill defaults before writing the manifest."""
    sections = {"environment", "algorithm", "training", "validation", "evaluation"}
    config = _mapping(config, "config", allowed=sections, required=sections)
    environment = normalize_environment(config["environment"])
    training_required = {"episodes", "policy_seeds", "traffic_seeds", "checkpoint_every_episodes"}
    training = _mapping(
        config["training"], "training",
        allowed=training_required | {"tensorboard", "recording"}, required=training_required,
    )
    tensorboard = training.get("tensorboard", False)
    if type(tensorboard) is not bool:
        raise ValueError("training.tensorboard must be true or false")

    phases = ("training", "validation", "evaluation")
    for phase in phases[1:]:
        _mapping(config[phase], phase, allowed={"traffic_seeds"}, required={"traffic_seeds"})
    seeds = {phase: _traffic_seeds(config[phase]["traffic_seeds"], f"{phase}.traffic_seeds") for phase in phases}
    if sum(map(len, seeds.values())) != len(set().union(*seeds.values())):
        raise ValueError("Training, validation and evaluation traffic seeds must be disjoint")

    normalized = {
        "environment": environment, "algorithm": _algorithm(config["algorithm"], environment["kind"]),
        "training": {
            "episodes": _positive(training["episodes"], "training.episodes"),
            "policy_seeds": _seed_list(training["policy_seeds"], "training.policy_seeds"),
            "traffic_seeds": seeds["training"],
            "checkpoint_every_episodes": _positive(
                training["checkpoint_every_episodes"], "training.checkpoint_every_episodes",
            ),
            "tensorboard": tensorboard,
        },
        "validation": {"traffic_seeds": seeds["validation"]},
        "evaluation": {"traffic_seeds": seeds["evaluation"]},
    }
    if "recording" in training:
        normalized["training"]["recording"] = _recording(training["recording"])
        settings = normalized["training"]
        if settings["recording"]["byte_limit"] * len(settings["policy_seeds"]) > 100_000_000_000:
            raise ValueError("Set per-policy recording byte limits totalling at most 100 GB")
    if "interval_reward" in environment:
        interval = environment.get("decision_s", 3)
        if environment["duration_s"] % interval:
            raise ValueError("The decision interval must divide the episode for interval_reward")
        gamma = math.exp(-interval / environment["interval_reward"]["discount_s"])
        parameters = normalized["algorithm"]["parameters"]
        if not math.isclose(parameters.setdefault("gamma", gamma), gamma, rel_tol=1e-7):
            raise ValueError("gamma must agree with interval_reward.discount_s and decision_s")
    algorithm = normalized["algorithm"]
    if REGISTRY[algorithm["name"]].masked and environment.get("pedestrians"):
        raise ValueError("Request masks currently require vehicle-only timing. Set pedestrians to zero.")
    if algorithm["name"] in ("c51", "rainbow"):
        params = algorithm["parameters"]
        lo, hi = params["v_min"], params["v_max"]
        if (any(type(v) not in (int, float) or not math.isfinite(v) for v in (lo, hi))
                or lo >= hi or type(params["atoms"]) is not int or params["atoms"] < 2):
            raise ValueError("Use a finite increasing categorical support with at least two atoms")
        reward = environment.get("interval_reward", {}).get("objective", environment["reward"])
        positive = ("delta" in reward or "incentive" in reward or "throughput" in reward
                    and reward != "throughput_fairness" or "speed" in reward or reward == "mean_momentum")
        if positive and hi <= 0:
            raise ValueError("This reward can be positive. Set v_max above zero and check the return scale.")
        if lo >= 0 and ("delta" in reward or "incentive" in reward or not positive):
            raise ValueError("This reward can be negative. Set v_min below zero and check the return scale.")
    try:
        json.dumps(normalized, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ValueError("Configuration values must be finite and JSON-compatible") from error
    return normalized


def load_config(path: Path):
    import yaml

    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ValueError(f"Invalid YAML in {path}: {error}") from error
    return normalize(config)
