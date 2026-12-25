"""Check opt-in reference settings without launching SUMO."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from junctionrl.experiments.config import normalize, reference_controls
from junctionrl.experiments.traffic import make_environment
from junctionrl.gui.execution import starter
from junctionrl.junction_env import JunctionEnv
from junctionrl.simulators import sumo


def test_fixed_reference_setting_round_trips_into_the_environment(monkeypatch):
    config = starter()["config"]
    assert "fixed_green_s" not in normalize(config)["environment"]
    assert reference_controls(config)["fixedGreenSeconds"] == 24
    factory = Mock()
    monkeypatch.setattr(sumo, "make_env", factory)
    for bad in (True, 5, 46, 12.5):
        config["environment"]["fixed_green_s"] = bad
        with pytest.raises(ValueError, match="fixed_green_s"):
            normalize(config)
    config["environment"]["fixed_green_s"] = 12
    normalized = normalize(config)
    assert reference_controls(normalized)["fixedGreenSeconds"] == 12
    make_environment(normalized["environment"])
    assert factory.call_args.kwargs["fixed_green_s"] == 12


def test_fixed_reference_uses_the_requested_threshold_at_decision_boundaries():
    clock = SimpleNamespace(stage=0, target_stage=0, green_age_s=12)
    env = SimpleNamespace(_conn=object(), clock=clock, decision_s=3, _cycle=(0, 1), fixed_green_s=24)
    assert JunctionEnv.baseline(env, "fixed") == 0
    env.fixed_green_s = 12
    assert JunctionEnv.baseline(env, "fixed") == 1


def test_explicit_signal_timing_is_normalized_and_forwarded(monkeypatch):
    config = starter()["config"]
    assert "signal_timing" not in normalize(config)["environment"]
    factory = Mock()
    monkeypatch.setattr(sumo, "make_env", factory)
    config["environment"]["signal_timing"] = {"minimum_green_s": 10, "maximum_green_s": 8}
    with pytest.raises(ValueError, match="maximum_green_s"):
        normalize(config)
    config["environment"]["signal_timing"] = {"minimum_green_s": 10, "maximum_green_s": None}
    normalized = normalize(config)
    timing = reference_controls(normalized)["signalTiming"]
    assert timing == dict(minimum_green_s=10, maximum_green_s=None, amber_s=3, all_red_s=3)
    make_environment(normalized["environment"])
    assert factory.call_args.kwargs["timing"].minimum_green_s == 10
    assert factory.call_args.kwargs["timing"].maximum_green_s is None
