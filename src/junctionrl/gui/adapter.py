"""Simulator-free access to the pinned package for inspection and study design."""
import json
import re
import zlib
from dataclasses import asdict
from functools import lru_cache
from hashlib import sha256
from importlib.metadata import version
from math import gcd
from os import scandir
from pathlib import Path

from junctionrl.dataset import Dataset, _decode, _digest
from junctionrl.demand import PROFILES
from junctionrl.experiments.algorithms import capabilities as algorithm_capabilities
from junctionrl.experiments.config import TEMPE_DEMAND, native_rewards, normalize
from junctionrl.experiments.exposure import batch_warning
from junctionrl.experiments.storage import manifest, policy_directory, read_json
from junctionrl.junctions import JUNCTIONS
from junctionrl.online_rewards import validate_online_reward
from junctionrl.reward_catalog import REWARD_CATALOG, score_reward
from junctionrl.stages import StageTiming
from junctionrl.sumo import MAX_SEED


def approach_lanes(junction):
    """Mirror the pinned junction_builder lane order without building a network."""
    return [{"name": arm.name,
             "count": len({origin for movement in arm.movements for origin, _ in movement.lanes}),
             "destinations": [sorted({m.destination for m in arm.movements if any(i == lane for i, _ in m.lanes)})
                              for lane in sorted({i for m in arm.movements for i, _ in m.lanes})]}
            for arm in junction.approaches]


def capabilities():
    """Read registry metadata without resolving model classes or building networks."""
    # These two overrides come from JunctionEnv's constructor, which imports Gym.
    timing = StageTiming(all_red_s=3, maximum_green_s=45)
    descriptions = {name: REWARD_CATALOG[name].equation for name in native_rewards("junction")}
    for name, spec in REWARD_CATALOG.items():
        try:
            validate_online_reward(name)
        except ValueError:
            continue  # Needs extra parameters, sensors or pedestrian observations.
        descriptions[name] = spec.equation
    # Some catalogue equations contain only a paper reference. Describe the
    # corresponding operation directly, including the native per-second rewards.
    descriptions.update({
        "queue_sum": "Negative sum of lane queues accumulated every second of the decision.",
        "queue_squared": "Square each lane queue, sum the squares each second and negate the total.",
        "queue_length": "Negative total queue at the end of the decision.",
        "queue_total_squared": "Negative square of the total ending queue.",
        "delta_queue": "Initial total queue minus ending total queue.",
        "wait_time": "Negative total waiting time.",
        "delta_wait_time": "Previous waiting time minus current waiting time.",
        "wait_time_ad": "Negative waiting time divided by positive demand.",
        "time_lost": "Negative total time loss.",
        "delta_time_lost": "Previous time loss minus current time loss.",
        "time_lost_ad": "Negative time loss divided by positive demand.",
        "average_speed": "Mean normalized vehicle speed.",
        "average_speed_ad": "Mean normalized vehicle speed multiplied by demand.",
        "throughput": "Vehicles passing through the junction during this decision.",
        "mean_momentum": "Mean vehicle momentum using class masses.",
        "unit_mass_speed": "Mean speed using unit vehicle mass.",
        "delay_fairness": "Penalize queued vehicles and the time they have been stopped.",
    })
    from ..reference_control import controlled_lane_pairs
    from ..tempe_i744 import SCENARIO, TIMING, build_network, controlled_links

    net = build_network()
    links = controlled_links()
    scenarios = {name: {**asdict(junction), "approach_lanes": approach_lanes(junction)}
                 for name, junction in JUNCTIONS.items()}
    by_approach = {arm: {} for arm in ("N", "E", "S", "W")}
    for link in links:
        by_approach[link.origin].setdefault(link.incoming_lane, set()).add(link.destination)
    approaches = [dict(name=arm, count=len(lanes), destinations=[sorted(lanes[lane]) for lane in net.lanes if lane in lanes])
                  for arm, lanes in by_approach.items()]
    stages = [
        dict(name=name, movements=sorted({
            f"{link.origin}>{link.destination}" for link in links if green[link.index] in "gG"
        }))
        for name, green in zip(net.stage_names, net.greens)
    ]
    scenarios[SCENARIO] = dict(stages=stages, timing=asdict(TIMING), approach_lanes=approaches)
    for name, scenario in scenarios.items():
        scenario["incoming_lanes"] = sorted({lane for lane, _ in controlled_lane_pairs(name)})
    return dict(
        # The v0.1 compatibility namespace forwards imports but has no rl-tsc distribution.
        version=version(normalize.__module__.split(".")[0]),
        scenarios=scenarios,
        demands=[*PROFILES, TEMPE_DEMAND],
        demand_rates={name: profile.hourly_rates_by_approach for name, profile in PROFILES.items()},
        algorithms={name: info for name, info in algorithm_capabilities().items()
                    if "junction" in info["kinds"]},
        inputs=["traffic_v1", "raw"], rewards=list(descriptions),
        reward_descriptions=descriptions, timing=asdict(timing),
        reward_parameters={
            name: {key: asdict(parameter) for key, parameter in REWARD_CATALOG[name].parameters.items()}
            for name in descriptions
        },
        evaluationControls=evaluation_controls(),
    )


