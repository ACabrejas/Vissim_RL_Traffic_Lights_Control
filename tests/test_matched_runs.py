"""Local runs keep explicit seeds through training and held-out evaluation."""

import json
from importlib.metadata import version
from pathlib import Path

import pytest

from junctionrl.cli import main
from junctionrl.experiments.config import load_config
from junctionrl.experiments.storage import latest_checkpoint, read_json


CONFIGS = Path(__file__).resolve().parents[1] / "examples" / "configs"


def test_check_config(tmp_path, monkeypatch, capsys):
    pytest.importorskip("yaml")
    monkeypatch.chdir(tmp_path)
    for seconds in (9, 6):
        path = CONFIGS / f"matched-{seconds}s.yaml"
        main(["check-config", "--config", str(path)])
        assert json.loads(capsys.readouterr().out) == {
            "version": version("junctionrl"), "config": load_config(path),
        }
    assert not list(tmp_path.iterdir())
    invalid = tmp_path / "invalid.yaml"
    invalid.write_text("training: [", encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        main(["check-config", "--config", str(invalid)])
    assert error.value.code == 2
    assert not capsys.readouterr().out


@pytest.mark.parametrize("seconds", [9, 6])
def test_matched_local_run(seconds, tmp_path, monkeypatch):
    pytest.importorskip("yaml")
    pytest.importorskip("libsumo")
    pytest.importorskip("stable_baselines3")
    monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")
    path = CONFIGS / f"matched-{seconds}s.yaml"
    run = tmp_path / path.stem
    args = ["--run", str(run)]
    main(["train", "--config", str(path), *args])
    config = read_json(run / "manifest.json")["config"]
    assert config == load_config(path)
    assert config["environment"]["duration_s"] == 108
    assert config["environment"]["decision_s"] == seconds
    assert config["algorithm"]["name"] == "ppo"
    seeds = [11, 12, 13]
    traffic = list(range(101, 107))
    assert config["training"]["policy_seeds"] == seeds
    assert config["training"]["traffic_seeds"] == traffic
    assert config["validation"]["traffic_seeds"] == [23]
    assert config["evaluation"]["traffic_seeds"] == [24, 25]
    for seed in seeds:
        _, state = latest_checkpoint(run / "policies" / str(seed))
        assert [episode["traffic_seed"] for episode in state["episodes"]] == traffic
        assert state["decisions"] == 6 * (108 // seconds)

    main(["validate-checkpoints", *args])
    rows = read_json(run / "checkpoint-validation.json")["pairs"]
    assert sorted((r["policy_seed"], r["completed_episodes"], r["traffic_seed"]) for r in rows) == [
        (seed, episode, 23) for seed in seeds for episode in (2, 4, 6)
    ]
    assert not (run / "evaluation.json").exists()
    main(["evaluate", *args])
    pairs = read_json(run / "evaluation.json")["pairs"]
    assert [p["traffic_seed"] for p in pairs] == [24, 25]
    for pair in pairs:
        assert set(pair["policies"]) == {"11", "12", "13"}
        assert set(pair["baselines"]) == {"fixed", "queue"}
    main(["report", *args])
    assert (run / "summary.md").is_file()
