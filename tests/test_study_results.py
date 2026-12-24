"""Held-out results from small, portable local runner fixtures."""

from hashlib import sha256
import json

import pytest

from junctionrl.experiments.config import normalize
from junctionrl.experiments.receipts import record_report
from junctionrl.experiments.reporting import METRICS as REPORTED
from junctionrl.experiments.storage import read_json, write_json
from junctionrl.gui.execution import starter
from junctionrl.study_results import METRICS, results, supported_metrics


def test_catalogue():
    assert set(REPORTED) == set(METRICS)
    assert "vehicle_time_loss_s" in supported_metrics("single_cross")
    assert "teleports" not in supported_metrics("single_cross")
    assert "colliding_vehicles" in supported_metrics("junction")
    assert "vehicle_time_loss_s" not in supported_metrics("corridor")
    assert "stops" in supported_metrics("corridor")
    with pytest.raises(ValueError):
        supported_metrics("unknown")


def _job(folder, count=2):
    pytest.importorskip("yaml")
    job = dict(id=folder.name, target="local", state="completed", exitCode=0, definitionId="d" * 64,
               attempt=1, attemptId="a" * 32, previousAttemptId=None, total=count, yamlDigests=[], results=[])
    seeds = [33, 9, 27]
    checkpoints = {str(s): f"episode-000006-{s}" for s in seeds}
    for index in range(1, count + 1):
        config = starter()["config"]
        config["training"]["policy_seeds"] = seeds
        if index % 2 == 0:
            config["algorithm"] = dict(name="dqn", device="cpu", inputs="traffic_v1", parameters={})
        config = normalize(config)
        root = folder / f"variant-{index}"
        root.mkdir()
        job["results"].append(root.name)
        data = json.dumps(config).encode()
        root.with_suffix(".yaml").write_bytes(data)
        job["yamlDigests"].append(sha256(data).hexdigest())
        write_json(root / "job-receipt.json", dict(schemaVersion=1, jobId=job["id"], target="local",
                   definitionId=job["definitionId"], attemptId=job["attemptId"], variant=index,
                   yamlSha256=job["yamlDigests"][-1]))
        write_json(root / "manifest.json", dict(schema_version=1, config=config))
        for phase in ("evaluation", "validation"):
            pairs = []
            for traffic in config[phase]["traffic_seeds"]:
                shared = dict(scheduled=100, routes_sha256=f"{traffic:064x}")
                policies = {str(s): dict(**shared, arrived=traffic + i * index, vehicle_time_loss_s=i)
                            for i, s in enumerate(seeds)}
                baselines = dict(fixed=shared, queue=shared) if phase == "evaluation" else {}
                pairs.append(dict(traffic_seed=traffic, policies=policies, baselines=baselines))
            write_json(root / f"{phase}.json", dict(phase=phase, checkpoints=checkpoints, pairs=pairs))
        write_json(root / "checkpoint-validation.json", dict(checkpoints=checkpoints))
        write_json(root / "report.json", dict(routes_verified=True, environment=config["environment"],
                   algorithm=config["algorithm"]["name"], evaluation_traffic_seeds=[24, 25],
                   policies=[dict(policy_seed=s, completed_episodes=6, decisions=72, checkpoint=checkpoints[str(s)])
                             for s in seeds]))
        for name in ("report.html", "report.csv", "summary.md", "plot.svg"):
            (root / name).write_text("test")
        record_report(root, ["plot.svg"])
    return job


def test_multiple_learners_variants_and_citations(tmp_path):
    job = _job(tmp_path, 6)
    output = results(tmp_path, job, ["arrived", "vehicle_time_loss_s"])
    assert output["complete"] and len(output["comparisons"]) == 15
    assert output["units"]["vehicle_time_loss_s"] == "vehicle-seconds"
    first = output["variants"][0]
    assert first["coverage"] == dict(expected=6, verified=6)
    assert first["policySeeds"] == [33, 9, 27] and first["trafficSeeds"] == [24, 25]
    assert first["metrics"]["arrived"]["learnerMeans"] == [24.5, 25.5, 26.5]
    assert output["comparisons"][0]["differences"]["arrived"] == dict(
        mean=1, min=0, max=2, learnerMeans=[0, 1, 2])
    assert "variant-1/plot.svg" in {c["path"] for c in first["citations"]}
    for c in first["citations"]:
        assert sha256((tmp_path / c["path"]).read_bytes()).hexdigest() == c["sha256"]
    assert json.loads(json.dumps(output, allow_nan=False)) == output


