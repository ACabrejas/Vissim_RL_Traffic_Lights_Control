"""Test durable Workbench dispatch and progress using synthetic jobs."""
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from junctionrl.gui import runner
from junctionrl.gui.execution import starter


def _enqueue(root, monkeypatch):
    yaml = pytest.importorskip("yaml")
    config = starter()["config"]
    config["training"].pop("recording")
    monkeypatch.setattr(runner, "_launch", Mock())
    rows = {
        name: runner.submit(root, name, [config], [yaml.safe_dump(config)], "approved")
        for name in ("first", "second", "third")
    }
    return config, rows


def test_restart_drains_same_attempts_and_respects_cancel(tmp_path, monkeypatch):
    _, rows = _enqueue(tmp_path, monkeypatch)
    old = datetime.now(timezone.utc) - timedelta(hours=1)
    for offset, (name, row) in enumerate(rows.items()):
        when = (old + timedelta(seconds=offset)).isoformat()
        runner._write(tmp_path / name / "status.json", dict(row, queuedAt=when, updatedAt=when))
    assert runner.status(tmp_path, "first")["state"] == "queued"
    runner.cancel(tmp_path, "second", rows["second"]["attemptId"])
    calls = []

    def finish(path, row):
        calls.append((path.name, row["attemptId"]))
        runner._save(path, row, state="completed")

    monkeypatch.setattr(runner, "_run", finish)
    runner.resume_queue(tmp_path)
    runner._launch.assert_called_with(tmp_path / "first", rows["first"]["attemptId"])
    runner._worker(tmp_path / "first", rows["first"]["attemptId"])
    runner._worker(tmp_path / "third", rows["third"]["attemptId"])
    assert calls == [(name, rows[name]["attemptId"]) for name in ("first", "third")]
    assert runner.status(tmp_path, "second")["state"] == "cancelled"


def test_live_progress_is_attempt_bound_and_expires(tmp_path, monkeypatch):
    config, rows = _enqueue(tmp_path, monkeypatch)
    path = tmp_path / "first"
    row = rows["first"]
    runner._save(path, row, state="running")
    run = path / "variant-1"
    policy = run / "policies" / "11"
    state_path = policy / "checkpoints" / "episode-000002-a" / "state.json"
    state_path.parent.mkdir(parents=True)
    runner._write(run / "manifest.json", dict(config=config))
    runner._write(policy / "latest.json", {"checkpoint": state_path.parent.name})
    runner._write(state_path, dict(completed_episodes=2, decisions=20))
    stale_path = policy / f"progress-{rows['second']['attemptId']}.json"
    live_path = policy / f"progress-{row['attemptId']}.json"
    progress = dict(schemaVersion=1, attemptId=row["attemptId"], policySeed=11, updatedAt=runner._now(),
                    requestedEpisodes=6, state="training", completedEpisodes=3, currentEpisode=4,
                    currentEpisodeDecisions=6, decisions=36)

    def learner():
        return runner.status(tmp_path, path.name)["progressInfo"]["learners"][0]

    runner._write(stale_path, progress)
    with runner._lease(path / ".worker") as held:
        assert held
        assert learner()["liveStatus"] == "unknown"
        runner._write(live_path, progress)
        assert learner()["live"]["decisions"] == 36
        assert learner()["committed"] == {"episodes": 2, "decisions": 20}
        old = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat()
        runner._write(live_path, dict(progress, updatedAt=old))
        assert learner()["live"] is None
        assert learner()["committed"]["decisions"] == 20
