"""Named, editable experiment configurations shared across clients."""

from copy import deepcopy
import json

from .config import normalize


_DESCRIPTIONS = {
    "demo": {
        "description": "Quick local demonstration with a 1 MB recording limit.",
        "assumptions": [
            "One PPO learner, six 108-second training episodes and two held-out draws.",
            "Use it to check the workflow and inspect decisions. The sample is too small to assess policy quality.",
        ],
    },
    "research": {
        "description": "Editable multi-seed PPO example for a protected junction with arterial demand.",
        "assumptions": [
            "Fixed 900-second episodes start empty and have no separate warm-up or clearance period.",
            "The policy requests a stage every 9 seconds. The junction applies its usual timing constraints.",
            "The interval queue objective weights one-second samples with a 300-second exponential time constant. "
            "The decision discount is derived from that constant and the request interval.",
            "Three learners share 64 distinct training traffic draws, four validation draws and eight held-out draws. "
            "The three traffic splits are disjoint.",
            "The example assumes a fixed training budget and final-checkpoint evaluation. "
            "Choose replication, reference comparisons and primary outcomes for the research question.",
        ],
    },
}

_CONFIGS = {
    "demo": dict(
        environment=dict(kind="junction", scenario="protected_cross", duration_s=108,
                         demand="arterial", reward="queue_sum", decision_s=9),
        algorithm=dict(name="ppo", device="cpu", inputs="traffic_v1",
                       parameters=dict(n_steps=6, batch_size=6)),
        training=dict(episodes=6, policy_seeds=[11], traffic_seeds=list(range(101, 107)),
                      checkpoint_every_episodes=2, tensorboard=False,
                      recording=dict(profile="research", every_episodes=1, byte_limit=1_000_000)),
        validation=dict(traffic_seeds=[23]), evaluation=dict(traffic_seeds=[24, 25]),
    ),
    "research": dict(
        environment=dict(kind="junction", scenario="protected_cross", duration_s=900,
                         demand="arterial", reward="queue_sum", decision_s=9,
                         interval_reward=dict(objective="queue", discount_s=300, scale=1)),
        algorithm=dict(name="ppo", device="cpu", inputs="traffic_v1",
                       parameters=dict(n_steps=128, batch_size=32)),
        training=dict(episodes=64, policy_seeds=[41, 42, 43], traffic_seeds=list(range(10_000, 10_064)),
                      checkpoint_every_episodes=16, tensorboard=False,
                      recording=dict(profile="research", every_episodes=1)),
        validation=dict(traffic_seeds=[501, 502, 503, 504]),
        evaluation=dict(traffic_seeds=list(range(1001, 1009))),
    ),
}


def list_presets():
    """Return names with descriptions and assumptions for display before editing."""
    return deepcopy(_DESCRIPTIONS)


def resolved_presets():
    """Provide independent editable configs and their assumptions to clients."""
    return {name: dict(details, config=get_preset(name)) for name, details in list_presets().items()}


def _update(target, overrides):
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _update(target[key], value)
        else:
            target[key] = value


def get_preset(name, overrides=None):
    """Return a normalized copy with optional nested config overrides.

    Mapping overrides merge recursively and lists replace the full field.
    Changing the algorithm uses its own defaults and explicit parameter overrides.
    The normal config validator rejects unknown keys and incompatible settings.
    """
    if not isinstance(name, str) or name not in _CONFIGS:
        raise ValueError(f"Unknown preset {name!r}. Choose from {', '.join(_CONFIGS)}")
    config = deepcopy(_CONFIGS[name])
    if overrides is not None:
        if not isinstance(overrides, dict):
            raise ValueError("Preset overrides must be a mapping")
        algorithm = overrides.get("algorithm")
        if isinstance(algorithm, dict) and "name" in algorithm and algorithm["name"] != config["algorithm"]["name"]:
            config["algorithm"]["parameters"] = {}
        _update(config, overrides)
    return deepcopy(normalize(config))


def dump_config(config):
    """Export an effective config as YAML readable by config.load_config."""
    try:
        import yaml
    except ImportError:
        raise ValueError("Install PyYAML to export experiment configurations.") from None

    resolved = normalize(config)
    # Copy shared containers so equivalent Python and JSON input produce the same YAML.
    plain = json.loads(json.dumps(resolved, allow_nan=False))
    if plain != resolved:
        raise ValueError("Configuration changed during YAML conversion")
    return yaml.safe_dump(plain, sort_keys=True, allow_unicode=True)
