"""Bounded Batch archive fixtures with no simulator or cloud transport."""

from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import tarfile

import pytest

from junctionrl.deployment import build_plan
from junctionrl.deployment.operator import verify_archive
from junctionrl.experiments.receipts import _REQUIRED
from junctionrl.experiments.reporting import _differences, service_by_draw


RUN = "results/task-train/run/"
ATTEMPT = "jr-" + "1" * 32


@pytest.fixture
def sweep():
    files = build_plan({
        "root": "local", "seed": 9, "tasks": [
            {"id": "train", "kind": "train", "config": {
                "environment": {"kind": "junction", "scenario": "protected_cross", "duration_s": 12},
                "algorithm": {"name": "ppo", "device": "cpu"},
                "training": {"episodes": 2, "checkpoint_every_episodes": 1},
            }, "seed_counts": {"policies": 2, "training": 2, "validation": 2, "evaluation": 2}},
            {"id": "evaluate", "kind": "evaluate", "train_task": "train"},
        ],
    }, target="batch")
    files.pop("job.json")
    plan = json.loads(files["plan.json"])["resolved"]
    config = next(task["config"] for task in plan["tasks"] if task["kind"] == "train")
    seeds = config["training"]["policy_seeds"]
    metrics = {"scheduled": 10, "inserted": 8, "arrived": 6, "routes_sha256": "a" * 64}
    scores = []
    checkpoints = {}
    documents = {RUN + "manifest.json": {"config": config}}
    for index, seed in enumerate(seeds):
        history = [f"episode-{number:06d}-abcd" for number in range(index + 1, 3)]
        checkpoints[str(seed)] = history[-1]
        policy = RUN + f"policies/{seed}/"
        documents[policy + "latest.json"] = {"checkpoint": history[-1], "history": history}
        for checkpoint in history:
            completed = int(checkpoint.split("-")[1])
            state = dict(completed_episodes=completed, decisions=completed * 4)
            documents[policy + f"checkpoints/{checkpoint}/state.json"] = state
            documents[policy + f"checkpoints/{checkpoint}/model.zip"] = b"opaque"
            for traffic_seed in config["validation"]["traffic_seeds"]:
                scores.append(dict(policy_seed=seed, checkpoint=checkpoint, traffic_seed=traffic_seed,
                                   metrics=metrics.copy(), **state))
    documents[RUN + "checkpoint-validation.json"] = dict(phase="validation", checkpoints=checkpoints, pairs=scores)
    for phase in ("validation", "evaluation"):
        documents[RUN + f"{phase}.json"] = dict(phase=phase, checkpoints=checkpoints, pairs=[
            dict(traffic_seed=seed, policies={str(learner): metrics.copy() for learner in seeds},
                 baselines={key: metrics.copy() for key in ("fixed", "queue")} if phase == "evaluation" else {})
            for seed in config[phase]["traffic_seeds"]
        ])
    evaluation = documents[RUN + "evaluation.json"]
    report = dict(
        environment=config["environment"], algorithm=config["algorithm"]["name"], requested_episodes=2,
        routes_verified=True, figures=["plots.svg"], evaluation_traffic_seeds=config["evaluation"]["traffic_seeds"], policies=[
            dict(policy_seed=seed, checkpoint=checkpoints[str(seed)], completed_episodes=2, decisions=8,
                 paired_differences={name: _differences(evaluation["pairs"], str(seed), name)
                                     for name in ("fixed", "queue")})
            for seed in seeds
        ],
    )
    documents.update({RUN + name: b"report text" for name in ("report.html", "report.csv", "summary.md", "plots.svg")})
    documents[RUN + "report.json"] = report
    rows = [dict(id=task["id"], kind=task["kind"], status="complete", result={"run": "archive"})
            for task in plan["tasks"]]
    documents.update({f"results/task-{row['id']}/result.json": row for row in rows})
    documents["results/summary.json"] = dict(tasks=rows, counts=dict(complete=2, failed=0, blocked=0))
    documents["results/sweep.json"] = plan
    return files, documents


def _archive(files, documents, *, tamper=None, omit_checksum=None, omit_payload=None):
    members = {name: value.encode() for name, value in files.items()}
    members.update({name: value if isinstance(value, bytes) else json.dumps(value).encode()
                    for name, value in documents.items()})
    names = _REQUIRED | {name for name in ("validation.json", "checkpoint-validation.json",
                                         "comparison.csv", "plots.svg")
                         if RUN + name in members}
    names.discard(omit_checksum)
    members[RUN + "report-checksums.json"] = json.dumps({
        "schema_version": 1, "sha256": {name: sha256(members[RUN + name]).hexdigest() for name in names}
    }).encode()
    if tamper:
        members[RUN + tamper] = b"corrupted"
    if omit_payload:
        del members[RUN + omit_payload]
    members.update({"exit-code.txt": b"0\n", "attempt-id.txt": (ATTEMPT + "\n").encode()})
    source = BytesIO()
    with tarfile.open(fileobj=source, mode="w:gz") as tar:
        for name, data in members.items():
            entry = tarfile.TarInfo("./" + name)
            entry.size = len(data)
            tar.addfile(entry, BytesIO(data))
    source.seek(0)
    return source


