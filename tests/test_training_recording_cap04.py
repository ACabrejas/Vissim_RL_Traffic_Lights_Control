"""Check opt-in training limits without starting a simulator."""
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from junctionrl.dataset import DatasetWriter, RecordingLimitError
from junctionrl.experiments import local_storage
from junctionrl.experiments.config import normalize
from junctionrl.experiments.recording import TrainingDataset
from junctionrl.experiments.storage import read_json
from junctionrl.gui.execution import starter


def test_training_byte_limit_is_optional_and_saved_limits_remain():
    config = starter()["config"]
    recording = config["training"]["recording"]
    recording["byte_limit"] = 1_000_000
    assert normalize(config)["training"]["recording"]["byte_limit"] == 1_000_000
    recording.pop("byte_limit")
    assert "byte_limit" not in normalize(config)["training"]["recording"]
    recording["byte_limit"] = None
    assert "byte_limit" not in normalize(config)["training"]["recording"]
    recording["byte_limit"] = 1
    with pytest.raises(ValueError, match="byte_limit"):
        normalize(config)


def test_training_recording_checks_headroom_with_or_without_cap(tmp_path, monkeypatch):
    @dataclass
    class Timing:
        decision_s: int = 6

    checked = []

    def headroom(path, *, write_bytes):
        if path.name != ".pending":
            return
        checked.append((path, write_bytes))
        if len(checked) == 2:
            raise OSError("Insufficient volume headroom")

    monkeypatch.setattr(local_storage, "check_headroom", headroom)
    monkeypatch.setattr("junctionrl.dataset._encode", lambda _: b"x" * 40_000)
    config = starter()["config"]
    config["training"]["recording"].pop("byte_limit", None)
    run = dict(config=normalize(config), runtime={}, source_revision=None)
    env = SimpleNamespace(unwrapped=SimpleNamespace(timing=Timing()))
    attempt = "f" * 32
    monkeypatch.setenv("JUNCTIONRL_LOCAL_ATTEMPT", attempt)
    recording = TrainingDataset(tmp_path / "uncapped", run, 11, 0)
    recording.open(env)
    recording.stage(1, 101, [])
    assert recording.staging.limit is None and checked[0][1] > 40_000
    before = {p.name: p.read_bytes() for p in recording.staging.path.iterdir() if p.is_file()}
    with pytest.raises(OSError, match="headroom"):
        recording.stage(2, 102, [])
    assert before == {p.name: p.read_bytes() for p in recording.staging.path.iterdir() if p.is_file()}
    assert not (recording.path.parent / "recording-blocked.json").exists()
    run["config"]["training"]["recording"]["byte_limit"] = 65_536
    capped = TrainingDataset(tmp_path / "capped", run, 11, 0)
    capped.open(env)
    with pytest.raises(RecordingLimitError, match="Dataset byte limit reached") as blocked:
        capped.stage(1, 101, [])
    error = blocked.value
    assert error.cap_bytes == capped.limit - capped.published
    assert error.required_bytes == capped.staging.used + error.additional_bytes
    assert read_json(capped.path.parent / "recording-blocked.json") == dict(
        schemaVersion=1, attemptId=attempt, totalCapBytes=65_536,
        requiredBytes=capped.published + error.required_bytes, additionalBytes=error.additional_bytes,
        policySeed=11,
    )
    assert len(checked) == 2
    assert DatasetWriter(tmp_path / "collection", {}).limit == 1_000_000_000
