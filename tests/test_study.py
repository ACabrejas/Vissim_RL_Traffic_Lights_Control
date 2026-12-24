"""Exercise the public JSON and Python surface with no workers or provider processes."""
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

from junctionrl import cli, study
from junctionrl.gui import runner


@pytest.fixture(autouse=True)
def worker(monkeypatch):
    fake = Mock()
    monkeypatch.setattr(subprocess, "Popen", fake)
    return fake


@pytest.fixture
def draft(monkeypatch):
    pytest.importorskip("yaml")
    catalog = study.discover()
    for method in catalog["algorithms"].values():
        method["reasons"] = []
    monkeypatch.setattr(study, "discover", lambda: catalog)
    return deepcopy(catalog["exampleRequest"])


def command(capsys, *args, code=0):
    error = None
    try:
        cli.main(["study", *map(str, args)])
    except SystemExit as exc:
        error = exc.code
    value = json.loads(capsys.readouterr().out)
    assert (error or 0) == code, value
    assert value["schemaVersion"] == 1
    if code:
        assert value["error"]
    return value


def test_discovery_and_preview(capsys, tmp_path, monkeypatch, worker):
    pytest.importorskip("yaml")
    assert command(capsys, "discover") == study.discover()
    path = Path(__file__).parents[1] / "examples" / "study.json"
    args = ("preview", "--workspace", tmp_path, "--request")
    result = command(capsys, *args, path)
    assert result == study.preview(tmp_path, json.loads(path.read_text()))
    monkeypatch.setattr(sys, "stdin", StringIO(path.read_text()))
    assert command(capsys, *args, "-") == result
    monkeypatch.setattr(sys, "stdin", StringIO('{"configs": [], "configs": []}'))
    assert "Duplicate" in command(capsys, *args, "-", code=2)["error"]
    command(capsys, "run", "--workspace", tmp_path, "--request", path, code=2)
    assert not list(tmp_path.iterdir())
    worker.assert_not_called()


def test_six_variants_and_protected_design(tmp_path, draft, worker):
    template, = draft["configs"]
    draft["configs"] = []
    for demand in ("balanced", "arterial", "tidal"):
        for name in ("ppo", "dqn"):
            config = deepcopy(template)
            config["environment"]["demand"] = demand
            config["algorithm"].update(name=name, parameters={})
            config["training"]["policy_seeds"] = [11, 12, 13, 14, 15]
            draft["configs"].append(config)
    before = deepcopy(draft)
    plan = study.preview(tmp_path, draft)
    assert draft == before
    work = plan["workload"]
    assert (work["variants"], work["learners"], work["episodes"], work["seconds"]) == (6, 30, 180, 19440)
    assert work["rolloutEstimates"][0] == dict(variant=1, decisionsPerRollout=128,
                                               extraDecisionsPerLearner=56, extraEpisodesPerLearner=4)
    assert work["rolloutEstimates"][1]["extraDecisionsPerLearner"] == 0
    assert "algorithm.name" in plan["changes"][0]["fields"]
    assert not list(tmp_path.iterdir())
    result = study.run(tmp_path, draft, plan["studyId"])
    assert len(list((tmp_path / "jobs" / result["jobId"]).glob("*.yaml"))) == 6
    worker.assert_called_once()
    draft["configs"][-1]["evaluation"]["traffic_seeds"].reverse()
    with pytest.raises(ValueError, match="ordered"):
        study.preview(tmp_path, draft)
    before["configs"].append(template)
    with pytest.raises(ValueError, match="six"):
        study.preview(tmp_path, before)


@pytest.mark.parametrize("kind", ["corridor", "pedestrians"])
def test_netconvert_required_only_where_used(draft, tmp_path, worker, kind):
    study.discover()["targets"]["local"]["netconvertAvailable"] = False
    assert study.preview(tmp_path, draft)["locallyRunnable"]
    config = draft["configs"][0]
    if kind == "corridor":
        config["environment"] = dict(kind="corridor", scenario="pair", duration_s=108)
    else:
        config["environment"]["pedestrians"] = 50
    plan = study.preview(tmp_path, draft)
    assert not plan["locallyRunnable"]
    with pytest.raises(ValueError, match="netconvert"):
        study.run(tmp_path, draft, plan["studyId"])
    worker.assert_not_called()


