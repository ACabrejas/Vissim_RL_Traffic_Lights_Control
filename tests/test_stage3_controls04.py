"""Exercise shared reviewed scientific controls without launching SUMO."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from junctionrl.dataset import DatasetWriter
from junctionrl.experiments.config import normalize
from junctionrl.gui.execution import observation_review, reward_review, starter
from junctionrl.reconstruction import qualify_recording


def test_profiles_are_opt_in_and_preview_the_real_junction_frame_width():
    config = starter()["config"]
    assert "observation_profile" not in normalize(config)["environment"]
    modified = deepcopy(config)
    modified["environment"].update(scenario="five_leg", observation_profile={
        "version": 1, "fields": ["queues", "remaining_time"], "history": 2,
    })
    with pytest.raises(ValueError, match="requires algorithm.inputs: raw"):
        normalize(modified)
    modified["algorithm"]["inputs"] = "raw"
    profile = observation_review(normalize(modified))["profile"]
    assert profile["frameWidth"] == 19
    assert profile["observationWidth"] == 38
    assert profile["frameOrder"] == "oldest_to_newest"
    assert profile["omitsNativeFields"]


@pytest.mark.parametrize("metadata", [
    {"observation_profile": {"version": 1, "fields": ["queues", "remaining_time"], "history": 2}},
    {"reward_combination": {"version": 1}},
])
def test_exact_replay_refuses_new_protocols(tmp_path, metadata):
    DatasetWriter(tmp_path, metadata)
    with pytest.raises(ValueError, match="Exact replay does not support observation profiles"):
        qualify_recording(tmp_path, "sample")


def _weighted_config():
    config = starter()["config"]
    del config["environment"]["reward"]
    config["environment"]["reward_combination"] = {"version": 1, "terms": [
        {"name": "queue_integral", "weight": 0.5},
        {"name": "switch_penalty", "weight": 2},
    ]}
    return config


def test_weighted_reward_consumes_one_completed_measurement_window(monkeypatch):
    import gymnasium as gym

    from junctionrl.demand import PROFILES
    from junctionrl.experiments import traffic
    from junctionrl.reward_catalog import RewardMeasurements

    config = normalize(_weighted_config())
    assert normalize(config) == config
    assert reward_review(config)["combination"]["terms"][1]["parameters"] == {"penalty": 1.0}
    calls = []

    class SyntheticJunction(gym.Env):
        def step(self, action):
            calls.append(action)
            measured.ticks, measured.queue, measured.switches = 4, 24, 2
            return "sample", -999, True, False, {"sim_time_s": 4, "step_duration_s": 4}

    def base(config):
        assert config["reward"] == "queue_sum"
        return SyntheticJunction()

    monkeypatch.setattr(traffic, "_base_environment", base)
    measured = traffic.make_environment(config["environment"], profile="minimal")
    assert not measured.signals_only
    measured.sim = SimpleNamespace(demand=PROFILES["balanced"], duration=4, scenario="protected_cross")
    measured.entry_losses, measured.stop_age = {}, {}
    measured.previous = RewardMeasurements(duration_seconds=1, queues=(0,))
    measured.queues, measured.signals, measured.incoming, measured.waits = (4,), ("tl",), {}, []
    measured.speed = measured.normalized = measured.momentum = 0
    obs, reward, done, truncated, info = measured.step(1)
    assert calls == [1]
    assert (obs, reward, done, truncated) == ("sample", -16, True, False)
    assert info["measurements"]["queue_seconds"] == 24


def test_weighted_reward_refuses_conflicts_and_zero_demand():
    config = _weighted_config()
    config["environment"]["reward"] = "queue_sum"
    with pytest.raises(ValueError, match="requires reward: weighted"):
        normalize(config)
    del config["environment"]["reward"]
    config["environment"]["reward_combination"]["terms"][1] = {"name": "wait_time_ad", "weight": 1}
    config["environment"]["demand"] = {arm: [0] for arm in "NESW"}
    with pytest.raises(ValueError, match="positive demand"):
        normalize(config)
