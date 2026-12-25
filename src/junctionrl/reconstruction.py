"""Record and verify deterministic SUMO junction action replay."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from numbers import Integral
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from .demand import PROFILES, DemandProfile
from .junction_env import JunctionEnv
from .junctions import JUNCTIONS
from .stages import JUNCTION_STAGE_TIMING, StageTiming
from .sumo import MAX_SEED


_TIMING = StageTiming(all_red_s=3, maximum_green_s=45)


@dataclass(frozen=True)
class ReplayConfig:
    """Vehicle-only generated junction using the default stage clock and queue sum."""

    seed: int
    duration_s: int = 300
    demand: DemandProfile = PROFILES["near_saturation"]
    scenario: str = "protected_cross"
    decision_s: int = 3

    def __post_init__(self):
        if type(self.seed) is not int or not 0 <= self.seed <= MAX_SEED:
            raise ValueError(f"Provide an integer seed from 0 through {MAX_SEED}.")
        if type(self.duration_s) is not int or self.duration_s < 1:
            raise ValueError("Provide a positive integer duration in seconds.")
        if self.scenario not in JUNCTIONS:
            raise ValueError("Replay requires a generated junction layout")
        if type(self.decision_s) is not int or self.decision_s < 1:
            raise ValueError("Provide a positive integer decision interval")
        if not isinstance(self.demand, DemandProfile):
            raise ValueError("Provide a DemandProfile.")


@dataclass(frozen=True)
class Vehicle:
    id: str
    road: str
    lane: str
    route: str
    route_index: int
    lane_position_m: float
    lateral_position_m: float
    speed_m_s: float
    waiting_s: float
    accumulated_waiting_s: float
    time_loss_s: float


@dataclass(frozen=True)
class Second:
    time_s: int
    signal: str
    clock: tuple[int, int, int, int]
    queues: tuple[int, ...]
    observation: tuple[float, ...]
    reward: float
    vehicles: tuple[Vehicle, ...]
    departed: tuple[str, ...]
    arrived: tuple[str, ...]
    pending: tuple[str, ...]
    history: tuple[int, int, int]


@dataclass(frozen=True)
class Episode:
    config: ReplayConfig
    label: str
    simulator: str
    network_sha256: str
    routes_sha256: str
    actions: tuple[int, ...]
    decision_times_s: tuple[int, ...]
    seconds: tuple[Second, ...]
    id: str


def _json(value) -> bytes:
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _recipe_config(config):
    # Preserve the exact on-disk representation and identity of v1 recipes.
    settings = asdict(config)
    if config.scenario == "protected_cross" and config.decision_s == 3:
        del settings["scenario"], settings["decision_s"]
    return settings


def _identity(config, simulator, network, routes, actions, times, seconds):
    return sha256(_json((
        _recipe_config(config), simulator, network, routes, actions, times,
        tuple(_frame_id(frame) for frame in seconds),
    ))).hexdigest()


def _frame_id(frame):
    return sha256(_json(asdict(frame))).hexdigest()


def _validate_source(source):
    if not isinstance(source, Episode):
        raise TypeError("Provide a recorded Episode.")
    expected = _identity(
        source.config, source.simulator, source.network_sha256,
        source.routes_sha256, source.actions, source.decision_times_s, source.seconds,
    )
    if expected != source.id:
        raise ValueError("The source episode does not match its recorded identity.")


class _TraceEnv(JunctionEnv):
    def __init__(self, config, options=()):
        super().__init__(
            scenario=config.scenario, duration=config.duration_s, demand=config.demand,
            timing=_TIMING, decision_s=config.decision_s,
        )
        self._sumo_options = options
        self.native_restore = False
        self.frames = []

    def _episode_metrics(self):
        # A native state load does not rewind the TripInfo output stream.
        # The diagnostic compares per-second frames and has no valid trip totals.
        return None if self.native_restore else super()._episode_metrics()

    def capture(self, reward):
        conn = self._conn
        vehicle = conn.vehicle
        vehicles = tuple(Vehicle(
            name, vehicle.getRoadID(name), vehicle.getLaneID(name), vehicle.getRouteID(name),
            vehicle.getRouteIndex(name), vehicle.getLanePosition(name),
            vehicle.getLateralLanePosition(name), vehicle.getSpeed(name),
            vehicle.getWaitingTime(name), vehicle.getAccumulatedWaitingTime(name),
            vehicle.getTimeLoss(name),
        ) for name in sorted(vehicle.getIDList()))
        sim = conn.simulation
        return Second(
            int(sim.getTime()), conn.trafficlight.getRedYellowGreenState(self.network.tls),
            (self.clock.stage, self.clock.target_stage, self.clock.green_age_s,
             self.clock.clearance_left_s), self.queues, tuple(self._observe().tolist()), reward,
            vehicles, tuple(sorted(sim.getDepartedIDList())), tuple(sorted(sim.getArrivedIDList())),
            tuple(sorted(sim.getPendingVehicles())),
            (self._queue_seconds, self._teleports, self._collisions),
        )

    def _second(self, action):
        reward = super()._second(action)
        self.frames.append(self.capture(reward))
        return reward


def replay_capabilities():
    """Declare the supported configuration without opening a simulator connection."""
    try:
        installed = version("libsumo")
    except PackageNotFoundError:
        installed = None
    available = (os.name == "nt" and os.environ.get("RL_TSC_BACKEND", "libsumo") == "libsumo"
                 and installed == "1.29.0")
    return dict(available=available, backend="libsumo", required_version="1.29.0",
                installed_version=installed, platform="Windows", scenarios=tuple(JUNCTIONS),
                timing=asdict(_TIMING), cars_only=True, pedestrians=False,
                reward="queue_integral", native_reload_verified=False)


@contextmanager
def _open(config, options=()):
    if not replay_capabilities()["available"]:
        raise RuntimeError("Verified replay requires Windows with in-process libsumo 1.29.0.")
    env = _TraceEnv(config, options)
    try:
        env.reset(seed=config.seed, options={"sumo_seed": config.seed})
        env.frames.append(env.capture(0.0))
        yield env
    finally:
        env.close()


def _input_identity(env):
    conn = env._conn
    return (
        conn.getVersion()[1], sha256(env.network.xml).hexdigest(),
        sha256(Path(conn.simulation.getOption("route-files")).read_bytes()).hexdigest(),
    )


def _check_inputs(env, source):
    if _input_identity(env) != (source.simulator, source.network_sha256, source.routes_sha256):
        raise RuntimeError("Replay simulator, network, or demand inputs differ from the recording.")


def _action(value, env):
    if isinstance(value, bool) or not isinstance(value, Integral) or not env.action_space.contains(value):
        raise ValueError("Provide an available integer stage request.")
    return int(value)


def record_episode(
    config: ReplayConfig,
    actions: Iterable[int] | Callable[[tuple[float, ...]], int] | str,
    *,
    label: str = "source",
) -> Episode:
    """Record a full episode from supplied actions, a policy, or fixed/queue control."""
    if not isinstance(label, str) or not label.strip():
        raise ValueError("Provide a nonempty episode label.")
    baseline = isinstance(actions, str)
    if baseline and actions not in ("fixed", "queue"):
        raise ValueError("Choose fixed or queue for a built-in controller.")
    policy = callable(actions)
    iterator = None if baseline or policy else iter(actions)
    recorded, times = [], [0]
    with _open(config) as env:
        simulator, network, routes = _input_identity(env)
        while env.time < env.duration:
            if baseline:
                request = env.baseline(actions)
            elif policy:
                request = actions(env.frames[-1].observation)
            else:
                try:
                    request = next(iterator)
                except StopIteration as error:
                    raise ValueError("Supply one action for each decision in the episode.") from error
            action = _action(request, env)
            env.step(action)
            recorded.append(action)
            times.append(env.time)
        end_of_actions = object()
        if iterator is not None and next(iterator, end_of_actions) is not end_of_actions:
            raise ValueError("Supply one action for each decision in the episode.")
        frames = tuple(env.frames)
    recorded, times = tuple(recorded), tuple(times)
    identity = _identity(config, simulator, network, routes, recorded, times, frames)
    return Episode(config, label, simulator, network, routes, recorded, times, frames, identity)


def qualify_recording(dataset, episode_id: str) -> Episode:
    """Check stored decision boundaries, then reproduce a fresh microscopic trace twice.

    A dataset does not preserve the original microscopic trace. This validates
    compatibility with its recorded evidence and the new replay's repeatability.
    """
    from .dataset import Dataset
    from .experiments.config import demand_profile

    data = dataset if isinstance(dataset, Dataset) else Dataset(dataset)
    metadata = data.metadata
    if "observation_profile" in metadata or "reward_combination" in metadata:
        raise ValueError("Exact replay does not support observation profiles or weighted rewards.")
    default_timing = asdict(JUNCTION_STAGE_TIMING)
    if metadata.get("signal_timing", default_timing) != default_timing:
        raise ValueError("Exact replay requires the default junction signal timing.")
    runtime = metadata.get("runtime", {})
    if (runtime.get("sumo_backend") != "libsumo" or
            runtime.get("packages", {}).get("libsumo") != "1.29.0" or
            not runtime.get("platform", "").startswith("Windows")):
        raise ValueError("Require a recording from Windows libsumo 1.29.0")
    if (metadata.get("composition", "cars") != "cars" or metadata.get("pedestrians")
            or metadata.get("interventions") or metadata.get("stage_indices")
            or metadata.get("timing") != asdict(_TIMING)
            or metadata.get("reward") not in ("queue_integral", "queue_sum")):
        raise ValueError("Require unmodified junction stages, cars only, default clock and queue sum")
    episode = next(((h, rows) for h, rows in data.episodes() if h["episode_id"] == episode_id), None)
    if episode is None:
        raise ValueError(f"Unknown episode {episode_id!r}")
    header, rows = episode
    if header["parent"] or rows[-1]["truncated"]:
        raise ValueError("Require a complete source episode")
    config = ReplayConfig(seed=header["seed"], duration_s=metadata["duration"],
                          scenario=metadata["scenario"], decision_s=metadata.get("decision_s", 3),
                          demand=demand_profile(metadata["demand"]))
    if "rates" in metadata and DemandProfile(metadata["rates"]) != config.demand:
        raise ValueError("Recorded demand profile has changed")
    source = record_episode(config, [row["action"] for row in rows], label=episode_id)
    for index, row in enumerate(rows):
        start, end = source.decision_times_s[index:index + 2]
        frames = source.seconds[start + 1:end + 1]
        signals = [[frame.signal] for frame in frames]
        actual = [states for duration, states in row["executed"] for _ in range(duration)]
        if (row["time_s"] != start or row["duration_s"] != end - start
                or tuple(row["observation"]) != source.seconds[start].observation
                or tuple(row["next_observation"]) != source.seconds[end].observation
                or signals != actual or row["reward"] != sum(frame.reward for frame in frames)
                or ("queue_trace" in row and row["queue_trace"] != [list(f.queues) for f in frames])):
            raise ValueError(f"Recording and replay differ at decision {index}")
    with _open(config) as env:
        _replay_prefix(env, source, len(source.actions))
    return source


def save_recipe(source: Episode, path: Path):
    """Keep inputs and the trajectory fingerprint without retaining vehicle traces."""
    from .experiments.storage import write_json

    _validate_source(source)
    settings = _recipe_config(source.config)
    write_json(Path(path), {
        "version": 2 if "scenario" in settings else 1, "config": settings, "actions": source.actions,
        "label": source.label, "id": source.id, "simulator": source.simulator,
        "network_sha256": source.network_sha256, "routes_sha256": source.routes_sha256,
    })


def load_recipe(path: Path) -> Episode:
    """Recreate microscopic evidence and reject changes anywhere in the episode."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("version") not in (1, 2):
        raise ValueError("Unsupported replay recipe version")
    settings = data["config"]
    if data["version"] == 2 and not {"scenario", "decision_s"} <= settings.keys():
        raise ValueError("Version 2 replay requires scenario and decision_s")
    if data["version"] == 1 and {"scenario", "decision_s"} & settings.keys():
        raise ValueError("Version 1 replay cannot change scenario or decision interval")
    config = ReplayConfig(**{**settings, "demand": DemandProfile(settings["demand"]["rates"])})
    if len(data["actions"]) != (config.duration_s + config.decision_s - 1) // config.decision_s:
        raise ValueError("Replay recipe has an incomplete action sequence")
    source = record_episode(config, data["actions"], label=data["label"])
    for key in ("simulator", "network_sha256", "routes_sha256", "id"):
        if data[key] != getattr(source, key):
            raise ValueError(f"Reconstructed episode differs from the recorded {key}")
    return source


