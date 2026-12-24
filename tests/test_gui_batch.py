"""Workbench Batch adapter integration using only the injected CLI simulator."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from junctionrl.deployment import budget
from junctionrl.experiments.config import normalize
from junctionrl.gui.batch import dispatch, verified_archive
from junctionrl.gui.execution import canonical, capabilities, starter
from test_deployment_operator import ARCHIVE, TARGET, FakeCloud


@pytest.fixture
def server(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected CLI fallback")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr("junctionrl.deployment.operator._gcloud", forbidden)
    return SimpleNamespace(batch_root=tmp_path / "batch", batch_run=FakeCloud())


@pytest.fixture
def preview():
    pytest.importorskip("yaml")
    configs = [normalize(starter()["config"]) for _ in range(2)]
    configs[1]["environment"]["decision_s"] = 6
    content = dict(format="junctionrl.workbench.definition", version=1,
                   packageVersion=capabilities()["version"], configs=configs)
    digest = sha256(canonical(content).encode()).hexdigest()
    definition = dict(content, definitionId=digest, seedMode="explicit", execution="planning-only",
                      variants=[dict(config=c) for c in configs])
    del definition["configs"]
    return dict(definition=definition, variant=2, target=TARGET.copy())


def ids(receipt):
    return dict(jobId=receipt["review"]["job_id"], attemptId=receipt["review"]["attempt"])


def quoted(server, receipt):
    workspace = server.batch_root.parent
    if not budget.read(workspace)["enabled"]:
        budget.configure(workspace, enabled=True, currency="EUR", limit="100")
    budget.quote(workspace, review_sha256=receipt["review_sha256"], currency="EUR",
                 amount="1.25", assumptions="Simulated gross cost for this attempt.")
    return dispatch(server, "current", {"jobId": ids(receipt)["jobId"]})


def submit(server, receipt):
    return dispatch(server, "submit", dict(ids(receipt), approved_sha256=receipt["budget"]["approval"]))


def test_concurrent_prepare_reopens_one_review(server, preview):
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(lambda _: dispatch(server, "prepare", preview), range(2))
    assert first == second
    review = first["review"]
    plan = json.loads(review["files"]["plan.json"])
    assert plan["resolved"] == preview["definition"]["variants"][1]["config"]
    assert plan["workers"] == 1 and review["variant"] == 2
    assert review["definition_id"] == preview["definition"]["definitionId"]
    assert not first["local_verified"]
    reopened = SimpleNamespace(batch_root=server.batch_root, batch_run=None)
    assert dispatch(reopened, "list", {}) == {"jobs": [first]}
    assert dispatch(reopened, "prepare", dict(preview, target=dict(reversed(TARGET.items())))) == first
    third = dispatch(server, "prepare", dict(preview, variant=1))
    fourth = dispatch(server, "prepare", dict(preview, target=dict(TARGET, bucket="other-bucket")))
    assert len({ids(r)["jobId"] for r in (first, third, fourth)}) == 3
    assert not server.batch_run.calls


def test_first_use_and_interrupted_publication(server, preview, monkeypatch):
    server.batch_root = server.batch_root / "new-workspace" / "batch"
    rename = Path.rename

    def interrupt(path, destination):
        raise PermissionError("private path")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", interrupt)
        with pytest.raises(ValueError, match="storage"):
            dispatch(server, "prepare", preview)
    assert dispatch(server, "list", {}) == {"jobs": []}

    def lost_response(path, destination):
        rename(path, destination)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", lost_response)
        with pytest.raises(KeyboardInterrupt):
            dispatch(server, "prepare", preview)
    receipt, = dispatch(server, "list", {})["jobs"]
    assert dispatch(server, "prepare", preview) == receipt
    assert not server.batch_run.calls


def test_rejects_stale_study_and_browser_overrides(server, preview):
    changed = deepcopy(preview)
    changed["definition"]["variants"].reverse()
    mismatch = deepcopy(preview)
    mismatch["definition"]["variants"][0]["config"]["training"]["policy_seeds"] = [12]
    for invalid in (changed, mismatch, dict(preview, config={}), dict(preview, variant=True),
                    dict(preview, variant=0), dict(preview, variant=3),
                    dict(preview, target=dict(TARGET, credentials="secret")),
                    dict(preview, target=dict(TARGET, image="untrusted:latest"))):
        with pytest.raises(ValueError):
            dispatch(server, "prepare", invalid)
    assert dispatch(server, "list", {}) == {"jobs": []}
    assert not server.batch_run.calls


def test_provider_gate_and_exact_fields(server, preview):
    receipt = quoted(server, dispatch(server, "prepare", preview))
    key = ids(receipt)
    with pytest.raises(ValueError, match="Approval"):
        dispatch(server, "submit", dict(key, approved_sha256="wrong"))
    assert not server.batch_run.calls
    server.batch_run = None
    for action, extra in (("submit", dict(approved_sha256=receipt["budget"]["approval"])),
                          ("refresh", {}), ("cancel", {}), ("retrieve", dict(archive=ARCHIVE))):
        with pytest.raises(ValueError, match="disabled"):
            dispatch(server, action, dict(key, **extra))
    for action, data in (("current", dict(jobId="../outside")), ("list", {"path": "x"}),
                         ("retrieve", dict(key, archive=ARCHIVE, destination="outside")),
                         ("open", key), ("unknown", {})):
        with pytest.raises(ValueError):
            dispatch(server, action, data)


def test_recovery_cancellation_and_fresh_approval(server, preview):
    receipt = quoted(server, dispatch(server, "prepare", preview))
    key = ids(receipt)
    job = dict(jobId=key["jobId"])
    cloud = server.batch_run
    cloud.fault = "submit"
    with pytest.raises(ValueError, match="timed out"):
        submit(server, receipt)
    assert dispatch(server, "current", job)["state"] == "SUBMISSION_UNKNOWN"
    with pytest.raises(ValueError):
        submit(server, receipt)
    cloud.fault = None
    observed = dispatch(server, "refresh", key)
    assert observed["state"] == observed["provider_state"] == "RUNNING"
    assert observed["provider_observed_at"]
    assert dispatch(server, "cancel", key)["state"] == "CANCELLATION_IN_PROGRESS"
    cloud.state = "CANCELLED"
    assert dispatch(server, "refresh", key)["state"] == "CANCELLED"
    successor = quoted(server, dispatch(server, "retry", key))
    assert successor["review"]["predecessor"] == key["attemptId"]
    snapshot = cloud.calls.copy()
    for action in ("refresh", "cancel", "retry", "retrieve", "submit"):
        extra = {"archive": ARCHIVE} if action == "retrieve" else {}
        if action == "submit":
            extra["approved_sha256"] = successor["budget"]["approval"]
        with pytest.raises(ValueError, match="Stale"):
            dispatch(server, action, dict(key, **extra))
    with pytest.raises(ValueError, match="Approval"):
        dispatch(server, "submit", dict(ids(successor), approved_sha256=receipt["budget"]["approval"]))
    assert dispatch(server, "prepare", preview) == successor
    history = dispatch(server, "history", job)["attempts"]
    assert [r["state"] for r in history] == ["CANCELLED", "PREPARED"]
    assert cloud.calls == snapshot and cloud.calls.count("submit") == 1


def test_busy_and_falsey_transport(server, preview):
    receipt = quoted(server, dispatch(server, "prepare", preview))
    cloud = server.batch_run

    class Transport:
        def __bool__(self):
            return False

        def __call__(self, *args, **kwargs):
            with pytest.raises(ValueError, match="busy"):
                submit(server, receipt)
            return cloud(*args, **kwargs)

    server.batch_run = Transport()
    assert submit(server, receipt)["state"] == "RUNNING"
    assert cloud.calls == ["stage", "submit", "describe"]


def test_transport_errors_are_private(server, preview):
    def denied(*args, **kwargs):
        raise subprocess.CalledProcessError(1, ["secret"], stderr="secret")

    server.batch_run = denied
    with pytest.raises(ValueError, match="access") as exc:
        submit(server, quoted(server, dispatch(server, "prepare", preview)))
    assert "secret" not in str(exc.value)


@pytest.mark.parametrize("damage", ["missing", "swapped", "rewritten"])
def test_binding_rejects_missing_or_replaced_journal(server, preview, damage):
    receipt = quoted(server, dispatch(server, "prepare", preview))
    path, = server.batch_root.glob("*/job.sqlite")
    if damage == "missing":
        path.unlink()
    elif damage == "swapped":
        dispatch(server, "prepare", dict(preview, variant=1))
        other, = set(server.batch_root.glob("*/job.sqlite")) - {path}
        path.write_bytes(other.read_bytes())
    else:
        # Loading SQLite before libsumo during Windows test collection can
        # select the wrong native library. Only this corruption case needs it.
        import sqlite3
        with sqlite3.connect(path) as db:
            del receipt["local_verified"]
            receipt["review"]["files"]["run.sh"] = "changed"
            receipt["review_sha256"] = sha256(json.dumps(receipt["review"], sort_keys=True).encode()).hexdigest()
            db.execute("UPDATE attempts SET receipt=?", (json.dumps(receipt),))
        db.close()
    with pytest.raises(ValueError):
        submit(server, receipt)
    with pytest.raises(ValueError):
        dispatch(server, "prepare", preview)
    assert not server.batch_run.calls
    assert path.exists() == (damage != "missing")


def test_download_recovery_verification_and_no_overwrite(server, preview, monkeypatch):
    cloud = server.batch_run
    cloud.state = "SUCCEEDED"
    key = ids(submit(server, quoted(server, dispatch(server, "prepare", preview))))
    data = dict(key, archive=ARCHIVE)
    for name in ("../" + ARCHIVE, "gs://bucket/" + ARCHIVE, "other.tar.gz"):
        with pytest.raises(ValueError):
            dispatch(server, "retrieve", dict(key, archive=name))
    cloud.fault = "download"
    with pytest.raises(ValueError):
        dispatch(server, "retrieve", data)
    cloud.fault = None
    result = dispatch(server, "retrieve", data)
    path = server.batch_root / "downloads" / key["jobId"] / key["attemptId"] / ARCHIVE
    assert verified_archive(server, key["jobId"], key["attemptId"]) == (path, result)
    assert result["local_verified"] and result["archive_sha256"] == sha256(path.read_bytes()).hexdigest()
    assert dispatch(server, "retrieve", data) == result
    with monkeypatch.context() as patch:
        patch.setattr("junctionrl.deployment.operator.MAX_DOWNLOAD_BYTES", 1)
        assert not dispatch(server, "current", {"jobId": key["jobId"]})["local_verified"]
    path.write_bytes(b"changed")
    assert not dispatch(server, "list", {})["jobs"][0]["local_verified"]
    with pytest.raises(ValueError):
        verified_archive(server, key["jobId"], key["attemptId"])
    with pytest.raises(ValueError):
        dispatch(server, "retrieve", data)
    assert path.read_bytes() == b"changed"
    assert cloud.calls.count("download") == 2


@pytest.mark.parametrize("interrupt", ["receipt", "publish"])
def test_interrupted_retrieval_allows_explicit_retry(server, preview, monkeypatch, interrupt):
    cloud = server.batch_run
    cloud.state = "SUCCEEDED"
    key = ids(submit(server, quoted(server, dispatch(server, "prepare", preview))))
    data = dict(key, archive=ARCHIVE)
    destination = server.batch_root / "downloads" / key["jobId"] / key["attemptId"]
    rename = Path.rename

    def stop_publication(path, target):
        if target == destination:
            raise PermissionError("interrupted publication")
        return rename(path, target)

    def stop_receipt(operator, receipt, **changes):
        assert changes["archive"] == ARCHIVE
        raise OSError("interrupted receipt")

    # The fake transport creates a new gzip header on every download. Freeze
    # its timestamp so the retry retrieves the same object byte for byte.
    monkeypatch.setattr("time.time", lambda: 1700000000)
    with monkeypatch.context() as patch:
        if interrupt == "receipt":
            patch.setattr("junctionrl.deployment.operator.BatchOperator._update", stop_receipt)
        else:
            patch.setattr(Path, "rename", stop_publication)
        with pytest.raises(ValueError, match="storage"):
            dispatch(server, "retrieve", data)
    assert not destination.exists()
    current = dispatch(server, "current", dict(jobId=key["jobId"]))
    assert not current["local_verified"]
    assert ("archive" in current) == (interrupt == "publish")
    assert cloud.calls.count("download") == 1
    result = dispatch(server, "retrieve", data)
    assert result["local_verified"]
    assert result["archive_sha256"] == sha256((destination / ARCHIVE).read_bytes()).hexdigest()
    assert cloud.calls.count("download") == 2


def test_linked_journal_rejected(server, preview):
    receipt = quoted(server, dispatch(server, "prepare", preview))
    path, = server.batch_root.glob("*/job.sqlite")
    (server.batch_root / "alias").hardlink_to(path)
    with pytest.raises(ValueError, match="Unsafe"):
        submit(server, receipt)
    assert not server.batch_run.calls


def test_missing_binding_does_not_block_other_job_cancellation(server, preview):
    dispatch(server, "prepare", preview)
    binding, = server.batch_root.glob("*/*.sha256")
    second = quoted(server, dispatch(server, "prepare", dict(preview, variant=1)))
    submit(server, second)
    binding.unlink()
    listing = dispatch(server, "list", {})
    assert listing["unreadable"] == 1
    assert [ids(item) for item in listing["jobs"]] == [ids(second)]
    with pytest.raises(ValueError):
        dispatch(server, "prepare", preview)
    assert dispatch(server, "cancel", ids(second))["state"] == "CANCELLATION_IN_PROGRESS"


def test_linked_download_rejected_before_provider(server, preview):
    cloud = server.batch_run
    cloud.state = "SUCCEEDED"
    key = ids(submit(server, quoted(server, dispatch(server, "prepare", preview))))
    destination = server.batch_root / "downloads" / key["jobId"] / key["attemptId"]
    destination.mkdir(parents=True)
    source = server.batch_root / "evidence"
    source.write_bytes(b"unchanged")
    (destination / ARCHIVE).hardlink_to(source)
    with pytest.raises(ValueError):
        dispatch(server, "retrieve", dict(key, archive=ARCHIVE))
    assert source.read_bytes() == b"unchanged" and "download" not in cloud.calls