@pytest.mark.parametrize("metrics", [[], ["unmeasured"], ["arrived", "arrived"], "arrived"])
def test_invalid_request(tmp_path, metrics):
    with pytest.raises(ValueError, match="distinct"):
        results(tmp_path, {}, metrics)


@pytest.mark.parametrize("fault", ["deleted", "checksum", "missing", "stale", "changed", "route", "draw", "validation"])
def test_any_incomplete_variant_blocks_even_other_pairs(tmp_path, fault):
    job = _job(tmp_path, 3)
    root = tmp_path / "variant-2"
    file = root / "evaluation.json"
    evaluation = read_json(file)
    if fault == "deleted":
        file.unlink()
    elif fault == "checksum":
        (root / "plot.svg").write_text("changed")
    elif fault == "missing":
        job["results"].remove(root.name)
    elif fault == "stale":
        receipt = read_json(root / "job-receipt.json")
        write_json(root / "job-receipt.json", dict(receipt, attemptId="b" * 32))
    elif fault == "changed":
        root.with_suffix(".yaml").write_text("changed")
    else:
        if fault == "route":
            evaluation["pairs"][0]["policies"]["33"]["routes_sha256"] = "a" * 64
        if fault == "draw":
            evaluation["pairs"].pop()
        if fault == "validation":
            (root / "validation.json").unlink()
        write_json(file, evaluation)
        record_report(root, ["plot.svg"])
    output = results(tmp_path, job, ["arrived"])
    assert not output["complete"] and not output["comparisons"]
    assert output["variants"][1]["exclusion"]
    assert output["variants"][0]["verified"] and output["variants"][2]["verified"]


def test_null_measurement_preserves_other_metrics(tmp_path):
    job = _job(tmp_path)
    root = tmp_path / "variant-2"
    data = read_json(root / "evaluation.json")
    data["pairs"][0]["policies"]["27"]["vehicle_time_loss_s"] = None
    write_json(root / "evaluation.json", data)
    record_report(root, ["plot.svg"])
    output = results(tmp_path, job, ["vehicle_time_loss_s", "arrived"])
    variant = output["variants"][1]
    assert not output["complete"] and output["comparisons"] == []
    assert variant["coverage"] == dict(expected=6, verified=5)
    assert list(variant["metrics"]) == ["arrived"]
    assert "learner 27, traffic 24" in variant["exclusion"]


def test_changed_demand_only_excludes_unmatched_pairs(tmp_path):
    job = _job(tmp_path, 3)
    root = tmp_path / "variant-2"
    data = read_json(root / "evaluation.json")
    for group in ("policies", "baselines"):
        for row in data["pairs"][0][group].values():
            row["routes_sha256"] = "f" * 64
    write_json(root / "evaluation.json", data)
    record_report(root, ["plot.svg"])
    output = results(tmp_path, job, ["arrived"])
    assert output["complete"]
    assert [(p["left"], p["right"]) for p in output["comparisons"]] == [(1, 3)]


def test_prior_attempt_retained_across_explicit_recovery(tmp_path):
    job = _job(tmp_path)
    first = job["attemptId"]
    job.update(state="failed", exitCode=1, results=["variant-1"])
    assert not results(tmp_path, job, ["arrived"])["comparisons"]
    write_json(tmp_path / f"attempt-{first}.json", job)
    job.update(attempt=2, attemptId="b" * 32, previousAttemptId=first, state="completed", exitCode=0)
    job["results"].append("variant-2")
    path = tmp_path / "variant-2" / "job-receipt.json"
    write_json(path, dict(read_json(path), attemptId="b" * 32, previousAttemptId=first))
    output = results(tmp_path, job, ["arrived"])
    assert output["complete"] and [v["attemptId"] for v in output["variants"]] == [first, "b" * 32]
