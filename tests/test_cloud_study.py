"""Study client and Workbench share a ledger and journals. No cloud SDK calls."""
import subprocess
from types import SimpleNamespace

import pytest

from junctionrl.deployment import budget, operator, study
from junctionrl.deployment.operator import BatchOperator
from junctionrl.gui import batch
from test_deployment_operator import ARCHIVE, FakeCloud
from test_gui_batch import ids, preview


@pytest.fixture
def cloud(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected provider call")

    fake = FakeCloud()
    original = operator.BatchOperator
    monkeypatch.setattr(operator, "_gcloud", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(operator, "BatchOperator",
                        lambda journal, **kwargs: original(journal, **dict(kwargs, run=fake)))
    return fake


def quote(workspace, receipt, amount="1"):
    budget.quote(workspace, review_sha256=receipt["review_sha256"], amount=amount,
                 currency="EUR", assumptions="Synthetic gross cost before credits")
    return study.dispatch(workspace, "current", {"jobId": ids(receipt)["jobId"]})


def approval(receipt):
    return dict(ids(receipt), approved_sha256=receipt["budget"]["approval"], live=True)


def test_client_cannot_enable_or_price(tmp_path, preview, cloud):
    for action, data in [("budget", {"enabled": True}), ("configure", {}), ("quote", {}),
                         ("prepare", dict(preview, limit="100")), ("list", {"live": True})]:
        with pytest.raises(ValueError):
            study.dispatch(tmp_path, action, data)
    assert study.dispatch(tmp_path, "budget", {}) == budget.read(tmp_path)
    assert not budget.read(tmp_path)["enabled"]
    receipt = study.dispatch(tmp_path, "prepare", preview)
    assert receipt["budget"]["estimated"] is None
    with pytest.raises(ValueError):
        study.dispatch(tmp_path, "submit", dict(approval(receipt), approved_sha256=receipt["review_sha256"]))
    assert not cloud.calls


def test_cross_interface_reconnect_and_cumulative_cost(tmp_path, preview, cloud):
    server = SimpleNamespace(batch_root=tmp_path / "batch")
    settings = budget.configure(tmp_path, enabled=True, currency="EUR", limit="1.5")
    assert study.dispatch(tmp_path, "budget", {}) == settings
    receipt = quote(tmp_path, batch.dispatch(server, "prepare", preview))
    assert receipt["budget"]["remaining"] == "1.5"
    for live in (False, 1, "true", None):
        with pytest.raises(ValueError, match="live"):
            study.dispatch(tmp_path, "submit", dict(approval(receipt), live=live))
    with pytest.raises(ValueError, match="disabled"):
        batch.dispatch(server, "submit", dict(ids(receipt), approved_sha256=receipt["budget"]["approval"]))
    assert not cloud.calls
    cloud.state = "SUCCEEDED"
    accepted = study.dispatch(tmp_path, "submit", approval(receipt))
    assert accepted["budget"]["remaining"] == "0.5"
    assert batch.dispatch(server, "list", {}) == {"jobs": [accepted]}
    assert study.dispatch(tmp_path, "submit", approval(receipt)) == accepted
    second = quote(tmp_path, study.dispatch(tmp_path, "prepare", dict(preview, variant=1)))
    assert not second["budget"]["allowed"]
    with pytest.raises(ValueError):
        study.dispatch(tmp_path, "submit", approval(second))
    retrieved = study.dispatch(tmp_path, "retrieve", dict(ids(receipt), archive=ARCHIVE, live=True))
    assert retrieved["local_verified"]
    assert batch.verified_archive(server, *ids(receipt).values())[0].is_file()
    assert cloud.calls == ["stage", "submit", "describe", "download"]


def test_disconnect_and_disabled_cancellation(tmp_path, preview, cloud):
    budget.configure(tmp_path, enabled=True, currency="EUR", limit="2")
    receipt = quote(tmp_path, study.dispatch(tmp_path, "prepare", preview))
    cloud.fault = "submit"
    with pytest.raises(ValueError, match="timed out"):
        study.dispatch(tmp_path, "submit", approval(receipt))
    cloud.fault = None
    assert study.dispatch(tmp_path, "submit", approval(receipt))["state"] == "SUBMISSION_UNKNOWN"
    live = dict(ids(receipt), live=True)
    assert study.dispatch(tmp_path, "refresh", live)["state"] == "RUNNING"
    budget.configure(tmp_path, enabled=False, currency="EUR", limit="2")
    study.dispatch(tmp_path, "cancel", live)
    cloud.state = "CANCELLED"
    assert study.dispatch(tmp_path, "refresh", live)["state"] == "CANCELLED"
    with pytest.raises(ValueError, match="off"):
        study.dispatch(tmp_path, "retry", ids(receipt))
    budget.configure(tmp_path, enabled=True, currency="EUR", limit="2")
    retry = study.dispatch(tmp_path, "retry", ids(receipt))
    assert not retry["budget"]["allowed"]
    assert quote(tmp_path, retry)["budget"]["allowed"]
    assert cloud.calls.count("submit") == 1


def test_workbench_journal_and_public_python_share_switch(tmp_path, preview, cloud):
    from junctionrl import study as client

    budget.configure(tmp_path, enabled=True, currency="GBP", limit="2")
    result = client.batch(tmp_path, "prepare", preview)
    journal, = (tmp_path / "batch").glob("*/job.sqlite")
    direct = operator.BatchOperator(journal)
    budget.quote(tmp_path, review_sha256=result["review_sha256"], currency="GBP",
                 amount="2", assumptions="Full gross cost including storage")
    approved = direct.budget()["approval"]
    assert approved
    settings = budget.configure(tmp_path, enabled=False, currency="GBP", limit="2")
    assert client.batch(tmp_path, "budget") == dict(settings, schemaVersion=1)
    with pytest.raises(ValueError):
        direct.submit(approved)
    with pytest.raises(ValueError):
        client.batch(tmp_path, "submit", dict(ids(result), live=True, approved_sha256=approved))
    assert not cloud.calls


def test_unknown_legacy_exposure_blocks_new_variant(tmp_path, preview, cloud):
    budget.configure(tmp_path, enabled=True, currency="EUR", limit="1")
    first = quote(tmp_path, study.dispatch(tmp_path, "prepare", preview))
    study.dispatch(tmp_path, "submit", approval(first))
    # Reproduce a restored pre-ledger workspace with an existing remote job.
    (tmp_path / "cloud-budget.sqlite").rename(tmp_path / "old.sqlite")
    budget.configure(tmp_path, enabled=True, currency="EUR", limit="1")
    other = quote(tmp_path, study.dispatch(tmp_path, "prepare", dict(preview, variant=1)))
    assert other["budget"]["remaining"] is None
    assert not other["budget"]["allowed"]
    marker, = (tmp_path / "batch").glob("*/" + ids(other)["jobId"] + ".sha256")
    fake = FakeCloud()
    direct = BatchOperator(marker.parent / "job.sqlite", run=fake)
    # Even a valid digest calculated against just the restored ledger must fail.
    raw = budget.view(tmp_path, other["review"], other["review_sha256"])
    assert raw["approval"]
    with pytest.raises(ValueError):
        direct.submit(raw["approval"])
    assert direct.budget() == other["budget"]
    assert not fake.calls and direct.current()["state"] == "PREPARED"
    assert not budget.reserved(tmp_path, other["review_sha256"])
    with pytest.raises(ValueError):
        study.dispatch(tmp_path, "submit", dict(approval(other), approved_sha256="x"))
    study.dispatch(tmp_path, "cancel", dict(ids(first), live=True))
    assert cloud.calls.count("submit") == 1


def test_workbench_journal_alias_cannot_borrow_enabled_workspace(tmp_path, preview, cloud):
    disabled, enabled = tmp_path / "A", tmp_path / "B"
    receipt = study.dispatch(disabled, "prepare", preview)
    budget.configure(enabled, enabled=True, currency="EUR", limit="1")
    budget.quote(enabled, review_sha256=receipt["review_sha256"], currency="EUR",
                 amount="1", assumptions="Synthetic estimate in a different workspace")
    journal, = (disabled / "batch").glob("*/job.sqlite")
    alias = disabled / "BATCH" / journal.parent.name.upper() / "JOB.SQLITE"
    if not alias.is_file():
        # On case-sensitive filesystems exercise a filesystem alias instead.
        alias = tmp_path / "alias.sqlite"
        alias.symlink_to(journal)
    assert alias.samefile(journal)
    with pytest.raises(ValueError, match="different workspace"):
        BatchOperator(alias, run=cloud, workspace=enabled)
    reopened = BatchOperator(alias, run=cloud)
    assert reopened.workspace.samefile(disabled)
    assert not reopened.budget()["enabled"]
    assert not cloud.calls


def test_manual_review_uses_six_variant_public_definition(tmp_path, preview, cloud):
    from copy import deepcopy
    from junctionrl import study as client

    configs = []
    for offset in range(6):
        config = deepcopy(preview["definition"]["variants"][0]["config"])
        config["environment"]["duration_s"] += 9 * offset
        configs.append(config)
    request = dict(schemaVersion=1, target="local", configs=configs, metrics=["mean_queue_vehicles"])
    plan = client.preview(tmp_path, request)
    prepared = client.batch(tmp_path, "prepare", dict(
        definition=plan["definition"], variant=6, target=preview["target"]))
    assert prepared["review"]["definition_id"] == plan["definition"]["definitionId"]
    assert prepared["review"]["variant"] == 6
    assert not prepared["budget"]["enabled"]
    assert not cloud.calls