def _fork_time(source, decision_index):
    if type(decision_index) is not int or not 0 <= decision_index < len(source.actions):
        raise ValueError("Choose a decision index before the end of the source episode.")
    return source.decision_times_s[decision_index]


def _replay_prefix(env, source, decision_index):
    _check_inputs(env, source)
    _verify_frames(env.frames, source.seconds[:1])
    for index, action in enumerate(source.actions[:decision_index]):
        start = env.time + 1
        env.step(action)
        end = source.decision_times_s[index + 1]
        if env.time != end:
            raise RuntimeError(f"Replay decision boundary differs at second {end}.")
        _verify_frames(env.frames[start:end + 1], source.seconds[start:end + 1])


def _verify_frames(observed, reference):
    if len(observed) != len(reference):
        raise RuntimeError("Replay produced a different number of seconds.")
    for actual, expected in zip(observed, reference, strict=True):
        if actual != expected:
            names = ", ".join(f.name for f in fields(Second) if getattr(actual, f.name) != getattr(expected, f.name))
            raise RuntimeError(f"Replay diverged at second {expected.time_s} ({names}).")


@dataclass(frozen=True)
class Comparison:
    """Exact mismatch counts and the earliest mismatching second per trace field."""

    seconds_compared: int
    mismatch_seconds: dict[str, int]
    first_mismatch_s: dict[str, int]
    vehicle_field_mismatch_seconds: dict[str, int]
    max_position_error_m: float
    max_speed_error_m_s: float

    @property
    def equal(self):
        return not self.mismatch_seconds


