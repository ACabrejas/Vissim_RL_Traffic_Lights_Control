"""Small paired traces exercise the measurement path without launching SUMO."""

from hashlib import sha256
import json

import pytest

from junctionrl.dataset import DatasetWriter
from junctionrl.experiments.config import normalize
from junctionrl.experiments.receipts import record_report
from junctionrl.experiments.storage import read_json, write_json
from junctionrl.gui.execution import starter
from junctionrl.gui.research_metrics import _response, measure


def test_pending_request_served_at_boundary_before_new_action():
    rows = []
    for instant, stage, signal in [(36, 7, "rrr"), (39, 7, "rrr"), (42, 7, "rrr"),
                                   (45, 6, "Grr"), (48, 4, "rrr"), (51, 4, "rrr")]:
        rows.append(dict(action=stage, executed=[[3, [signal]]], duration_s=3, time_s=instant - 36))
    assert _response(dict(stages=[None] * 7 + ["Grr"], decisions=rows)) == ([9], 1, 1)


def test_already_green_is_zero_and_no_green_is_unserved():
    row = dict(action=0, executed=[[3, ["Grr"]]], duration_s=3, time_s=0)
    assert _response(dict(stages=["Grr"], decisions=[row])) == ([0], 0, 0)
    row["executed"] = [[3, ["yrr"]]]
    assert _response(dict(stages=["Grr"], decisions=[row])) == ([], 0, 1)
    row["executed"] = [[3, ["rrG"]]]
    with pytest.raises(ValueError, match="green"):
        _response(dict(stages=["Grr"], decisions=[row]))


def _trace(config, policy, seed, seconds):
    meta = dict(policy_seed=seed, profile="research", every_episodes=1,
                timing=dict(amber_s=3, all_red_s=3, minimum_green_s=6),
                config_sha256=sha256(json.dumps(config, sort_keys=True).encode()).hexdigest())
    writer = DatasetWriter(policy / "experience", meta)
    observation = [0, 1, 3, 0, 1, 0]
    rows = []
    for start in range(0, 18, seconds):
        if not start:
            parts = ([[3, ["rGr"]]] if seconds == 9 else []) + [[3, ["ryr"]], [3, ["rrr"]]]
            end = [0, 1, 6, 0, 7, 0]
        else:
            parts = [[seconds, ["rrG"]]]
            end = [0, 7, seconds, 0, 7, 0]
        rows.append(dict(time_s=start, duration_s=seconds, action=7 if not start else 1,
                         executed=parts, observation=observation, next_observation=end,
                         reward=0, terminated=start + seconds == 18, truncated=False,
                         measurements=dict(version=1, duration_seconds=seconds, queues=[0], queue_seconds=0)))
        observation = end
    writer.write_episode(f"ppo:{seed}:1", rows, seed=101)


def _metrics(loss, route):
    return dict(scheduled=3, inserted=2, arrived=1, mean_queue_vehicles=1,
                vehicle_time_loss_s=loss, routes_sha256=route * 64)


