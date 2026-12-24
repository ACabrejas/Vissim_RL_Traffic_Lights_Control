"""Collect complete SUMO episodes under a named controller or a Python policy."""

from dataclasses import asdict
from pathlib import Path

from .dataset import Dataset, DatasetWriter
from .experiments.storage import runtime, source_revision


def _constraints(base):
    """Keep the original study scripts compatible with the environment method."""
    return base.decision_constraints()


def _action(base, controller, state):
    if callable(controller):
        return controller(state.copy())
    if controller == "random":
        return base.action_space.sample()
    return base.baseline(controller, state)


def transition_row(state, action, limits, successor, reward, done, truncated, result):
    """Encode one complete decision in the standard offline format."""
    row = dict(time_s=result["sim_time_s"] - result["step_duration_s"], duration_s=result["step_duration_s"],
               observation=state.tolist(), next_observation=successor.tolist(),
               action=action.tolist() if hasattr(action, "tolist") else action,
               executed=result["signal_intervals"], constraints=limits,
               reward=float(reward), terminated=bool(done), truncated=bool(truncated))
    for key in ("measurements", "queue_trace", "traffic_metrics", "second_scores"):
        if key in result:
            row[key] = result[key]
    return row


def _episode(env, controller, seed, *, masked=False):
    env.action_space.seed(seed)
    state, info = env.reset(seed=seed, options={"sumo_seed": seed})
    if info["sumo_seed"] != seed:
        raise RuntimeError("The environment did not use the collection seed")
    base = env.unwrapped
    rows = []
    while True:
        limits = base.decision_constraints()
        if masked:
            mask = base.request_mask()
        action = _action(base, controller, state)
        successor, reward, done, truncated, result = env.step(action)
        rows.append(transition_row(state, action, limits, successor, reward, done, truncated, result))
        if masked:
            rows[-1]["action_mask"] = mask
        if done or truncated:
            return rows
        state = successor


def _validate_collection(profile, seed, episodes):
    from .sumo import MAX_SEED

    if profile not in ("minimal", "research", "diagnostic"):
        raise ValueError("Choose minimal, research or diagnostic")
    if type(episodes) is not int or episodes < 1 or type(seed) is not int or not 0 <= seed <= MAX_SEED - episodes + 1:
        raise ValueError("Provide a positive episode count and valid traffic seeds")


def _collect_episodes(directory, env, metadata, seed, episodes, byte_limit, policy_for_episode, *, masked=False):
    writer = DatasetWriter(directory, metadata, byte_limit=byte_limit)
    data = Dataset(directory)
    existing = data.ids()
    scenario = metadata["scenario"]
    for traffic in range(seed, seed + episodes):
        key = f"{scenario}:{traffic}"
        if key not in existing:
            rows = _episode(env, policy_for_episode(), traffic, masked=masked)
            writer.write_episode(key, rows, seed=traffic)
    return data.validate()


def collect(directory: Path, *, scenario="protected_cross", duration=300, episodes=1,
            seed=1001, controller="queue", profile="research", composition="cars",
            pedestrians=0, demand="balanced", reward=None, reward_parameters=None, provenance=None,
            byte_limit=1_000_000_000, interventions=None):
    """Write one atomic block per episode. Resume at missing traffic seeds.

    For custom controllers pass a callable and a provenance dictionary with
    its name, exploration settings and checkpoint identity. Reset recurrent
    policy state in a separate invocation for each episode.
    """
    from .experiments.config import demand_profile, native_rewards, scenario_kind
    from .experiments.traffic import measured_environment
    from .online_rewards import validate_online_reward
    from .simulators.sumo import make_env

    _validate_collection(profile, seed, episodes)
    if callable(controller):
        if not provenance or not provenance.get("name"):
            raise ValueError("Provide policy provenance including name")
        name = provenance["name"]
    elif controller in ("fixed", "queue", "random"):
        name = controller
    else:
        raise ValueError("Choose fixed, queue, random or a Python callable")
    if reward is not None:
        validate_online_reward(reward, pedestrians, reward_parameters)
    traffic = demand_profile(demand)
    base = make_env(scenario, duration=duration, demand=traffic,
                    composition=composition, pedestrians=pedestrians)
    kind = scenario_kind(scenario)
    # Junction and corridor sum per-second scores over the decision window.
    native = native_rewards(kind)[0] if kind == "single_cross" else "queue_integral"
    metadata = dict(scenario=scenario, duration=duration, demand=demand, rates=traffic.rates,
                    composition=composition, pedestrians=pedestrians, timing=asdict(base.timing),
                    controller=name, policy=provenance, reward=reward or native, profile=profile,
                    reward_parameters=reward_parameters or {},
                    interventions=interventions, runtime=runtime(), source=source_revision())
    with measured_environment(base, profile, reward, parameters=reward_parameters) as env:
        return _collect_episodes(directory, env, metadata, seed, episodes, byte_limit, lambda: controller)


def collect_checkpoint(directory, run, *, policy_seed=None, checkpoint="latest",
                       seed=1001, episodes=1, profile="research", byte_limit=1_000_000_000):
    """Collect new deterministic trajectories from a trusted local training checkpoint."""
    from hashlib import sha256
    from .experiments.algorithms import REGISTRY
    from .experiments.policies import episode_policy
    from .experiments.storage import manifest, select_checkpoint
    from .experiments.traffic import make_environment

    _validate_collection(profile, seed, episodes)
    run = Path(run)
    config = manifest(run)["config"]
    selected, policy_seed = select_checkpoint(run, config, policy_seed, checkpoint)
    weights = selected / "model.zip"
    name = config["algorithm"]["name"]
    spec = REGISTRY[name]
    model = spec.resolve().load(weights, device="cpu")
    settings = config["environment"]
    with make_environment(settings, profile=profile) as env:
        metadata = dict(**settings, controller=name, policy=config["algorithm"], policy_seed=policy_seed,
                        checkpoint=selected.name, checkpoint_sha256=sha256(weights.read_bytes()).hexdigest(),
                        exploration="deterministic", duration=settings["duration_s"], profile=profile,
                        timing=asdict(env.unwrapped.timing),
                        runtime=runtime(), source=source_revision())
        if "interval_reward" in settings:
            metadata["reward"] = "interval/" + settings["interval_reward"]["objective"]
        return _collect_episodes(directory, env, metadata, seed, episodes, byte_limit,
                                 lambda: episode_policy(env, model), masked=spec.masked)