def compare_seconds(expected: tuple[Second, ...], actual: tuple[Second, ...]) -> Comparison:
    if tuple(frame.time_s for frame in expected) != tuple(frame.time_s for frame in actual):
        raise ValueError("Compare traces at the same absolute simulated times.")
    counts, first, vehicle_counts = {}, {}, {}
    position = speed = 0.0
    for reference, recovered in zip(expected, actual, strict=True):
        for field in fields(Second):
            name = field.name
            if getattr(reference, name) != getattr(recovered, name):
                counts[name] = counts.get(name, 0) + 1
                first.setdefault(name, reference.time_s)
        if reference.vehicles != recovered.vehicles:
            expected_vehicles = {v.id: v for v in reference.vehicles}
            changed = set()
            if expected_vehicles.keys() != {v.id for v in recovered.vehicles}:
                changed.add("id")
            for vehicle in recovered.vehicles:
                previous = expected_vehicles.get(vehicle.id)
                if previous is not None:
                    changed.update(
                        field.name for field in fields(Vehicle)
                        if getattr(previous, field.name) != getattr(vehicle, field.name)
                    )
                    speed = max(speed, abs(previous.speed_m_s - vehicle.speed_m_s))
                    if previous.lane == vehicle.lane:
                        position = max(position, abs(previous.lane_position_m - vehicle.lane_position_m))
            for name in sorted(changed):
                vehicle_counts[name] = vehicle_counts.get(name, 0) + 1
    return Comparison(len(expected), counts, first, vehicle_counts, position, speed)