def evaluation_controls():
    from ..experiments.presets import get_preset

    return dict(referenceControllers={
        "webster": dict(label="Webster", description="Cycles through a fixed timing plan tuned on separate traffic."),
        "detector_actuated": dict(label="Detector-actuated", description="Stays green while detectors see arriving vehicles, up to the maximum green time.",
                                  defaults=dict(gap_s=3, detector_distance_m=25)),
        "max_pressure": dict(label="Max-pressure", description="Favors movements with a long incoming queue and a shorter queue downstream."),
    }, detectorDropout=dict(label="Detector dropout", description="Test how the controller responds when one lane sensor reports zero vehicles."),
        benchmark=dict(id="tempe_i744", label="Sim2Signal Tempe i744",
                       description="Protected stages and fixed windows from one pinned authored demand trace.",
                       config=get_preset("tempe_i744")))


_PHASES = ("training", "validation", "evaluation")


def _issue(path, message):
    return {"path": path, "message": message}


def _split_errors(config):
    """Package normalization reports a disjointness error without naming the seeds."""
    errors, prior = [], {}
    for phase in _PHASES:
        seeds = config[phase]["traffic_seeds"]
        if isinstance(seeds, dict):
            seeds = range(seeds["start"], seeds["start"] + seeds["count"])
        for other, used in prior.items():
            shared = sorted(used.intersection(seeds))
            if shared:
                sample = ", ".join(map(str, shared[:8])) + (" …" if len(shared) > 8 else "")
                if len(shared) == 1:
                    reason = f"Seed {sample} is also used in {other}. Replace it with an unused seed"
                else:
                    reason = f"Seeds {sample} are also used in {other}. Replace them with unused seeds"
                errors.append(_issue(f"{phase}.traffic_seeds", f"{reason} so each phase sees different traffic."))
        prior[phase] = set(seeds)
    return errors


def _error_path(message, config):
    """Map the pinned package's unstructured validation errors to editable controls."""
    if "observation_profile" in message:
        return "environment.observation_profile"
    if "reward_combination" in message:
        return "environment.reward_combination"
    if "fixed_green_s" in message:
        return "environment.fixed_green_s"
    if any(name in message for name in ("signal_timing", "minimum_green_s", "maximum_green_s",
                                       "amber_s", "all_red_s")):
        return "environment.signal_timing"
    if "interval_reward" in message and "gamma" in message:
        return "algorithm.parameters.gamma"
    if "decision interval" in message:
        return "environment.decision_s"
    if "masks" in message:
        return "algorithm.name"
    if message.startswith("Use a finite increasing categorical support"):
        params = config["algorithm"].get("parameters", {})
        if type(params.get("atoms", 51)) is not int or params.get("atoms", 51) < 2:
            return "algorithm.parameters.atoms"
        if type(params.get("v_min", -10000)) not in (int, float):
            return "algorithm.parameters.v_min"
        return "algorithm.parameters.v_max"
    for token in ("v_min", "v_max", "atoms"):
        if token in message:
            return "algorithm.parameters." + token
    if "byte_limit" in message or "byte limits" in message:
        return "training.recording.byte_limit"
    field = re.search(r"\b(environment|algorithm|training|validation|evaluation)(?:\.\w+)+", message)
    if field:
        return field.group().removesuffix(".count")
    if re.search(r"hourly|demand|approach|rates|bins", message, re.I):
        return "environment.demand"
    for field in ("pedestrians", "interval_reward", "reward_parameters", "composition"):
        if field in message:
            return "environment." + field
    missing = re.match(r"Missing (\w+) keys: (\w+)", message)
    if missing:
        return ".".join(missing.groups()).removeprefix("config.")
    return "config"


