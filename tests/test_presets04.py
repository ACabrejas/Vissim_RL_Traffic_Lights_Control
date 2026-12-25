"""Shared named presets stay editable and round-trip through public configs."""

import json
from math import exp

import pytest

from junctionrl import study
from junctionrl.cli import main
from junctionrl.experiments.config import load_config, normalize
from junctionrl.experiments.presets import dump_config, get_preset, list_presets
from junctionrl.gui.execution import starter


def test_demo_matches_starter_and_keeps_its_recording_limit():
    demo = get_preset("demo")
    assert demo == normalize(starter()["config"])
    catalog = study.discover()
    assert catalog["template"] == catalog["presets"]["demo"]["config"] == demo
    assert demo["environment"]["duration_s"] == 108
    assert demo["training"]["recording"]["byte_limit"] == 1_000_000


def test_research_assumptions_match_settings():
    config = get_preset("research")
    params = config["algorithm"]["parameters"]
    env = config["environment"]
    training = config["training"]
    assert params["gamma"] == exp(-env["decision_s"] / env["interval_reward"]["discount_s"])
    assert env["duration_s"] % env["decision_s"] == 0
    assert training["episodes"] * (env["duration_s"] // env["decision_s"]) % params["n_steps"] == 0
    assert len(training["policy_seeds"]) == 3
    assert len(training["traffic_seeds"]) == training["episodes"] == 64
    assert len(config["validation"]["traffic_seeds"]) == 4
    assert len(config["evaluation"]["traffic_seeds"]) == 8
    assert training["recording"].get("byte_limit") is None


@pytest.mark.parametrize("name", ["demo", "research", "tempe_i744"])
def test_yaml_round_trip(tmp_path, name):
    path = tmp_path / "experiment.yaml"
    config = get_preset(name)
    path.write_text(dump_config(config), encoding="utf-8")
    assert load_config(path) == config


def test_cli_exports_reviewable_yaml_and_protects_existing_files(tmp_path, capsys):
    path = tmp_path / "trial.yaml"
    main(["preset", "demo", "--output", str(path)])
    assert not capsys.readouterr().out
    assert load_config(path) == get_preset("demo")
    main(["check-config", "--config", str(path), "--preview"])
    result = json.loads(capsys.readouterr().out)
    assert result["config"] == get_preset("demo")
    assert result["exposure"]["training"]["requested_episodes_per_learner"] == 6
    with pytest.raises(SystemExit) as error:
        main(["preset", "research", "--output", str(path)])
    assert error.value.code == 2
    assert load_config(path) == get_preset("demo")


def test_changed_preset_requires_fresh_review(tmp_path, monkeypatch):
    def unexpected_submit(*args, **kwargs):
        pytest.fail("Submission must require fresh approval")

    monkeypatch.setattr(study.runner, "submit", unexpected_submit)
    request = dict(schemaVersion=1, target="local", metrics=["mean_queue_vehicles"], configs=[get_preset("demo")])
    original = study.preview(tmp_path, request)
    path = tmp_path / "experiment.yaml"
    path.write_text(dump_config(request["configs"][0]), encoding="utf-8")
    request["configs"] = [load_config(path)]
    assert study.preview(tmp_path, request)["studyId"] == original["studyId"]

    request["configs"] = [get_preset("demo", {"environment": {"decision_s": 6}})]
    changed = study.preview(tmp_path, request)
    assert changed["definition"]["definitionId"] != original["definition"]["definitionId"]
    with pytest.raises(ValueError, match="fresh approval"):
        study.run(tmp_path, request, original["studyId"])


def test_nested_overrides_and_metadata_are_independent_copies():
    training_seeds = [11, 12]
    config = get_preset("demo", {"training": {"policy_seeds": training_seeds,
                                              "recording": {"every_episodes": 2}}})
    assert config["training"]["policy_seeds"] == training_seeds
    assert config["training"]["recording"] == {
        "profile": "research", "every_episodes": 2, "byte_limit": 1_000_000,
    }
    config["training"]["policy_seeds"].append(13)
    assert training_seeds == [11, 12]
    assert get_preset("demo")["training"]["policy_seeds"] == [11]

    catalog = list_presets()
    assert set(catalog) == {"demo", "research", "tempe_i744"}
    catalog["research"]["assumptions"].clear()
    assert list_presets()["research"]["assumptions"]


def test_algorithm_change_uses_its_own_defaults():
    config = get_preset("demo", {"algorithm": {"name": "dqn", "parameters": {"learning_starts": 24}}})
    assert config["algorithm"]["parameters"] == {"learning_starts": 24, "buffer_size": 20_000}


@pytest.mark.parametrize(("overrides", "message"), [
    ({"tracking": {}}, "Unknown config keys: tracking"),
    ({"environment": {"duration": 90}}, "Unknown environment keys: duration"),
    ({"algorithm": {"parameters": {"n_step": 8}}}, "Unknown algorithm.parameters keys: n_step"),
    ({"validation": {"traffic_seeds": [101]}}, "traffic seeds must be disjoint"),
    ([], "Preset overrides must be a mapping"),
])
def test_invalid_overrides(overrides, message):
    with pytest.raises(ValueError, match=message):
        get_preset("demo", overrides)


def test_unknown_preset_lists_choices():
    with pytest.raises(ValueError, match="Choose from demo, research"):
        get_preset("typo")