@dataclass(frozen=True)
class Reconstruction:
    method: str
    checkpoint: Comparison
    continuation: Comparison
    save_wall_s: float
    restore_wall_s: float
    continuation_wall_s: float
    checkpoint_bytes: int
    departed_after_checkpoint: int
    missing_source_departures: int
    extra_departures: int


def check_reconstruction(source: Episode, decision_index: int) -> tuple[Reconstruction, ...]:
    """Compare exact action replay and three SUMO-native restores with the source."""
    _validate_source(source)
    time_s = _fork_time(source, decision_index)
    expected = source.seconds[time_s + 1:]
    results = []
    start = perf_counter()
    with _open(source.config) as env:
        _replay_prefix(env, source, decision_index)
        restored = perf_counter()
        for action in source.actions[decision_index:]:
            env.step(action)
        finished = perf_counter()
        result_frames = tuple(env.frames[time_s + 1:])
        save_start = perf_counter()
        replay_bytes = _json({
            "config": _recipe_config(source.config), "simulator": source.simulator,
            "network": source.network_sha256, "routes": source.routes_sha256,
            "actions": source.actions[:decision_index],
            "prefix": tuple(_frame_id(frame) for frame in source.seconds[:time_s + 1]),
        })
        save_s = perf_counter() - save_start
        results.append(Reconstruction(
            "action_replay", compare_seconds(source.seconds[time_s:time_s + 1], (env.frames[time_s],)),
            compare_seconds(expected, result_frames), save_s, restored - start, finished - restored,
            len(replay_bytes), *_departures(expected, result_frames),
        ))
    results.append(_native(source, decision_index, precise=False))
    results.append(_native(source, decision_index, precise=True))
    results.append(_native(source, decision_index, precise=True, full_reload=True))
    return tuple(results)


