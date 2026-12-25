"""Exercise guarded Batch review migration using historical local receipts."""

import json

import pytest

from junctionrl.deployment import budget, journals, operator
from junctionrl.gui.batch import dispatch
from test_gui_batch import ids, preview, server


@pytest.fixture
def legacy_job(server, monkeypatch):
    def create(data):
        variant = data["variant"]
        definition = data["definition"]
        target = data["target"]
        definition_id = definition["definitionId"]
        folder = server.batch_root / journals.digest([definition_id, variant, target, 1])
        folder.mkdir(parents=True)
        job = operator.BatchOperator(folder / "job.sqlite", run=server.batch_run)
        build_plan = operator.build_plan

        def legacy_plan(*args, **kwargs):
            files = build_plan(*args, **kwargs)
            plan = json.loads(files["plan.json"])
            del plan["resources"]
            files["plan.json"] = json.dumps(plan)
            return files

        config = definition["variants"][variant - 1]["config"]
        with monkeypatch.context() as patch:
            patch.setattr(operator, "build_plan", legacy_plan)
            receipt = job.prepare(config, **target, workers=1,
                                  definition_id=definition_id, variant=variant)
        review = receipt["review"]
        (folder / f"{review['job_id']}.sha256").write_text(
            journals.binding_digest(folder.name, review), encoding="ascii",
        )
        return job, receipt

    return create


def _quote(workspace, receipt, amount):
    budget.quote(workspace, review_sha256=receipt["review_sha256"], currency="EUR",
                 amount=amount, assumptions="Offline upgrade estimate")
    return budget.view(workspace, receipt["review"], receipt["review_sha256"])["approval"]


def _record_running(job, receipt):
    digest = receipt["review_sha256"]
    approved = _quote(job.workspace, receipt, "1.25")
    budget.reserve(job.workspace, receipt["review"], digest, approved)
    review = receipt["review"]
    job.run.job = review["job"]
    job.run.prefix = f"gs://{review['bucket']}/runs/{review['attempt']}/"
    return job._update(receipt, state="RUNNING", approved_sha256=approved,
                       provider_state="RUNNING")


def test_legacy_review_cannot_be_submitted_directly(server, preview, legacy_job):
    job, historical = legacy_job(preview)
    budget.configure(job.workspace, enabled=True, currency="EUR", limit="5")
    approval = _quote(job.workspace, historical, "1.25")
    assert approval

    reopened = operator.BatchOperator(job.journal, run=server.batch_run)
    with pytest.raises(ValueError, match=r"(?i)prepare"):
        reopened.submit(approval)

    assert reopened.history() == [historical]
    assert not budget.reserved(job.workspace, historical["review_sha256"])
    current = dispatch(server, "current", {"jobId": ids(historical)["jobId"]})
    assert current["budget"]["approval"] is None
    assert not current["budget"]["allowed"]
    assert not server.batch_run.calls


def test_legacy_running_job_remains_cancellable_but_cannot_retry(server, preview, legacy_job):
    job, historical = legacy_job(preview)
    budget.configure(job.workspace, enabled=True, currency="EUR", limit="5")
    running = _record_running(job, historical)
    key = ids(running)
    history = dispatch(server, "history", {"jobId": key["jobId"]})
    assert [entry["state"] for entry in history["attempts"]] == ["RUNNING"]
    assert dispatch(server, "prepare", preview) == history["attempts"][0]
    assert not server.batch_run.calls

    assert dispatch(server, "cancel", key)["state"] == "CANCELLATION_IN_PROGRESS"
    server.batch_run.state = "CANCELLED"
    assert dispatch(server, "refresh", key)["state"] == "CANCELLED"
    reopened = operator.BatchOperator(job.journal, run=server.batch_run)
    with pytest.raises(ValueError, match=r"(?i)prepare"):
        reopened.retry(key["attemptId"])

    cancelled, = reopened.history()
    assert cancelled["state"] == "CANCELLED"
    assert cancelled["review_sha256"] == historical["review_sha256"]
    assert reopened.budget()["committed"] == "1.25"
    updated = dispatch(server, "prepare", preview)
    assert ids(updated)["jobId"] != key["jobId"]
    assert updated["budget"]["committed"] == "1.25"
    assert server.batch_run.calls == ["cancel", "describe", "describe"]


def test_workbench_prepares_one_guarded_review_and_counts_legacy_variants(
    server, preview, legacy_job,
):
    job, historical = legacy_job(preview)
    other_job, other_variant = legacy_job(dict(preview, variant=1))
    budget.configure(job.workspace, enabled=True, currency="EUR", limit="5")
    _record_running(other_job, other_variant)

    updated = dispatch(server, "prepare", preview)
    assert dispatch(server, "prepare", preview) == updated
    review = updated["review"]
    assert ids(updated)["jobId"] != ids(historical)["jobId"]
    assert updated["review_sha256"] != historical["review_sha256"]
    assert review["definition_id"] == historical["review"]["definition_id"]
    assert review["variant"] == historical["review"]["variant"]
    assert json.loads(review["files"]["plan.json"])["resources"]["minimum_free_bytes"] > 0
    assert job.current() == historical
    listed = dispatch(server, "list", {})
    assert set(listed) == {"jobs"}
    assert {ids(entry)["jobId"] for entry in listed["jobs"]} == {
        ids(historical)["jobId"], ids(other_variant)["jobId"], ids(updated)["jobId"],
    }
    folders = list(journals.folders(server.batch_root))
    assert len(folders) == 3
    assert any(folder != job.journal.parent and (folder / f"{review['job_id']}.sha256").is_file()
               for folder in folders)

    assert _quote(job.workspace, updated, "3.50")
    allowance = dispatch(server, "current", {"jobId": ids(updated)["jobId"]})["budget"]
    assert allowance["committed"] == "1.25"
    assert allowance["remaining"] == "3.75"
    assert allowance["allowed"] and allowance["approval"]
    assert not server.batch_run.calls
