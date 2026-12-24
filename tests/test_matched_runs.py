"""Local runs keep explicit seeds through training and held-out evaluation."""

import json
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

import pytest

from junctionrl.cli import main
from junctionrl.experiments.config import demand_profile, load_config
from junctionrl.experiments.storage import latest_checkpoint, read_json
from junctionrl.junctions import write_routes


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
    # Compare both intervals to the same reference plan, including exact turns
    # and departure times. Equal vehicle counts would not establish this.
    routes = tmp_path / "expected.rou.xml"
    expected = {}
    for draw in [*traffic, 23, 24, 25]:
        write_routes(routes, "protected_cross", demand_profile("arterial"), draw, 108)
        expected[draw] = sha256(routes.read_bytes()).hexdigest()
    for seed in seeds:
        _, state = latest_checkpoint(run / "policies" / str(seed))
        assert [episode["traffic_seed"] for episode in state["episodes"]] == traffic
        assert [episode["traffic_metrics"]["routes_sha256"] for episode in state["episodes"]] == [
            expected[draw] for draw in traffic
        ]
        assert state["decisions"] == 6 * (108 // seconds)

    main(["validate-checkpoints", *args])
    rows = read_json(run / "checkpoint-validation.json")["pairs"]
    assert all(row["metrics"]["routes_sha256"] == expected[23] for row in rows)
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
        for metrics in [*pair["policies"].values(), *pair["baselines"].values()]:
            assert metrics["routes_sha256"] == expected[pair["traffic_seed"]]
    main(["report", *args])
    assert read_json(run / "report.json")["routes_verified"] is True
    assert (run / "summary.md").is_file()