@pytest.fixture
def job(tmp_path):
    yaml = pytest.importorskip("yaml")
    row = dict(id="a" * 32, definitionId="b" * 64, total=2, attempts=["c" * 32, "d" * 32],
               attemptId="d" * 32, yamlDigests=[])
    for i, seconds in enumerate([9, 6], 1):
        root = tmp_path / f"variant-{i}"
        config = starter()["config"]
        config["environment"].update(duration_s=18, decision_s=seconds)
        config["training"].update(policy_seeds=[11, 12], episodes=1, traffic_seeds=[101],
                                  checkpoint_every_episodes=1)
        config = normalize(config)
        raw = yaml.safe_dump(config).encode()
        (tmp_path / f"variant-{i}.yaml").write_bytes(raw)
        row["yamlDigests"].append(sha256(raw).hexdigest())
        write_json(root / "job-receipt.json", dict(target="local", jobId=row["id"], variant=i,
                   attemptId=row["attempts"][i - 1], definitionId=row["definitionId"],
                   yamlSha256=row["yamlDigests"][-1]))
        write_json(root / "manifest.json", dict(config=config, schema_version=1, started_at_utc="example"))
        ck = "episode-000001-abcde"
        learners = config["training"]["policy_seeds"]
        checkpoints = {str(s): ck for s in learners}
        for seed in learners:
            policy = root / "policies" / str(seed)
            write_json(policy / "latest.json", dict(checkpoint=ck))
            episode = dict(episode=1, episode_decisions=18 // seconds, traffic_seed=101,
                           traffic_metrics=_metrics(999, "1"))
            write_json(policy / "checkpoints" / ck / "state.json",
                       dict(completed_episodes=1, episodes=[episode], decisions=18 // seconds))
            _trace(config, policy, seed, seconds)
        write_json(root / "checkpoint-validation.json", dict(phase="validation", checkpoints=checkpoints,
                   pairs=[dict(policy_seed=s, traffic_seed=23, completed_episodes=1, checkpoint=ck,
                               metrics=_metrics(2000, "2")) for s in learners]))
        pairs = []
        for draw in [24, 25]:
            refs = dict(fixed=_metrics(400, "3"), queue=_metrics(500, "3"))
            pairs.append(dict(traffic_seed=draw, baselines=refs,
                              policies={"11": _metrics(draw + i, "3"), "12": _metrics(draw - 3*i, "3")}))
        write_json(root / "evaluation.json", dict(schema_version=1, phase="evaluation",
                   checkpoints=checkpoints, pairs=pairs))
        write_json(root / "report.json", dict(schema_version=1, environment=config["environment"],
                   algorithm="ppo", policies=[dict(policy_seed=s, checkpoint=ck) for s in learners],
                   evaluation_traffic_seeds=[24, 25]))
        for name in ("report.html", "report.csv", "summary.md"):
            (root / name).write_text("fixture")
        record_report(root, [])
    return tmp_path, row


@pytest.mark.parametrize("metric,phase,expected,means,differences", [
    ("response", "training", 2, [9, 6], [-3, -3]),
    ("timeLoss", "evaluation", 4, [23.5, 22.5], [1, -3]),
])
def test_paired_measures_preserve_split_and_attempts(job, metric, phase, expected, means, differences):
    result = measure(*job, metric)
    assert result["phase"] == phase
    assert result["coverage"]["matched"] == result["coverage"]["expected"] == expected
    assert result["coverage"]["complete"]
    if metric == "response":
        for counts in result["coverage"]["variants"]:
            assert (counts["served"], counts["superseded"], counts["unserved"]) == (2, 0, 2)
    assert result["findings"]["means"] == means
    assert result["findings"]["differences"] == differences
    assert result["findings"]["meanDifference"] == means[1] - means[0]
    assert str(job[0]) not in json.dumps(result)
    for cite in result["citations"]:
        assert cite["attemptId"] == job[1]["attempts"][cite["variant"] - 1]
        file = job[0] / f"variant-{cite['variant']}" / cite["artifact"]
        assert sha256(file.read_bytes()).hexdigest() == cite["sha256"]


def test_single_variant_has_no_paired_effect(job):
    root, row = job
    row.update(total=1, yamlDigests=row["yamlDigests"][:1])
    summary = measure(root, row, "response")
    assert summary["coverage"]["complete"]
    assert summary["findings"]["means"] == [9]
    assert summary["findings"]["meanDifference"] is None
    assert not summary["findings"]["differences"]


def test_changed_reviewed_inputs_stop_measurement(job):
    (job[0] / "variant-2.yaml").write_text("changed")
    with pytest.raises(ValueError, match="configuration changed"):
        measure(*job, "response")


@pytest.mark.parametrize("damage", ["routes", "missing", "stale", "attempt", "unverified",
                                     "training", "absent_digest", "wrong_split"])
def test_insufficient_evidence_never_yields_paired_claim(job, damage):
    root = job[0] / "variant-2"
    metric = "timeLoss"
    if damage in ("routes", "stale", "absent_digest", "wrong_split"):
        file = root / "evaluation.json"
        data = read_json(file)
        if damage == "wrong_split":
            data["pairs"][0]["traffic_seed"] = 23
        elif damage in ("routes", "absent_digest"):
            for collection in ("policies", "baselines"):
                for entry in data["pairs"][0][collection].values():
                    if damage == "routes":
                        entry["routes_sha256"] = "6" * 64
                    else:
                        entry.pop("routes_sha256")
        else:
            data["checkpoints"]["11"] = "episode-000001-fe"
        write_json(file, data)
        record_report(root, [])
    elif damage == "missing":
        metric = "response"
        next((root / "policies" / "11" / "experience").glob("*.episode")).unlink()
    elif damage == "training":
        metric = "response"
        file = next((root / "policies" / "11" / "checkpoints").glob("*/state.json"))
        data = read_json(file)
        data["episodes"][0]["traffic_metrics"]["routes_sha256"] = "7" * 64
        write_json(file, data)
    elif damage == "attempt":
        file = root / "job-receipt.json"
        write_json(file, dict(read_json(file), attemptId="f" * 32))
    else:
        (root / "report.html").write_text("tampered")
    result = measure(*job, metric)
    assert result["coverage"]["matched"] < result["coverage"]["expected"]
    assert not result["coverage"]["complete"]
    assert result["findings"]["inconclusive"]
    assert result["findings"]["meanDifference"] is None
    assert not result["findings"]["means"]