def test_rejected_changes(tmp_path, draft, worker):
    config = draft["configs"][0]
    digest = study.preview(tmp_path, draft)["studyId"]
    for workspace, request in [(tmp_path / "elsewhere", draft), (tmp_path, dict(draft, question="changed")),
                               (tmp_path, dict(draft, metrics=["arrived"]))]:
        with pytest.raises(ValueError, match="Approval"):
            study.run(workspace, request, digest)
    config["environment"]["decision_s"] = 6
    with pytest.raises(ValueError, match="Approval"):
        study.run(tmp_path, draft, digest)
    with pytest.raises(ValueError, match="does not report"):
        study.preview(tmp_path, dict(draft, metrics=["unknown"]))
    config["training"]["recording"]["byte_limit"] = 60_000_000_000
    with pytest.raises(ValueError, match="100 GB"):
        study.preview(tmp_path, dict(draft, configs=[config, config]))
    config["validation"]["traffic_seeds"] = config["evaluation"]["traffic_seeds"]
    with pytest.raises(ValueError, match="disjoint"):
        study.preview(tmp_path, draft)
    worker.assert_not_called()


def test_study_argument_errors_are_json_and_never_launch(capsys, tmp_path, draft, worker):
    path = tmp_path / "draft.json"
    path.write_text(json.dumps(draft))
    identity = study.preview(tmp_path, draft)["studyId"]
    run = ("--workspace", tmp_path, "--request", path, "--approve", identity)
    for flag in ("--approve", "--request", "--workspace"):
        result = command(capsys, "run", flag, "STALE", *run, code=2)
        assert flag in result["error"] and "once" in result["error"]
    for flag in ("--job", "--attempt"):
        result = command(capsys, "cancel", "--workspace", tmp_path, "--job", "a", "--attempt", "b",
                         flag + "=c", code=2)
        assert "once" in result["error"]
    assert "--extra" in command(capsys, "discover", "--extra", code=2)["error"]
    command(capsys, "run", *run, "--extra", code=2)
    assert not (tmp_path / "jobs").exists()
    worker.assert_not_called()


def test_shared_python_lists_match_json_and_recover(capsys, tmp_path, draft, worker):
    widths = [32, 16]
    params = draft["configs"][0]["algorithm"]["parameters"]
    params["policy_kwargs"] = {"net_arch": {"pi": widths, "vf": widths}}
    path = tmp_path / "draft.json"
    path.write_text(json.dumps(draft))
    plan = study.preview(tmp_path, draft)
    assert command(capsys, "preview", "--workspace", tmp_path, "--request", path) == plan
    job = study.run(tmp_path, draft, plan["studyId"])
    folder = tmp_path / "jobs" / job["jobId"]
    assert "&id" not in (folder / "variant-1.yaml").read_text()
    runner._save(folder, runner._read(folder / "status.json"), state="failed")
    result = command(capsys, "recover", "--workspace", tmp_path, "--job", job["jobId"],
                     "--attempt", job["attemptId"], "--approve", plan["studyId"])
    assert result["previousAttemptId"] == job["attemptId"]
    assert worker.call_count == 2


@pytest.mark.parametrize("kind", ["corridor", "single_cross", "junction"])
def test_ppo_normalization_check_across_kinds(tmp_path, draft, kind):
    config = draft["configs"][0]
    scenario = study.discover()["kinds"][kind]["scenarios"][0]
    config["environment"] = dict(kind=kind, scenario=scenario, duration_s=108)
    config["algorithm"]["parameters"].update(n_steps=1, batch_size=1)
    with pytest.raises(ValueError, match="PPO advantage normalization"):
        study.preview(tmp_path, draft)