def _departures(expected, actual):
    original = {vehicle for frame in expected for vehicle in frame.departed}
    recovered = {vehicle for frame in actual for vehicle in frame.departed}
    return len(recovered), len(original - recovered), len(recovered - original)


def _native(source, index, *, precise, full_reload=False):
    time_s = source.decision_times_s[index]
    method = "native_rng_precision_16" if precise else "native_default"
    if full_reload:
        method += "_full_reload"
    options = ("--save-state.rng", "true", "--save-state.precision", "16") if precise else ()
    with TemporaryDirectory(prefix="rl-sumo-state-") as directory, _open(source.config, options) as env:
        _replay_prefix(env, source, index)
        checkpoint = Path(directory) / "state.xml.gz"
        sim = env._conn.simulation
        save_start = perf_counter()
        sim.saveState(str(checkpoint))
        save_s = perf_counter() - save_start
        size = checkpoint.stat().st_size
        started = perf_counter()
        if full_reload:
            network = sim.getOption("net-file")
            routes = sim.getOption("route-files")
            env._tripinfo = Path(directory) / "trips.xml"
            env._conn.load([
                "--net-file", network, "--route-files", routes,
                "--begin", str(time_s), "--load-state", str(checkpoint),
                "--seed", str(source.config.seed), "--time-to-teleport", "-1",
                "--no-step-log", "true", "--tripinfo-output", str(env._tripinfo),
                "--tripinfo-output.write-unfinished", "true", *options,
            ])
        else:
            sim.loadState(str(checkpoint))
        env.native_restore = True
        # SUMO does not know the Python controller clock or accumulated metrics.
        # Leave them at the verified prefix values and inspect the restored SUMO state.
        from traci.constants import LAST_STEP_VEHICLE_HALTING_NUMBER
        env.queues = tuple(
            env._conn.lane.getLastStepHaltingNumber(lane) for lane in env.network.lanes
        )
        state = env.capture(float(env.reward_fn(env.queues)))
        checkpoint_comparison = compare_seconds(source.seconds[time_s:time_s + 1], (state,))
        # Online signal state is part of the experiment. Explicitly restore the
        # external controller's last emitted command before testing continuation.
        env._conn.trafficlight.setRedYellowGreenState(env.network.tls, env._state)
        for lane in env.network.lanes:
            env._conn.lane.subscribe(lane, (LAST_STEP_VEHICLE_HALTING_NUMBER,))
        restored = perf_counter()
        for action in source.actions[index:]:
            env.step(action)
        finished = perf_counter()
        expected = source.seconds[time_s + 1:]
        result_frames = tuple(env.frames[time_s + 1:])
        return Reconstruction(
            method, checkpoint_comparison, compare_seconds(expected, result_frames), save_s,
            restored - started, finished - restored, size, *_departures(expected, result_frames),
        )