def _learner_errors(params):
    """Extra editor checks for scalar fields otherwise deferred to learner construction."""
    errors = []
    for key, n in params.items():
        path = "algorithm.parameters." + key
        if key in ("normalize_advantage", "use_rms_prop"):
            if type(n) is not bool:
                errors.append(_issue(path, "Use true or false."))
        elif key == "policy_kwargs":
            if not isinstance(n, dict):
                errors.append(_issue(path, "Policy settings must be an object."))
        elif key in ("target_kl", "clip_range_vf") and n is None:
            continue
        elif key in ("n_steps", "batch_size", "buffer_size", "train_freq", "n_epochs",
                     "target_update_interval", "cg_max_steps", "line_search_max_iter",
                     "n_critic_updates", "sub_sampling_factor"):
            if type(n) is not int or n < 1:
                errors.append(_issue(path, "Enter a whole number of 1 or more."))
        elif key == "learning_starts" and (type(n) is not int or n < 0):
                errors.append(_issue(path, "Enter a whole number of 0 or more."))
        elif type(n) not in (int, float):
            errors.append(_issue(path, "Enter a number. Clear the field to use the default."))
        elif key == "learning_rate" and n <= 0:
            errors.append(_issue(path, "Learning rate must be positive."))
        elif key in ("gamma", "gae_lambda", "tau", "priority_alpha", "priority_beta",
                     "exploration_fraction", "exploration_initial_eps", "exploration_final_eps") and not 0 <= n <= 1:
            errors.append(_issue(path, "Enter a number from 0 to 1."))
    return errors