@pytest.mark.parametrize("historical", [False, True])
def test_nested_batch_report(sweep, historical):
    files, documents = sweep
    if historical:
        del documents[RUN + "checkpoint-validation.json"]
    source = _archive(files, documents)
    assert verify_archive(source, files, ATTEMPT) == sha256(source.getvalue()).hexdigest()


def test_batch_report_verifies_paired_comparison_csv(sweep):
    files, documents = sweep
    documents[RUN + "comparison.csv"] = b"traffic_seed,controller\n41,Fixed\n"
    report = documents[RUN + "report.json"]
    report["figures"].append("comparison.csv")
    source = _archive(files, documents)
    assert verify_archive(source, files, ATTEMPT) == sha256(source.getvalue()).hexdigest()

    for fault in ("tamper", "omit_checksum", "omit_payload"):
        with pytest.raises(ValueError, match="report (file|checksums)"):
            verify_archive(_archive(files, documents, **{fault: "comparison.csv"}), files, ATTEMPT)

    for name in ("other.csv", "../comparison.csv", "../plots.svg"):
        report["figures"][-1] = name
        with pytest.raises(ValueError, match="Invalid report figure names"):
            verify_archive(_archive(files, documents), files, ATTEMPT)


def test_versioned_batch_report_rejects_contradictory_service_evidence(sweep):
    files, documents = sweep
    report = documents[RUN + "report.json"]
    # Check legacy and versioned verification through the same archive boundary.
    for versioned in (False, True):
        if versioned:
            report.update(evidence_version=1, independent_learner_seeds=len(report["policies"]),
                          service_by_draw=service_by_draw(documents[RUN + "evaluation.json"]["pairs"]))
        source = _archive(files, documents)
        assert verify_archive(source, files, ATTEMPT) == sha256(source.getvalue()).hexdigest()
    for field in ("service_by_draw", "independent_learner_seeds"):
        original = report[field]
        if field == "service_by_draw":
            report[field] = deepcopy(original)
            report[field][0]["baselines"]["fixed"]["inserted"] -= 1
        else:
            report[field] += 1
        # Rebuild the bundle and its checksums around the contradictory report.
        with pytest.raises(ValueError, match="traffic service or learner count"):
            verify_archive(_archive(files, documents), files, ATTEMPT)
        report[field] = original


@pytest.mark.parametrize("tamper, omitted", [
    ("report.html", None), ("plots.svg", None), (None, "validation.json"), (None, "plots.svg"),
])
def test_nested_report_checksums_reject_incomplete_or_changed_payload(sweep, tamper, omitted):
    files, documents = sweep
    with pytest.raises(ValueError, match="report (file|checksums)"):
        verify_archive(_archive(files, documents, tamper=tamper, omit_checksum=omitted), files, ATTEMPT)


@pytest.mark.parametrize("case, message", [
    ("missing", "row coverage"), ("duplicate", "Duplicate or foreign"), ("foreign", "Duplicate or foreign"),
    ("phase", "validation phase"), ("decisions", "validation decisions"), ("route", "Unmatched"),
    ("traffic", "traffic counts"), ("final", "validation rows disagree"), ("summary", "raw evaluation rows"),
])
def test_batch_rejects_contradictory_evidence_with_valid_checksums(sweep, case, message):
    files, documents = sweep
    scores = documents[RUN + "checkpoint-validation.json"]
    rows = scores["pairs"]
    if case == "missing":
        rows.pop()
    elif case == "duplicate":
        rows[-1] = deepcopy(rows[0])
    elif case == "foreign":
        rows[-1]["traffic_seed"] = -1
    elif case == "phase":
        scores["phase"] = "evaluation"
    elif case == "decisions":
        rows[-1]["decisions"] += 1
    elif case == "route":
        rows[0]["metrics"]["routes_sha256"] = "b" * 64
    elif case == "traffic":
        rows[0]["metrics"]["arrived"] = 9
    elif case == "final":
        rows[-1]["metrics"]["arrived"] = 7
    else:
        documents[RUN + "report.json"]["policies"][0]["paired_differences"]["fixed"]["arrived"]["mean_delta"] = 7
    with pytest.raises(ValueError, match=message):
        verify_archive(_archive(files, documents), files, ATTEMPT)
