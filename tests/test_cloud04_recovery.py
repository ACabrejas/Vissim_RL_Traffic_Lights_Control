"""Exercise operator recovery without contacting a provider."""
from io import BytesIO
import json
import shutil
import subprocess
import tarfile

import pytest

from junctionrl.deployment import budget, study
from junctionrl.deployment.operator import BatchOperator
from junctionrl.gui import evidence
from test_deployment_operator import FakeCloud, SWEEP, TARGET, approval
from test_gui_batch import preview


@pytest.fixture
def prepared(tmp_path):
    cloud = FakeCloud()
    job = BatchOperator(tmp_path / "job.sqlite", run=cloud)
    receipt = job.prepare(SWEEP, **TARGET)
    return job, cloud, receipt, approval(job, receipt)


def test_reconcile_interrupted_reservation_and_reapprove(prepared, monkeypatch):
    job, cloud, receipt, approved = prepared
    attempt = receipt["review"]["attempt"]

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(job, "_update", interrupted)
        with pytest.raises(KeyboardInterrupt):
            job.submit(approved)
    reopened = BatchOperator(job.journal, run=cloud)
    assert budget.reserved(job.workspace, receipt["review_sha256"])
    assert reopened.budget()["committed"] == "1.25"
    assert reopened.budget()["can_reconcile_locally"]
    assert reopened.current()["state"] == "PREPARED"
    with pytest.raises(ValueError, match="unstaged"):
        reopened.reconcile("other")
    reopened.reconcile(attempt)
    reopened.reconcile(attempt)
    assert reopened.budget()["committed"] == "0"
    assert "can_reconcile_locally" not in reopened.budget()
    with pytest.raises(ValueError, match="Approval"):
        reopened.submit(approved)
    assert not cloud.calls
    assert reopened.submit(reopened.budget()["approval"])["state"] == "RUNNING"
    assert reopened.budget()["committed"] == "1.25"
    assert cloud.calls == ["stage", "submit", "describe"]


def test_stale_quote_and_operator_toggle_cannot_stage(prepared):
    job, cloud, receipt, approved = prepared
    budget.quote(job.workspace, review_sha256=receipt["review_sha256"],
                 currency="EUR", amount="1.25", assumptions="Reissued estimate")
    current = job.budget()["approval"]
    assert current and current != approved
    with pytest.raises(ValueError, match="Approval"):
        job.submit(approved)
    for enabled in (False, True):
        budget.configure(job.workspace, enabled=enabled, currency="EUR", limit="100")
    with pytest.raises(ValueError, match="Approval"):
        job.submit(current)
    assert not cloud.calls


def test_reconcile_preserves_legacy_reservation(prepared):
    job, cloud, receipt, approved = prepared
    budget.reserve(job.workspace, receipt["review"], receipt["review_sha256"], approved)
    with pytest.raises(ValueError, match="cannot be ruled out"):
        job.reconcile(receipt["review"]["attempt"])
    assert job.budget()["committed"] == "1.25"
    assert not cloud.calls


@pytest.mark.parametrize("error,state", [(KeyboardInterrupt, "STAGING"), (ValueError, "FAILED")])
def test_reconcile_preserves_reservation_after_staging_intent(prepared, monkeypatch, error, state):
    job, cloud, receipt, approved = prepared
    attempt = receipt["review"]["attempt"]

    def interrupted(*args, **kwargs):
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(budget, "recheck", interrupted)
        with pytest.raises(error):
            job.submit(approved)
    assert job.current()["state"] == state
    with pytest.raises(ValueError, match="unstaged"):
        job.reconcile(attempt)
    assert not cloud.calls
    assert job.budget()["committed"] == "1.25"


def test_resource_estimate_is_pinned_in_batch_review(tmp_path):
    cloud = FakeCloud()
    job = BatchOperator(tmp_path / "job.sqlite", run=cloud)
    receipt = job.prepare(SWEEP, **TARGET, resources={
        "estimated_wall_seconds": 1800,
        "estimated_output_bytes": 10_000_000,
        "minimum_free_bytes": 128 * 1024**2,
    })
    review = json.loads(receipt["review"]["files"]["plan.json"])["resources"]
    assert review["wall_time_limit_seconds"] == 900
    assert review["minimum_free_bytes"] == 128 * 1024**2
    assert any("scheduler limit" in warning for warning in review["warnings"])
    assert not job.budget()["enabled"]
    assert not cloud.calls


def test_study_reconcile_works_in_preview_only_workspace(tmp_path, preview):
    receipt = study.dispatch(tmp_path, "prepare", preview)
    review = receipt["review"]
    digest = receipt["review_sha256"]
    budget.configure(tmp_path, enabled=True, currency="EUR", limit="2")
    budget.quote(tmp_path, review_sha256=digest, currency="EUR", amount="1",
                 assumptions="Injected gross estimate")
    approved = budget.view(tmp_path, review, digest)["approval"]
    budget.reserve(tmp_path, review, digest, approved, unstaged=True)
    budget.configure(tmp_path, enabled=False, currency="EUR", limit="2")
    result = study.dispatch(tmp_path, "reconcile", {
        "jobId": review["job_id"], "attemptId": review["attempt"],
    })
    assert result["state"] == "PREPARED"
    assert result["budget"]["committed"] == "0"
    assert result["budget"]["approval"] is None


@pytest.mark.parametrize("fault", ["stage", "submit"])
def test_timeout_preserves_potential_exposure(prepared, fault):
    job, cloud, receipt, approved = prepared
    cloud.fault = fault
    with pytest.raises(subprocess.TimeoutExpired):
        job.submit(approved)
    with pytest.raises(ValueError, match="unstaged"):
        job.reconcile(receipt["review"]["attempt"])
    assert job.budget()["committed"] == "1.25"
    if fault == "submit":
        cloud.fault = None
        assert job.current()["state"] == "SUBMISSION_UNKNOWN"
        assert job.refresh()["state"] == "RUNNING"
    else:
        assert job.current()["state"] == "FAILED"
    assert cloud.calls.count("submit") == (fault == "submit")


def test_low_destination_space_prevents_evidence_file(tmp_path, monkeypatch):
    archive = BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        member = tarfile.TarInfo("results/report.json")
        member.size = 2
        tar.addfile(member, BytesIO(b"{}"))
    archive.seek(0)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: shutil._ntuple_diskusage(10, 9, 1))
    with pytest.raises(ValueError, match="destination volume"):
        evidence._unpack(archive, tmp_path, "attempt")
    assert not list(tmp_path.iterdir())
