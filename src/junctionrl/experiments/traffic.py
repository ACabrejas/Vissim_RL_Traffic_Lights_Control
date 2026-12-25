"""Shared environment creation and matched SUMO evaluation."""

from ..control import TwoStageTiming
from ..detector_fault import AFFECTED_REFERENCES, normalize_detector_dropout
from ..experiment import evaluate as evaluate_cross
from ..experiment import longest_queue
from ..reference_control import REFERENCE_IDS, TEMPE_SCENARIO, normalize_reference_controllers
from ..rewards import queue_squared, queue_sum
from .config import demand_profile, native_rewards


def _settings(config):
    settings = {
        **{key: config[key] for key in ("composition", "pedestrians") if key in config},
        "scenario": config["scenario"],
        "duration": config["duration_s"],
    }
    if config["scenario"] != TEMPE_SCENARIO:
        settings["demand"] = demand_profile(config["demand"])
    return settings


def make_environment(config, *, profile=None):
    return _environment(config, profile=profile)


def _environment(config, *, profile=None, evaluation_reference=None, dropout=None):
    defaults = native_rewards(config["kind"])
    combination = config.get("reward_combination")
    catalogue = config["reward"] if combination is None and config["reward"] not in defaults else None
    base_config = dict(config, reward=defaults[0]) if catalogue or combination else config
    env = (_base_environment(base_config) if evaluation_reference is None and dropout is None else
           _base_environment(base_config, evaluation_reference=evaluation_reference, dropout=dropout))
    if profile or catalogue or combination:
        env = measured_environment(env, profile, catalogue, parameters=config.get("reward_parameters"),
                                   combination=combination)
    if "interval_reward" in config:
        from .interval import IntervalReward
        env = IntervalReward(env, **config["interval_reward"])
    if "observation_profile" in config:
        from .observation_profile import wrap_observation

        env = wrap_observation(env, config["observation_profile"])
    return env


def measured_environment(env, profile, reward=None, *, parameters=None, combination=None):
    """Attach the selected SUMO measurement profile and optional catalogue reward."""
    from ..measurements import MeasuredEnv

    return MeasuredEnv(env, reward, parameters=parameters, combination=combination,
                       diagnostic=profile == "diagnostic", signals_only=profile == "minimal")


def _base_environment(config, *, evaluation_reference=None, dropout=None):
    from ..simulators.sumo import make_env

    settings = _settings(config)
    kind = config["kind"]
    if kind == "corridor":
        settings.update(spacing=config["spacing_m"], reward_mode=config["reward"],
                        focus_junction=config["focus_junction"])
    else:
        settings["reward_fn"] = {"queue_sum": queue_sum, "queue_squared": queue_squared}[config["reward"]]
        if kind == "junction":
            settings.update(stage_indices=config.get("stage_indices"), decision_s=config.get("decision_s", 3))
            if evaluation_reference is not None:
                settings["evaluation_reference"] = evaluation_reference
            if dropout is not None:
                settings["detector_dropout"] = dropout
            if "signal_timing" in config:
                from .config import junction_timing

                settings["timing"] = junction_timing(config)
            if "fixed_green_s" in config:
                settings["fixed_green_s"] = config["fixed_green_s"]
        else:
            settings["detailed"] = True
    return make_env(**settings)


def decision_bound(config):
    """Upper-bound decisions in a complete episode for SB3's step schedule."""
    if config["kind"] == "single_cross":
        timing = TwoStageTiming()
        interval = min(timing.minimum_green_s, timing.extension_s)
    elif config["kind"] == "corridor":
        from ..corridor_env import DECISION_INTERVAL_S

        interval = DECISION_INTERVAL_S
    else:
        interval = config.get("decision_s", 3)
    return (config["duration_s"] + interval - 1) // interval


def _evaluate_episode(environment, seed, policy):
    """Evaluate until the configured horizon and collect reward and traffic totals."""
    try:
        state, info = environment.reset(options={"sumo_seed": seed})
        if info["sumo_seed"] != seed:
            raise RuntimeError("The environment did not use the requested SUMO seed")
        episode_return = 0.0
        terminated = False
        while not terminated:
            state, reward, terminated, truncated, info = environment.step(policy(state))
            if truncated:
                raise RuntimeError("The SUMO episode ended before reaching the configured horizon")
            episode_return += float(reward)
        if info["sim_time_s"] != environment.unwrapped.duration:
            raise RuntimeError("The SUMO evaluation ended at a different time from the configured horizon")
        return {
            "sumo_seed": seed,
            "evaluation_seconds": info["sim_time_s"],
            "episode_return": episode_return,
            "traffic_metrics": info["traffic_metrics"],
        }
    finally:
        environment.close()


def evaluate_model(environment, seed, model):
    """Evaluate a trained SB3 model on a specified SUMO seed."""
    from .policies import episode_policy
    return _evaluate_episode(environment, seed, episode_policy(environment, model))


def learned_metrics(config, seed, model, *, dropout=None):
    environment = (make_environment(config) if dropout is None else
                   _environment(config, dropout=normalize_detector_dropout(dropout, config)))
    return evaluate_model(environment, seed, model)["traffic_metrics"]


def queue_baseline(environment, state):
    """Select a queue-based stage request for the environment's observation."""
    return environment.baseline("queue", state)


def baseline_metrics(config, seed, name, *, reference=None, dropout=None):
    evaluation_reference = None
    if name in REFERENCE_IDS:
        settings = normalize_reference_controllers({name: reference}, config)[name]
        evaluation_reference = (name, settings)
    elif name not in ("fixed", "queue") or reference is not None:
        raise ValueError("Expected fixed, queue or a configured evaluation reference")
    if dropout is not None:
        if name not in AFFECTED_REFERENCES:
            raise ValueError(f"detector_dropout does not affect the {name} controller")
        dropout = normalize_detector_dropout(dropout, config)
    if config["kind"] == "single_cross":
        policy = None if name == "fixed" else longest_queue
        return evaluate_cross(policy, seed=seed, detailed=True, **_settings(config))
    if config["kind"] == "corridor" and name == "fixed":
        from ..corridor_run import run

        return run("fixed", seed=seed, spacing=config["spacing_m"], **_settings(config))["metrics"]

    environment = (make_environment(config) if evaluation_reference is None and dropout is None else
                   _environment(config, evaluation_reference=evaluation_reference, dropout=dropout))

    def policy(state):
        if config["kind"] == "junction" and name != "queue":
            return environment.unwrapped.baseline(name)
        return queue_baseline(environment.unwrapped, state)

    return _evaluate_episode(environment, seed, policy)["traffic_metrics"]
