"""Independent storage/recovery checks using disposable encoded episodes."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from junctionrl.dataset import DatasetWriter, Dataset
from junctionrl.experiments import storage


def rows():
    return [dict(time_s=0, duration_s=6, observation=[0], next_observation=[1],
                 action=0, executed=0, reward=-1, terminated=True, truncated=False)]


def test_commit_restage_with_unchanged_directory_timestamp(tmp_path):
    pending = tmp_path / ".pending"
    writer = DatasetWriter(pending, {}, byte_limit=65536)
    writer.write_episode("one", rows(), seed=1)
    for shard in pending.glob("*.episode"):
        shard.rename(tmp_path / shard.name)
    expected_before = sum(p.stat().st_size for p in pending.iterdir() if p.is_file())
    real_stat = Path.stat

    def coarse_stat(path, *args, **kwargs):
        value = real_stat(path, *args, **kwargs)
        if path == pending:
            return SimpleNamespace(st_mtime_ns=writer._stamp, st_mode=value.st_mode)
        return value

    with patch.object(Path, "stat", coarse_stat):
        writer.write_episode("two", rows(), seed=2)
    expected_after = sum(p.stat().st_size for p in pending.iterdir() if p.is_file())
    assert expected_after > expected_before
    assert writer.used == expected_after, "Moved episode remains charged in cached staging usage"


def test_duplicate_record_is_idempotent_and_conflict_preserves_bytes(tmp_path):
    writer = DatasetWriter(tmp_path, {}, byte_limit=65536)
    assert writer.write_episode("one", rows(), seed=1)
    before = {p.name: p.read_bytes() for p in tmp_path.glob("*.episode")}
    assert writer.write_episode("one", rows(), seed=1) is False
    changed = rows()
    changed[0]["reward"] = -2
    with pytest.raises(ValueError, match="Conflicting"):
        writer.write_episode("one", changed, seed=1)
    assert before == {p.name: p.read_bytes() for p in tmp_path.glob("*.episode")}
    assert Dataset(tmp_path).ids() == {"one"}


def test_checkpoint_pointer_failure_keeps_previous_checkpoint_and_orphan(tmp_path):
    class Model:
        def save(self, path):
            path.write_bytes(b"synthetic-model")

    storage.save_checkpoint(tmp_path, "ppo", Model(), {"completed_episodes": 5})
    old = (tmp_path / "latest.json").read_bytes()
    original_write = storage.write_json

    def fail_pointer(path, value):
        if path.name == "latest.json":
            raise OSError("injected pointer publication failure")
        return original_write(path, value)

    with patch.object(storage, "write_json", fail_pointer):
        with pytest.raises(OSError, match="publication"):
            storage.save_checkpoint(tmp_path, "ppo", Model(), {"completed_episodes": 10})
    assert (tmp_path / "latest.json").read_bytes() == old
    pointer = json.loads(old)
    assert (tmp_path / "checkpoints" / pointer["checkpoint"] / "model.zip").is_file()
    assert len(list((tmp_path / "checkpoints").glob("episode-*"))) == 2


def test_explicit_worker_recovery_is_single_and_workspace_bound(tmp_path, monkeypatch):
    from junctionrl import study
    from junctionrl.gui.execution import starter
    from junctionrl.gui import runner
    from junctionrl.experiments.storage import read_json, write_json

    worker_starts = []

    class FakeWorker:
        def wait(self):
            return 0

    def fake_popen(args, **kwargs):
        worker_starts.append(args)
        return FakeWorker()

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)
    request = dict(schemaVersion=1, target="local", configs=[starter()["config"]],
                   metrics=["mean_queue_vehicles"])
    approved = study.preview(tmp_path, request)["studyId"]
    with pytest.raises(ValueError, match="Approval"):
        study.run(tmp_path / "other", request, approved)
    receipt = study.run(tmp_path, request, approved)
    job, first = receipt["jobId"], receipt["attemptId"]
    assert study.run(tmp_path, request, approved)["attemptId"] == first
    assert study.cancel(tmp_path, job, first)["state"] == "cancelling"
    path = tmp_path / "jobs" / job / "status.json"
    write_json(path, dict(read_json(path), state="cancelled"))
    with pytest.raises(ValueError, match="original approved"):
        study.recover(tmp_path, job, first, "f" * 64)
    assert len(worker_starts) == 1
    second = study.recover(tmp_path, job, first, approved)
    assert second["attempts"] == [first, second["attemptId"]]
    assert second["attemptId"] != first
    assert study.recover(tmp_path, job, first, approved)["attemptId"] == second["attemptId"]
    assert len(worker_starts) == 2
