from copy import deepcopy
from pathlib import Path

import pytest

from junctionrl.experiments.storage import read_json
from junctionrl.sweep import _plan, run_sweep


def _config():
    return {
        "root": "results",
        "seed": 1234,
        "tasks": [
            {
                "id": "training", "kind": "train",
                "seed_counts": {"policies": 1, "training": 2, "validation": 1, "evaluation": 1},
                "config": {
                    "environment": {"kind": "single_cross", "scenario": "short_blocks", "duration_s": 12},
                    "algorithm": {"name": "dqn", "device": "cpu"},
                    "training": {"episodes": 1, "checkpoint_every_episodes": 1},
                },
            },
            {"id": "evaluation", "kind": "evaluate", "train_task": "training"},
            {"id": "collection", "kind": "collect",
             "settings": {"scenario": "protected_cross", "duration": 12, "episodes": 2}},
        ],
    }


def test_plan_assigns_distinct_seeds_and_survives_reordering():
    config = _config()
    plan = _plan(config)
    config["tasks"].reverse()
    assert _plan(config) == plan
    seeds = [
        seed for task in plan["tasks"]
        for group in task["seeds"].values()
        for seed in group
    ]
    assert len(seeds) == len(set(seeds)) == 7
    first, second = plan["tasks"][0]["seeds"]["collection"]
    assert second == first + 1
    config["seed"] += 1
    assert _plan(config) != plan


def test_dependency_and_seed_validation():
    config = _config()
    config["tasks"][1]["train_task"] = "collection"
    with pytest.raises(ValueError, match="must be a sweep training task"):
        _plan(config)
    config = _config()
    config["tasks"][0]["config"]["training"]["traffic_seeds"] = [1]
    with pytest.raises(ValueError, match="seed_counts"):
        _plan(config)


@pytest.mark.parametrize("mutation", ["duplicate", "path", "seed", "workers"])
def test_bad_input_cannot_create_sweep_directory(tmp_path, mutation):
    config = _config()
    workers = 1
    if mutation == "duplicate":
        config["tasks"].append(config["tasks"][0])
    elif mutation == "path":
        config["tasks"][0]["id"] = "../other"
    elif mutation == "seed":
        config["seed"] = True
    else:
        workers = 0
    with pytest.raises(ValueError):
        run_sweep(config, base_directory=tmp_path, workers=workers)
    assert list(tmp_path.iterdir()) == []


def test_spawn_train_evaluate_and_resume(tmp_path, monkeypatch):
    pytest.importorskip("stable_baselines3")
    pytest.importorskip("sumo")
    monkeypatch.setenv("OMP_NUM_THREADS", "1")
    monkeypatch.setenv("MKL_NUM_THREADS", "1")
    config = _config()
    second = deepcopy(config["tasks"][0])
    second["id"] = "second"
    config["tasks"].append(second)

    first = run_sweep(config, base_directory=tmp_path, workers=2)
    assert first["counts"] == {"complete": 4, "failed": 0, "blocked": 0}, first
    root = Path(first["root"])
    assert read_json(root / "summary.json") == first
    training = root / "task-training"
    assert (training / "run" / "report.json").is_file()
    evaluation = root / "task-evaluation" / "result.json"
    first_mtime = evaluation.stat().st_mtime_ns

    (training / "result.json").unlink()
    (root / "task-collection" / "result.json").unlink()
    assert run_sweep(config, base_directory=tmp_path) == first
    assert evaluation.stat().st_mtime_ns == first_mtime
    config["seed"] += 1
    with pytest.raises(ValueError, match="different sweep plan"):
        run_sweep(config, base_directory=tmp_path)


def test_failed_training_blocks_evaluation_and_keeps_summary(tmp_path):
    config = _config()
    config["tasks"].pop()
    config["tasks"][0]["config"]["algorithm"]["device"] = "unknown-device"
    summary = run_sweep(config, base_directory=tmp_path, workers=2)
    assert summary["counts"] == {"complete": 0, "failed": 1, "blocked": 1}
    assert read_json(tmp_path / "results" / "summary.json") == summary

def test_summary_rebases_receipts_from_another_mount(tmp_path):
    import json
    from junctionrl.sweep import _result

    original = "/work/old/task-fit/run"
    training = dict(run=original, validation=original + "/validation.json",
                    policies=[dict(policy_seed=4, experience=original + "/policies/4/experience")])
    evaluation = dict(raw_measurements=original + "/evaluation.json")
    run = tmp_path / "task-fit" / "run"
    for task, payload in [
        (dict(id="fit", kind="train"), training),
        (dict(id="score", kind="evaluate", train_task="fit"), evaluation),
    ]:
        receipt = tmp_path / ("task-" + task["id"]) / "result.json"
        receipt.parent.mkdir()
        text = json.dumps(dict(id=task["id"], kind=task["kind"], result=payload, status="complete"))
        receipt.write_text(text, encoding="utf8")
        result = _result(tmp_path, task)["result"]
        assert receipt.read_text(encoding="utf8") == text
        if task["kind"] == "train":
            assert result["run"] == str(run)
            assert result["validation"] == str(run / "validation.json")
            assert result["policies"][0]["experience"] == str(run / "policies/4/experience")
        else:
            assert result["raw_measurements"] == str(run / "evaluation.json")
