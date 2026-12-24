"""Discovery works before any optional learning or simulator package is loaded."""

import json
import sys

import pytest

from junctionrl import study_catalog as catalog
from junctionrl.experiments.algorithms import REGISTRY
from junctionrl.experiments.config import normalize, scenario_kind
from junctionrl.study_results import METRICS, supported_metrics


def test_discover_is_json_and_returns_independent_settings():
    before = set(sys.modules)
    data = catalog.discover()
    assert not (set(sys.modules) - before) & {
        "torch", "stable_baselines3", "sb3_contrib", "sumo", "traci", "libsumo", "gymnasium"}
    assert json.loads(json.dumps(data, allow_nan=False)) == data
    assert data["schemaVersion"] == 1
    assert data["version"]
    assert data["metrics"] == METRICS
    assert data["template"] == normalize(data["template"])
    assert data["template"]["algorithm"]["device"] == "cpu"
    data["template"]["training"]["policy_seeds"].clear()
    data["metrics"].clear()
    fresh = catalog.discover()
    assert fresh["template"]["training"]["policy_seeds"]
    assert fresh["metrics"]


def test_catalogue_combinations_follow_the_configuration_validator():
    data = catalog.discover()
    assert data["algorithms"].keys() == REGISTRY.keys()
    assert set(data["kinds"]) == {"junction", "single_cross", "corridor"}
    assert data["targets"]["batch"]["spendingEnabledByDefault"] is False
    assert data["targets"]["batch"]["operatorApprovalRequired"] is True
    assert data["targets"]["batch"]["kinds"] == ["junction"]
    assert data["exportOnly"] == ["slurm"]
    for kind, options in data["kinds"].items():
        assert options["metrics"] == supported_metrics(kind)
        assert set(options["algorithms"]) == {k for k, spec in REGISTRY.items() if kind in spec.kinds}
        assert options["configurableDecisionInterval"] == (kind == "junction")
        for name in options["scenarios"]:
            assert data["scenarios"][name]["kind"] == kind == scenario_kind(name)
        config = data["template"]
        env = config["environment"] = dict(kind=kind, scenario=options["scenarios"][0], duration_s=108)
        for reward in options["rewards"]:
            assert data["reward_descriptions"][reward]
            rule = data["rewardOptions"].get(reward, {})
            env.update(reward=reward, pedestrians=int(rule.get("requiresPedestrians", False)),
                       reward_parameters={k: 1 for k, p in rule.get("parameters", {}).items()
                                          if p["default"] is None})
            assert normalize(config)["environment"]["reward"] == reward


def test_discovery_explains_missing_provider_and_simulator(monkeypatch):
    monkeypatch.delenv("RL_TSC_BACKEND", raising=False)
    monkeypatch.setattr(catalog, "_installed", lambda name: None if name == "sb3-contrib" else "installed")
    monkeypatch.setattr(catalog, "_binary", lambda name: True)
    algorithms = catalog.discover()["algorithms"]
    assert algorithms["ppo"]["locallyRunnable"]
    assert not algorithms["qrdqn"]["locallyRunnable"]
    assert "junctionrl[advanced]" in algorithms["qrdqn"]["reasons"][0]
    monkeypatch.setattr(catalog, "_binary", lambda name: False)
    monkeypatch.setattr(catalog, "_installed", lambda name: None)
    unavailable = catalog.discover()["algorithms"]
    assert not any(info["locallyRunnable"] for info in unavailable.values())
    assert "SUMO" in unavailable["ppo"]["reasons"][0]
    assert "junctionrl[experiment]" in unavailable["ppo"]["reasons"][1]


def test_discovery_respects_backend_without_loading_it(monkeypatch):
    monkeypatch.setenv("RL_TSC_BACKEND", "traci")
    monkeypatch.setattr(catalog, "_installed", lambda name: None if name == "traci" else "installed")
    data = catalog.discover()
    assert data["targets"]["local"]["backend"] == "traci"
    assert not data["algorithms"]["ppo"]["locallyRunnable"]
    monkeypatch.setenv("RL_TSC_BACKEND", "unknown")
    ppo = catalog.discover()["algorithms"]["ppo"]
    assert not ppo["locallyRunnable"]
    assert "RL_TSC_BACKEND" in ppo["reasons"][0]


def test_incompatible_actions_have_a_machine_readable_alternative():
    data = catalog.discover()
    assert "corridor" not in data["algorithms"]["dqn"]["kinds"]
    assert "dqn" not in data["kinds"]["corridor"]["algorithms"]
    assert "ppo" in data["kinds"]["corridor"]["algorithms"]
    config = data["template"]
    config["algorithm"] = {"name": "dqn"}
    config["environment"] = dict(kind="corridor", scenario="pair", duration_s=108)
    with pytest.raises(ValueError, match="corridor action space"):
        normalize(config)