def validate_config(config, *, junction_only=True):
    """Normalize an in-memory draft. No file access, model resolution or execution."""
    errors, warnings = [], []
    try:
        # The wheel expands a compact seed range into a Python list. Check the
        # expansion before normalization so a small import cannot exhaust memory.
        for phase in _PHASES:
            settings = config.get(phase) if isinstance(config, dict) else None
            seeds = settings.get("traffic_seeds") if isinstance(settings, dict) else None
            if isinstance(seeds, dict) and type(seeds.get("count")) is int and seeds["count"] > 100_000:
                return dict(config=None, errors=[_issue(f"{phase}.traffic_seeds",
                            "The local designer can expand at most 100,000 seeds per split.")], warnings=[])
        resolved = normalize(config)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        message = str(exc)
        if message.startswith("Training, validation and evaluation traffic seeds must be disjoint"):
            errors = _split_errors(config)
        return dict(config=None, errors=errors or [_issue(_error_path(message, config), message)], warnings=[])

    env, algo, training = (resolved[key] for key in ("environment", "algorithm", "training"))
    if junction_only and env["kind"] != "junction":
        errors.append(_issue("environment.scenario", "Choose a catalogue junction in this designer."))
    elif "stage_indices" in env:
        stages = JUNCTIONS[env["scenario"]].stages
        served = {m for i in env["stage_indices"] for m in stages[i].movements}
        if any(m not in served for stage in stages for m in stage.movements):
            errors.append(_issue("environment.stage_indices", "Selected stages leave movements unserved."))
    params = algo["parameters"]
    errors.extend(_learner_errors(params))
    # These checks are normally deferred to the model constructor. Keep the
    # learner modules and optional providers out of the inspection process.
    if not errors:
        if algo["inputs"] == "traffic_v1" and {"features_extractor_class", "features_extractor_kwargs"}.intersection(
                params.get("policy_kwargs", {})):
            errors.append(_issue("algorithm.inputs", "Custom feature extractors require raw input."))
        if algo["name"] == "rainbow" and params["n_steps"] > params["buffer_size"]:
            errors.append(_issue("algorithm.parameters.n_steps", "Rainbow steps cannot exceed replay capacity."))
        if algo["name"] == "discrete_sac" and params["ent_coef"] < 0:
            errors.append(_issue("algorithm.parameters.ent_coef", "Entropy coefficient must be nonnegative."))
        if algo["name"] == "ppo" and params.get("normalize_advantage", True):
            for key in ("batch_size", "n_steps"):
                if params[key] == 1:
                    errors.append(_issue("algorithm.parameters." + key,
                                         "PPO advantage normalization needs at least two decisions in a batch. "
                                         "Raise Rollout decisions and Batch size to at least 2."))
    if not errors and env["kind"] == "junction":
        duration, interval = env["duration_s"], env.get("decision_s", 3)
        decisions = (duration + interval - 1) // interval
        if duration % interval:
            warnings.append(_issue("environment.decision_s",
                                   f"The last decision lasts {duration % interval} seconds instead of {interval}. "
                                   f"If all decisions should last the same time, use a Decision interval that divides "
                                   f"the {duration}-second episode evenly."))
        learner = algorithm_capabilities()[algo["name"]]
        if not learner["off_policy"] and params.get("n_steps"):
            steps = params["n_steps"]
            every = training["checkpoint_every_episodes"]
            target = every * decisions
            if every <= training["episodes"] and target % steps:
                saved_at = ((target + steps - 1) // steps) * steps
                extra = saved_at - target
                multiple = steps // gcd(decisions, steps)
                warnings.append(_issue("training.checkpoint_every_episodes",
                                       f"The first save is due after {every} "
                                       f"{'episode' if every == 1 else 'episodes'}. It waits for {extra} more "
                                       f"{'decision' if extra == 1 else 'decisions'} until the learner finishes its current "
                                       f"{steps}-decision group. Set Save every to a multiple of {multiple} episodes "
                                       "to align the saves, or change Rollout decisions."))
            if params.get("batch_size") and (message := batch_warning(steps, params["batch_size"])):
                warnings.append(_issue("algorithm.parameters.batch_size", message))
    result = dict(config=None if errors else resolved, errors=errors, warnings=warnings)
    if not errors and (fault := resolved["evaluation"].get("detector_dropout")):
        from ..detector_fault import dropout_interval

        result["detectorIntervals"] = []
        for seed in resolved["evaluation"]["traffic_seeds"]:
            start, end = dropout_interval(fault, seed)
            result["detectorIntervals"].append(dict(traffic_seed=seed, start_s=start, end_s=end))
    return result


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _inputs(obs, count, timing):
    """Display reconstruction of TrafficFeatures.forward for junction traffic_v1."""
    def one_hot(stage):
        return [int(i == stage) for i in range(count)]

    clearance = max(1, timing["amber_s"] + timing["all_red_s"])
    return ([q / (5 + q) for q in obs[:-5]] + one_hot(obs[-5])
            + [obs[-4] / 45, obs[-3] / clearance] + one_hot(obs[-2]) + obs[-1:])


# The pinned wheel has a streaming reader, but lacks a single-episode reader.
# Its writer publishes immutable shards named after the episode ID. Index those
# names only. Never open a policy or decompress neighbouring episodes to seek.
_MAX_PAGE = 5_000
_MAX_COMPRESSED = 16_000_000
_MAX_EXPANDED = 32_000_000
_MAX_SHARDS = 50_000
_MAX_JSON = 64_000_000
_MAX_MANIFEST = 4_000_000
_MAX_LEARNERS = 64
_MAX_LIBRARY = 256


def _local(path, directory):
    """Only inspect regular children of the selected bundle, including on Windows."""
    _require(path.resolve().parent == directory.resolve() and not path.is_symlink(),
             "Linked or redirected artifact is unsupported")
    if hasattr(path, "is_junction"):
        _require(not path.is_junction(), "Folder junctions are unsupported")
    return path


def _bounded_json(path):
    _local(path, path.parent)
    _require(path.stat().st_size <= _MAX_JSON, f"{path.name} exceeds the 64 MB local metadata limit")
    data = read_json(path)
    # NaN and Infinity are accepted by Python's decoder. Never send these as
    # invalid browser JSON or replace missing measurements with a fake zero.
    json.dumps(data, allow_nan=False)
    return data


def _run_manifest(root):
    _local(root / "manifest.json", root)
    _require((root / "manifest.json").stat().st_size <= _MAX_MANIFEST, "Manifest exceeds the 4 MB local limit")
    document = manifest(root)
    config = document["config"]
    json.dumps(config, allow_nan=False)
    seeds = config["training"]["policy_seeds"]
    _require(isinstance(seeds, list) and 0 < len(seeds) <= _MAX_LEARNERS,
             "Open a manifest with 1 to 64 learner seeds")
    _require(all(type(s) is int and 0 <= s <= MAX_SEED for s in seeds) and len(seeds) == len(set(seeds)),
             "Learner seeds must be distinct nonnegative integers")
    return document


def expand_runs(roots):
    """Expand headers only, preserving one visible error row for a bad manifest.

    Limit a collection to 256 learner rows, each manifest to 64 seeds and 4 MB.
    Never silently truncate a study or scan checkpoint and recording directories.
    """
    rows = []
    for raw in roots:
        _require(len(rows) < _MAX_LIBRARY, "Choose a smaller collection of at most 256 learner rows.")
        root = Path(raw)
        try:
            seeds = _run_manifest(root)["config"]["training"]["policy_seeds"]
        except (ValueError, TypeError, KeyError, OSError, AttributeError, ArithmeticError, RecursionError):
            seeds = [None]
        _require(len(rows) + len(seeds) <= _MAX_LIBRARY,
                 "Choose a smaller collection of at most 256 learner rows.")
        rows.extend((root, seed) for seed in (seeds if len(seeds) > 1 else [None]))
    return rows


def _shard_name(prefix, number):
    return sha256(f"{prefix}{number}".encode()).hexdigest() + ".episode"


@lru_cache(maxsize=12)
def _index(folder, stamp, prefix, count, every):
    # A commit/rename changes the directory timestamp. The cache contains only
    # numbers and byte counts. Check actual file contents again on every read.
    _require(count // every <= _MAX_SHARDS, "Recording index exceeds 50,000 episodes")
    names = {}
    with scandir(folder) as entries:
        for entry in entries:
            if entry.name.endswith(".episode") and entry.is_file(follow_symlinks=False):
                _require(len(names) < _MAX_SHARDS, "Recording index exceeds 50,000 episodes")
                names[entry.name] = entry.stat(follow_symlinks=False).st_size
    available = tuple(i for i in range(every, count + 1, every) if _shard_name(prefix, i) in names)
    return available, sum(names.values()), len(names)


def _read_shard(folder, prefix, number):
    """Verify and decode exactly one committed shard using the pinned package codec."""
    path = folder / _shard_name(prefix, number)
    _require(not path.is_symlink(), "Linked episode files are unsupported")
    with path.open("rb") as stream:
        block = stream.read(_MAX_COMPRESSED + 1)
    _require(len(block) <= _MAX_COMPRESSED, "Episode exceeds the 16 MB local page limit")
    raw, payload = block.split(b"\n", 1)
    checksum, encoded = raw.decode().split(" ", 1)
    _require(checksum == _digest(encoded, payload), f"Checksum failed for episode {number}")
    header = json.loads(encoded)
    _require(header["episode_id"] == f"{prefix}{number}", "Episode index mismatch")
    _require(type(header["count"]) is int and 0 < header["count"] <= _MAX_PAGE,
             "A single episode must contain 1–5,000 decisions")
    _require(type(header["seed"]) is int, "Invalid episode traffic seed")
    # The legacy decoder uses unbounded zlib.decompress. Check the inflation
    # budget before passing a block to it, still using its trajectory validator.
    check = zlib.decompressobj()
    _require(len(check.decompress(payload, _MAX_EXPANDED + 1)) <= _MAX_EXPANDED and check.eof,
             "Episode exceeds 32 MB expanded or is truncated")
    rows = _decode(payload)
    _require(len(rows) == header["count"], "Episode length mismatch")
    return header, rows


def _recording(directory, run, mode, selected):
    folder = _local(directory / "experience", directory)
    config = run["config"]
    if "recording" not in config["training"] and not folder.exists() and mode != "episode":
        return
    _local(folder / "manifest.json", folder)
    _require((folder / "manifest.json").stat().st_size < _MAX_JSON, "Recording manifest too large")
    meta = Dataset(folder).metadata
    learner = run["learner"]
    identity = sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    _require(meta["policy_seed"] == learner["seed"] and meta["config_sha256"] == identity,
             "Recorded experience belongs to a different learner or configuration")
    profile = meta["profile"]
    _require(isinstance(profile, str), "Missing recording profile")
    run["recording"]["profile"] = profile
    every = meta["every_episodes"]
    _require(type(every) is int and every >= 1, "Invalid recording cadence")
    prefix = f"{learner['algorithm']}:{learner['seed']}:"
    count = learner["episodes"]
    _require(type(count) is int and count >= 0, "Cannot verify the committed recording without a checkpoint")
    numbers, size, found = _index(folder, folder.stat().st_mtime_ns, prefix, count, every)
    run["availableEpisodes"] = list(numbers)
    env = config["environment"]
    interval = env.get("decision_s", 3)
    requests = (env["duration_s"] + interval - 1) // interval
    paged = size >= _MAX_COMPRESSED or len(numbers) * requests > _MAX_PAGE
    observation_profile = env.get("observation_profile")
    combination = env.get("reward_combination")
    run["recording"].update(episodeCount=len(numbers), bytes=size,
                            available=bool(numbers) and profile == "research" and observation_profile is None,
                            paged=paged, every=every)
    if observation_profile is not None:
        run["observationProfile"] = observation_profile
        run["recording"]["inspectionReason"] = "The current decision inspector requires the native observation layout."
    if combination is not None:
        from junctionrl.experiments.reward_combination import combination_controls

        run["rewardCombination"] = combination_controls(combination)
    if len(numbers) != count // every or len(numbers) != found:
        run["errors"].append("Incomplete recording. Recorded episodes differ from the checkpoint history.")
    _require(numbers, "No committed episodes in the recording")
    if mode in ("series", "catalog"):
        return
    _require(observation_profile is None, "Decision inspection does not support custom observation profiles")
    _require(profile == "research", "Detailed inspection needs a research recording")
    timing = meta["timing"]
    json.dumps(timing, allow_nan=False)
    run["timing"] = timing
    if run["input_name"] not in ("raw", "traffic_v1"):
        run["errors"].append("Unknown input encoding. Only recorded observations can be inspected.")
    stages = [None] * len(run["stage_names"])
    if mode == "episode":
        _require(type(selected) is int, "Select a recorded episode number")
        selected = selected or numbers[0]
        _require(selected in numbers, f"Episode {selected} is not recorded")
        numbers = (selected,)
        run["selectedEpisode"] = selected
    elif paged:
        run["errors"].append("Large recording. Inspect one recorded episode at a time.")
        return
    traffic = config["training"]["traffic_seeds"]
    _require(isinstance(traffic, list) and traffic, "Missing training traffic seeds")
    decisions = []
    for episode in numbers:
        header, rows = _read_shard(folder, prefix, episode)
        # SeededEpisodes cycles through the declared traffic list on reset.
        _require(header["seed"] == traffic[(episode - 1) % len(traffic)], "Recorded traffic seed mismatch")
        _require(rows[0]["time_s"] == 0 and rows[-1]["time_s"] + rows[-1]["duration_s"] == env["duration_s"],
                 "Recorded episode does not span the configured horizon")
        _require(len(decisions) + len(rows) <= _MAX_PAGE, "Over 5,000 decisions. Inspect one episode at a time.")
        for step, row in enumerate(rows, 1):
            obs = row["observation"]
            # A green can end in amber or all-red on the last tick. During
            # clearance the state retains the outgoing stage.
            greens = [states[0] for _, states in row["executed"] if "G" in states[0]]
            if greens:
                stages[int(row["next_observation"][-5])] = greens[-1]
                if "G" in row["executed"][0][1][0]:
                    stages[int(obs[-2])] = greens[0]
            inputs = obs if run["input_name"] == "raw" else None
            if run["input_name"] == "traffic_v1":
                inputs = _inputs(obs, len(stages), timing)
            row.update(episode=episode, step=step, traffic_seed=header["seed"], inputs=inputs)
            # Native queue_sum totals every second. The snapshot formula differs.
            row["recalculated"] = (score_reward("queue_integral", row["measurements"])
                                   if run["reward"] == "queue_sum" and "interval_reward" not in env else None)
            if combination is not None:
                from junctionrl.experiments.reward_combination import score_combination

                row["recalculated"] = score_combination(combination, row["measurements"])
            decisions.append(row)
    json.dumps(decisions, allow_nan=False)
    run["decisions"] = decisions
    run["stages"] = stages


def _training(directory, run, mode):
    _local(directory.parent, directory.parent.parent)
    _local(directory, directory.parent)
    checkpoint = _bounded_json(directory / "latest.json")["checkpoint"]
    match = re.fullmatch(r"episode-([0-9]+)-[a-f0-9]+", checkpoint)
    _require(match, "Invalid checkpoint name")
    n = int(match[1])
    checkpoints = _local(directory / "checkpoints", directory)
    parent = _local(checkpoints / checkpoint, checkpoints)
    path = _local(parent / "state.json", parent)
    if mode == "episode":
        _require(path.is_file(), "Missing checkpoint state")
        run["learner"].update(checkpoint=checkpoint, episodes=n)
        return
    state = _bounded_json(path)
    _require(n == state["completed_episodes"], "Latest checkpoint episode does not match its history")
    history = state["episodes"]
    _require(isinstance(history, list) and type(state["decisions"]) is int, "Missing episode history")
    for i, row in enumerate(history, 1):
        _require(row["episode"] == i and isinstance(row["traffic_metrics"], dict), "Invalid episode history")
    if mode != "catalog":
        run["training"] = [{**r, **r["traffic_metrics"]} for r in history]
    run["learner"].update(checkpoint=checkpoint, episodes=n, decisions=state["decisions"])
    run["trainingCount"] = len(history)
    run["latestEpisode"] = history[-1]["episode"] if history else None
    samples = min(30, len(history))
    for i in range(samples):
        idx = i * (len(history) - 1) // max(1, samples - 1)
        v = history[idx]["traffic_metrics"].get("mean_queue_vehicles")
        run["sparkline"].append(v if type(v) in (int, float) else None)
    _require(len(history) == n >= run["config"]["training"]["episodes"],
             "Training is incomplete. Showing the latest saved history.")


def _metrics(metrics):
    counts = ("scheduled", "inserted", "arrived")
    _require(all(type(metrics.get(k)) is int for k in counts)
             and 0 <= metrics["arrived"] <= metrics["inserted"] <= metrics["scheduled"],
             "Invalid vehicle counts. Check arrivals, admissions and scheduled traffic.")
    required = ("mean_queue_vehicles", "vehicle_time_loss_s")
    _require(all(type(metrics.get(k)) in (int, float) and metrics[k] >= 0 for k in required),
             "Missing or negative traffic measurements")
    if "routes_sha256" in metrics:
        _require(isinstance(metrics["routes_sha256"], str) and
                 re.fullmatch("[0-9a-f]{64}", metrics["routes_sha256"]), "Invalid route digest")
    return metrics


def _scores(root, run, validation):
    name = "checkpoint-validation.json" if validation else "evaluation.json"
    phase = "validation" if validation else "evaluation"
    data = _bounded_json(root / name)
    _require(data.get("schema_version", 1 if validation else None) == 1 and data["phase"] == phase,
             f"Unsupported {phase} format")
    learner = run["learner"]
    key = str(learner["seed"])
    checkpoint = learner["checkpoint"]
    _require(checkpoint and data["checkpoints"].get(key) == checkpoint,
             f"Stale or unverified {phase}. The latest checkpoint does not match.")
    pairs = data["pairs"]
    _require(pairs, f"No saved {phase} measurements")
    expected = run["config"][phase]["traffic_seeds"]
    _require(isinstance(expected, list) and expected and len(set(expected)) == len(expected)
             and all(type(n) is int and 0 <= n <= MAX_SEED for n in expected), f"Invalid {phase} traffic seeds")
    if validation:
        groups = {}
        for p in pairs:
            if p["policy_seed"] != learner["seed"]:
                continue
            episode = p["completed_episodes"]
            _require(type(episode) is int and 0 < episode <= learner["episodes"], "Invalid validation episode")
            row = dict(**_metrics(p["metrics"]), episode=episode, traffic_seed=p["traffic_seed"],
                       checkpoint=p["checkpoint"])
            groups.setdefault(episode, []).append(row)
        _require(groups, "No validation for this learner")
        rows = []
        for episode, group in sorted(groups.items()):
            _require(all(type(r["traffic_seed"]) is int for r in group) and
                     sorted(r["traffic_seed"] for r in group) == sorted(expected) and
                     len({r["checkpoint"] for r in group}) == 1,
                     "Incomplete or mixed validation draws")
            _require(re.fullmatch(r"episode-0*" + str(episode) + r"-[a-f0-9]+", group[0]["checkpoint"]),
                     "Validation episode does not match its checkpoint")
            rows.extend(sorted(group, key=lambda r: r["traffic_seed"]))
        _require(rows[-1]["checkpoint"] == checkpoint, "Missing latest validation checkpoint")
        run["validation"] = rows
        run["validationCount"] = len(groups)
    else:
        seen = [p["traffic_seed"] for p in pairs]
        _require(all(type(n) is int and n in expected for n in seen) and len(set(seen)) == len(seen),
                 "Incomplete held-out traffic seed coverage. Duplicate or unexpected draw.")
        rows = []
        for p in pairs:
            metrics = _metrics(p["policies"][key])
            baselines = p["baselines"]
            routes = {metrics.get("routes_sha256")}
            for baseline in ("fixed", "queue"):
                reference = _metrics(baselines[baseline])
                _require(metrics["scheduled"] == reference["scheduled"], "Mismatched scheduled traffic")
                routes.add(reference.get("routes_sha256"))
            _require(len(routes - {None}) <= 1, f"Scheduled routes differ for traffic seed {p['traffic_seed']}")
            rows.append(dict(**metrics, traffic_seed=p["traffic_seed"], checkpoint=checkpoint, baselines=baselines))
        if len(seen) < len(expected):
            run["partialFinal"] = rows
            missing = sorted(set(expected).difference(seen))
            raise ValueError(f"Incomplete held-out traffic seed coverage. Missing {missing[:10]}. Inspect individual draws.")
        run["final"] = rows
        run["_scoredCheckpoints"] = data["checkpoints"]


def _report(root, run):
    data = _bounded_json(root / "report.json")
    _require(data["schema_version"] == 1 and run["final"] and
             data["environment"] == run["config"]["environment"] and
             data["algorithm"] == run["learner"]["algorithm"] and
             sorted(data["evaluation_traffic_seeds"]) == sorted(r["traffic_seed"] for r in run["final"]) and any(
        p["policy_seed"] == run["learner"]["seed"] and p["checkpoint"] == run["learner"]["checkpoint"]
        for p in data["policies"]), "Report unavailable for the current evaluation")
    if run["learnerCount"] > 1:
        # One report.html covers the entire study. A stale peer should suppress
        # this shared link without hiding valid measurements for this learner.
        seeds = run["config"]["training"]["policy_seeds"]
        reported = {str(p["policy_seed"]): p["checkpoint"] for p in data["policies"]}
        policies = _local(root / "policies", root)
        latest = {str(seed): _bounded_json(_local(policy_directory(root, seed), policies) / "latest.json")["checkpoint"]
                  for seed in seeds}
        _require(len(data["policies"]) == len(seeds) and reported == latest == run["_scoredCheckpoints"],
                 "Shared report unavailable. Another learner is stale or missing.")
    _local(root / "report.html", root)
    _require((root / "report.html").is_file(), "Missing report.html")
    run["report"] = True


def _load(root: Path, mode, selected=0, seed=None):
    """Keep independently readable sections available when one artefact fails."""
    root = Path(root)
    run = dict(learner=dict(algorithm=None, seed=None, checkpoint=None, episodes=None, decisions=None),
               config={}, started_at=None, learnerCount=0, training=[], validation=[], final=[], decisions=[],
               stages=[], stage_names=[], movements=[], timing={}, input_name=None, reward=None,
               errors=[], report=False, trainingCount=0, validationCount=0, latestEpisode=None, sparkline=[],
               availableEpisodes=[], recording=dict(profile=None, episodeCount=0, bytes=0, available=False, paged=False))

    def read(label, reader, *args):
        try:
            reader(*args)
            return True
        except FileNotFoundError as error:
            detail = f"Missing {Path(error.filename).name}"
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError,
                RecursionError, zlib.error) as error:
            detail = f"Missing field {error}" if isinstance(error, KeyError) else str(error)
        run["errors"].append(f"{label}: {detail}")
        return False

    def identify():
        document = _run_manifest(root)
        config = document["config"]
        env = config["environment"]
        algorithm = config["algorithm"]
        seeds = config["training"]["policy_seeds"]
        _require(seed is not None or len(seeds) == 1, "Choose a learner from this multi-seed study")
        chosen = seeds[0] if seed is None else seed
        _require(type(chosen) is int and chosen in seeds, "Learner seed does not belong to this study")
        _require(env["kind"] == "junction" and env["scenario"] in JUNCTIONS and not env.get("stage_indices"),
                 "Inspection currently supports catalogued junctions with the full stage set")
        _require(isinstance(document["started_at_utc"], str) and isinstance(algorithm["name"], str),
                 "Invalid run identity")
        run["provenance"] = {k: document.get(k) for k in ("source_revision","runtime","schema_version")}
        stages = JUNCTIONS[env["scenario"]].stages
        run.update(config=config, learnerCount=len(seeds), started_at=document["started_at_utc"], reward=env["reward"],
                   input_name=algorithm.get("inputs", "raw"), stage_names=[s.name for s in stages],
                   movements=[list(s.movements) for s in stages])
        run["learner"].update(algorithm=algorithm["name"], seed=chosen)

    if read("Run manifest", identify):
        directory = policy_directory(root, run["learner"]["seed"])
        read("Training", _training, directory, run, mode)
        if mode != "episode":
            read("Validation", _scores, root, run, True)
            read("Final evaluation", _scores, root, run, False)
            read("Source report", _report, root, run)
        if run["learner"]["checkpoint"]:
            read("Recorded experience", _recording, directory, run, mode, selected)
    run.pop("_scoredCheckpoints", None)
    return run


def load_run(root: Path, seed=None):
    return _load(root, "full", seed=seed)


def load_catalog_entry(root: Path, seed=None):
    """Summary for the library. Does not decode transitions or read model files."""
    run = _load(root, "catalog", seed=seed)
    for field in ("training", "validation", "decisions", "stages", "stage_names", "movements",
                  "timing", "availableEpisodes"):
        del run[field]
    return run


def load_series(root: Path, seed=None):
    """Comparison data with validated training, validation and held-out measurements."""
    return _load(root, "series", seed=seed)


def load_episode(root: Path, episode: int, seed=None):
    """One episode only. Zero selects the first available committed episode."""
    return _load(root, "episode", episode, seed)
