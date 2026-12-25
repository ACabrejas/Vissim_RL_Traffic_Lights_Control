import json
import os
from pathlib import Path
import subprocess

import pytest

from junctionrl.experiments.housekeeping import apply_cleanup, inspect_storage, preview_cleanup
from junctionrl.experiments.storage import lock_run


POLICY = "policies/15"
EVENT = POLICY + "/tensorboard/attempt-f3n_0q/MaskablePPO_1/events.out.tfevents.867.host.1.0"
EVENT2 = EVENT + ".2"


def put(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def run(tmp_path):
    root = tmp_path / "actual run"
    put(root, "manifest.json", json.dumps({
        "schema_version": 1, "config": {"training": {"policy_seeds": [15]}},
    }).encode())
    return root


def test_inventory_and_exact_cleanup_preserve_recovery_and_evidence(run):
    artifacts = {
        f"{POLICY}/checkpoints/episode-000002-1/model.zip": ("models", b"model"),
        f"{POLICY}/checkpoints/episode-000002-1/replay.pkl.gz": ("replay", b"replay"),
        f"{POLICY}/experience/trace.episode": ("recordings", b"trace"),
        f"{POLICY}/experience/.pending/next.episode": ("pending", b"next"),
        f"{POLICY}/experience/.pending/old.discarded": ("pending", b"discarded"),
        f"{POLICY}/diagnostics.jsonl": ("diagnostics", b"diagnostics"),
        f"{POLICY}/checkpoints/tmp1a2b3c4d/checkpoint/model.zip": ("temporary", b"staging"),
        "report.html": ("reports", b"report"),
        "report-checksums.json": ("reports", b"receipt"),
        "evaluation.json": ("reports", b"evaluation"),
        "stdout.log": ("logs", b"runner stdout"),
        EVENT2: ("logs", b"other event log"),
    }
    for name, (_, data) in artifacts.items():
        put(run, name, data)
    event = put(run, EVENT, b"event log")
    inventory = inspect_storage(run)
    for category in {category for category, _ in artifacts.values()} - {"logs"}:
        expected = [len(data) for kind, data in artifacts.values() if kind == category]
        assert inventory["categories"][category] == {"bytes": sum(expected), "files": len(expected)}
    assert inventory["total_bytes"] == sum(path.stat().st_size for path in run.rglob("*") if path.is_file())
    assert [row["path"] for row in inventory["candidates"]] == [EVENT, EVENT2]
    plan = preview_cleanup(run, [EVENT])
    assert plan["total_bytes"] == len(b"event log")
    assert not (run / ".lock").exists()
    with pytest.raises(ValueError, match="confirmation"):
        apply_cleanup(run, [EVENT], plan["digest"])
    assert event.read_bytes() == b"event log"
    assert apply_cleanup(run, [EVENT], plan["digest"], confirmed=True) == {
        "removed": [EVENT], "reclaimed_bytes": len(b"event log"),
    }
    assert not event.exists()
    for name, (_, data) in artifacts.items():
        assert (run / name).read_bytes() == data


def test_changed_selection_file_contents_and_run_are_stale(run, tmp_path):
    first = put(run, EVENT, b"111")
    second = put(run, EVENT2, b"222")
    plan = preview_cleanup(run, [EVENT2, EVENT])
    assert plan == preview_cleanup(run, [EVENT, EVENT2])
    with pytest.raises(ValueError, match="preview changed"):
        apply_cleanup(run, [EVENT], plan["digest"], confirmed=True)
    modified = second.stat().st_mtime_ns
    second.write_bytes(b"333")
    os.utime(second, ns=(second.stat().st_atime_ns, modified))
    with pytest.raises(ValueError, match="preview changed"):
        apply_cleanup(run, [EVENT2, EVENT], plan["digest"], confirmed=True)
    assert first.read_bytes() == b"111"
    assert second.read_bytes() == b"333"
    relocated = tmp_path / "different run"
    run.rename(relocated)
    with pytest.raises(ValueError, match="preview changed"):
        apply_cleanup(relocated, [EVENT2, EVENT], plan["digest"], confirmed=True)


@pytest.mark.parametrize("name", [
    "../" + EVENT, "/" + EVENT, EVENT.replace("/", "\\"),
    EVENT.replace("/tensorboard/", "/./tensorboard/"), EVENT + ":stream", EVENT + ".",
    EVENT.replace("/15/", "/88/"),
    "policies/15/checkpoints/episode-000002-1/model.zip",
    "policies/15/experience/.pending/episode.episode", "report.json", "unknown.log",
])
def test_only_exact_allowlisted_files_can_be_selected(run, name):
    with pytest.raises(ValueError, match="eligible"):
        preview_cleanup(run, [name])


@pytest.mark.parametrize("worker_only", [False, True])
def test_active_writer_holds_cleanup_lock(run, worker_only):
    event = put(run, EVENT, b"logs")
    review = preview_cleanup(run, [EVENT])
    with lock_run(run / POLICY if worker_only else run, initializing=worker_only):
        with pytest.raises(RuntimeError, match="Another command"):
            apply_cleanup(run, [EVENT], review["digest"], confirmed=True)
    assert event.read_bytes() == b"logs"


def test_duplicate_selection_and_missing_reviewed_file(run):
    keep = put(run, EVENT, b"first")
    missing = put(run, EVENT2, b"second")
    with pytest.raises(ValueError, match="once"):
        preview_cleanup(run, [EVENT, EVENT])
    review = preview_cleanup(run, [EVENT, EVENT2])
    missing.unlink()
    with pytest.raises(ValueError, match="preview changed"):
        apply_cleanup(run, [EVENT, EVENT2], review["digest"], confirmed=True)
    assert keep.read_bytes() == b"first"


def test_hardlink_is_skipped_and_cannot_replace_reviewed_file(run, tmp_path):
    file = put(run, EVENT, b"log")
    outside = put(tmp_path, "somewhere-else", b"log")
    review = preview_cleanup(run, [EVENT])
    file.unlink()
    os.link(outside, file)
    inventory = inspect_storage(run)
    assert inventory["skipped"] == [EVENT]
    assert inventory["candidates"] == []
    with pytest.raises(ValueError, match="Unsafe run file"):
        apply_cleanup(run, [EVENT], review["digest"], confirmed=True)
    assert outside.read_bytes() == file.read_bytes() == b"log"


def test_writer_lock_cannot_redirect_to_hardlink(run, tmp_path):
    event = put(run, EVENT, b"log")
    review = preview_cleanup(run, [EVENT])
    outside = put(tmp_path, "outside.lock", b"lock contents")
    os.link(outside, run / ".lock")
    with pytest.raises(ValueError, match="Unsafe run file"):
        apply_cleanup(run, [EVENT], review["digest"], confirmed=True)
    assert event.read_bytes() == b"log"
    assert outside.read_bytes() == b"lock contents"


def test_directory_redirect_is_skipped_and_cannot_replace_reviewed_directory(run, tmp_path):
    file = put(run, EVENT, b"log")
    review = preview_cleanup(run, [EVENT])
    folder = file.parent
    outside = tmp_path / "outside"
    folder.rename(outside)
    if os.name == "nt":
        command = subprocess.run(["cmd", "/c", "mklink", "/J", str(folder), str(outside)],
                                 capture_output=True)
        assert command.returncode == 0, command.stderr.decode(errors="replace")
    else:
        folder.symlink_to(outside, target_is_directory=True)
    inventory = inspect_storage(run)
    assert inventory["skipped"] == [Path(EVENT).parent.as_posix()]
    assert inventory["candidates"] == []
    with pytest.raises((OSError, ValueError)):
        apply_cleanup(run, [EVENT], review["digest"], confirmed=True)
    with pytest.raises(ValueError, match="Unsafe run directory"):
        inspect_storage(folder)
    assert (outside / file.name).read_bytes() == b"log"
