"""Named, editable experiment configurations shared across clients."""

from copy import deepcopy
from collections import Counter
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
    "tempe_i744": {
        "description": "Sim2Signal Tempe i744 with protected stages and three additional references.",
        "assumptions": [
            "Two 300-second training episodes, a separate validation window and three held-out windows.",
            "Each window starts empty. Set duration_s to 1200 to use the full window.",
            "All six windows come from one authored demand trace. They do not establish independent demand replication.",
            "Webster uses training-window calibration. Max-pressure assigns equal turn shares to each permitted destination "
            "from a lane and uses unit service weights. These are explicit modelling assumptions.",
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


def _tempe_config():
    from ..tempe_i744 import SCENARIO, controlled_links

    links = controlled_links()
    choices = Counter(link.incoming_lane for link in links)
    movements = [dict(incoming_lane=link.incoming_lane, outgoing_lane=link.outgoing_lane,
                      turn_ratio=1 / choices[link.incoming_lane], service_weight=1.0) for link in links]
    return dict(
        environment=dict(kind="junction", scenario=SCENARIO, duration_s=300, decision_s=1, reward="queue_sum"),
        algorithm=dict(name="ppo", device="cpu", inputs="traffic_v1", parameters=dict(n_steps=20, batch_size=20, n_epochs=1)),
        training=dict(episodes=2, policy_seeds=[11], traffic_seeds=[30, 31], checkpoint_every_episodes=1),
        validation=dict(traffic_seeds=[40]),
        evaluation=dict(traffic_seeds=[50, 51, 52], reference_controllers=dict(
            webster=dict(green_s=[19, 9, 11, 14], cycle_s=81,
                         plan_sha256="127b6c9c18ad0c7afd504e18fcd1606c7d1883693aa351967078d80d7040a8a0",
                         source=dict(tool_revision="SUMO v1.29.0 tlsCycleAdaptation.py",
                                     calibration_routes_sha256="36692ec35f164f8064508dce255ee0f802"
                                                               "a4274dc3636802a680f65f6217714f")),
            detector_actuated=dict(gap_s=3, detector_distance_m=25),
            max_pressure=dict(movements=movements)),
            detector_dropout=dict(lane_id=links[0].incoming_lane, seed=1041, start_s=90, end_s=240,
                                  duration_s=60, fallback=0)),
    )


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
    if not isinstance(name, str) or name not in _DESCRIPTIONS:
        raise ValueError(f"Unknown preset {name!r}. Choose from {', '.join(_DESCRIPTIONS)}")
    config = _tempe_config() if name == "tempe_i744" else deepcopy(_CONFIGS[name])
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