def test_cli_lifecycle(capsys, tmp_path, draft, worker):
    source = tmp_path / "request.json"
    source.write_text(json.dumps(draft))
    args = ("--workspace", tmp_path)
    preview = command(capsys, "preview", *args, "--request", source)
    approval = ("--approve", preview["studyId"])
    run = ("run", *args, "--request", source, *approval)
    job = command(capsys, *run)
    job_args = (*args, "--job", job["jobId"])
    attempt = (*job_args, "--attempt", job["attemptId"])
    assert command(capsys, *run)["attemptId"] == job["attemptId"]
    assert command(capsys, "plan", *job_args) == preview
    assert command(capsys, "status", *job_args)["attempts"] == [job["attemptId"]]
    folder = tmp_path / "jobs" / job["jobId"]
    (folder / "stdout.log").write_text("progress")
    assert command(capsys, "logs", *job_args)["stdout"] == "progress"
    results = command(capsys, "results", *job_args)
    assert not results["complete"] and not results["comparisons"] and results["variants"][0]["exclusion"]
    assert command(capsys, "cancel", *attempt)["state"] == "cancelling"
    row = runner._read(folder / "status.json")
    runner._save(folder, row, state="cancelled")
    command(capsys, "recover", *attempt, "--approve", "stale", code=2)
    source = folder / "variant-1.yaml"
    original = source.read_bytes()
    source.write_bytes(original + b"\n")
    assert "YAML" in command(capsys, "recover", *attempt, *approval, code=2)["error"]
    source.write_bytes(original)
    worker.assert_called_once()
    new = command(capsys, "recover", *attempt, *approval)
    assert new["attempts"] == [job["attemptId"], new["attemptId"]]
    assert command(capsys, "recover", *attempt, *approval)["attemptId"] == new["attemptId"]
    command(capsys, "cancel", *attempt, code=2)
    assert worker.call_count == 2
    stored = runner._read(folder / "study.json")
    stored["plan"]["metrics"] = ["arrived"]
    runner._write(folder / "study.json", stored)
    command(capsys, "plan", *job_args, code=2)


def test_cli_spending_requires_current_operator_review(tmp_path, draft, worker, capsys, monkeypatch):
    from junctionrl.deployment import budget, operator
    from test_deployment_operator import FakeCloud, TARGET

    fake = FakeCloud()
    monkeypatch.setattr(operator, "_gcloud", lambda: "gcloud")
    monkeypatch.setattr(subprocess, "run", fake)

    def batch(action, data, code=0):
        monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(data)))
        return command(capsys, "batch", action, "--workspace", tmp_path, "--request", "-", code=code)

    def configure(enabled):
        saved = budget.configure(tmp_path, enabled=enabled, limit="2", currency="EUR")
        assert batch("budget", {}) == dict(saved, schemaVersion=1)

    assert batch("budget", {})["enabled"] is False
    batch("budget", {"enabled": True}, code=2)
    plan = study.preview(tmp_path, draft)
    first = batch("prepare", dict(definition=plan["definition"], variant=1, target=TARGET))
    job = dict(jobId=first["review"]["job_id"])
    ids = dict(job, attemptId=first["review"]["attempt"])
    budget.quote(tmp_path, review_sha256=first["review_sha256"], currency="EUR", amount="2",
                 assumptions="Synthetic gross cost fully covered by credits")
    configure(False)
    batch("submit", dict(ids, live=True, approved_sha256=first["review_sha256"]), code=2)
    configure(True)
    old = dict(ids, live=True, approved_sha256=batch("current", job)["budget"]["approval"])
    configure(False)
    batch("submit", old, code=2)
    configure(True)
    batch("submit", old, code=2)
    assert not fake.calls
    fresh = dict(old, approved_sha256=batch("current", job)["budget"]["approval"])
    batch("submit", dict(fresh, live=False), code=2)
    assert batch("submit", fresh)["state"] == "RUNNING"
    assert study.batch(tmp_path, "submit", fresh)["state"] == "RUNNING"
    configure(False)
    batch("cancel", dict(ids, live=True))
    fake.state = "CANCELLED"
    assert batch("refresh", dict(ids, live=True))["state"] == "CANCELLED"
    assert "off" in batch("retry", ids, code=2)["error"]
    assert fake.calls.count("submit") == fake.calls.count("stage") == 1
    worker.assert_not_called()
