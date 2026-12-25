"""Synthetic volume checks with no simulator or model training."""

import errno
from types import SimpleNamespace

import pytest

from junctionrl.experiments import local_storage, storage


def test_each_volume_and_exact_reserve_boundary(tmp_path, monkeypatch):
    local = tmp_path / "runs"
    local.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    queried = []

    def disk_usage(path):
        queried.append(path)
        return SimpleNamespace(free=100 if path == local else 80)

    monkeypatch.setenv(local_storage.RESERVE_ENV, "80")
    monkeypatch.setattr(local_storage.tempfile, "gettempdir", lambda: str(scratch))
    monkeypatch.setattr(local_storage.shutil, "disk_usage", disk_usage)
    local_storage.check_run_headroom(local / "new-run")
    assert queried == [local, scratch]
    result = local / "result.json"
    result.touch()
    local_storage.check_headroom(result, write_bytes=20)
    assert queried[-1] == local
    with pytest.raises(OSError) as error:
        local_storage.check_headroom(local / "result.json", write_bytes=21)
    assert error.value.errno == errno.ENOSPC
    monkeypatch.setenv(local_storage.RESERVE_ENV, "81")
    with pytest.raises(OSError, match="scratch"):
        local_storage.check_run_headroom(local / "new-run")


def test_json_replacement_rechecks_space_before_writing(tmp_path, monkeypatch):
    output = tmp_path / "latest.json"
    output.write_text('{"old": true}', encoding="utf-8")
    monkeypatch.setenv(local_storage.RESERVE_ENV, "100")
    free = iter((1000, 100))
    monkeypatch.setattr(local_storage.shutil, "disk_usage",
                        lambda _: SimpleNamespace(free=next(free, 100)))

    with pytest.raises(OSError) as error:
        storage.write_json(output, {"new": True})

    assert error.value.errno == errno.ENOSPC
    assert storage.read_json(output) == {"old": True}
    assert list(tmp_path.iterdir()) == [output]


def test_failed_checkpoint_does_not_publish_unknown_archive(tmp_path, monkeypatch):
    disk = SimpleNamespace(free=1000)
    monkeypatch.setenv(local_storage.RESERVE_ENV, "100")
    monkeypatch.setattr(local_storage.shutil, "disk_usage", lambda _: disk)

    class Model:
        def save(self, path):
            path.write_bytes(b"model")
            disk.free = 99

    with pytest.raises(OSError) as error:
        storage.save_checkpoint(tmp_path, "ppo", Model(), {"completed_episodes": 1})

    assert error.value.errno == errno.ENOSPC
    assert not (tmp_path / "latest.json").exists()
    assert not list((tmp_path / "checkpoints").iterdir())
