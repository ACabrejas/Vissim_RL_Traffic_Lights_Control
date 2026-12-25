"""Local observations and reserve checks without launching a learner."""

from types import SimpleNamespace

import pytest

from junctionrl.experiments import progress, runner
from junctionrl.experiments.storage import read_json
from junctionrl.gui.execution import starter


def test_training_progress_distinguishes_live_and_durable_work(tmp_path, monkeypatch):
    attempt = "a" * 32
    monkeypatch.setenv("JUNCTIONRL_LOCAL_ATTEMPT", attempt)
    now = [1.0]
    monkeypatch.setattr(progress, "monotonic", lambda: now[0])
    writer = progress.TrainingProgress.for_local_attempt(
        tmp_path, 13, 8, {"completed_episodes": 3, "decisions": 18}
    )
    path = tmp_path / f"progress-{attempt}.json"
    writer.publish(3, 20, 2)
    first = read_json(path)
    assert (first["policySeed"], first["attemptId"], first["currentEpisode"]) == (13, attempt, 4)
    assert (first["committedDecisions"], first["decisions"]) == (18, 20)
    assert first["state"] == "training" and first["requestedEpisodes"] == 8

    now[0] += 1
    writer.publish(4, 24, 0)
    assert read_json(path) == first
    now[0] += 1
    writer.publish(4, 25, 1)
    live = read_json(path)
    assert (live["completedEpisodes"], live["committedEpisodes"]) == (4, 3)
    writer.publish(4, 25, 1, committed=True)
    assert read_json(path)["committedDecisions"] == 25
    writer.finish({"completed_episodes": 8, "decisions": 49, "partial_episode_decisions": 1})
    final = read_json(path)
    assert final["state"] == "completed" and final["currentEpisode"] is None
    assert final["committedEpisodes"] == 8 and final["committedDecisions"] == 49


@pytest.mark.parametrize("token", [None, "../outside", "b" * 33])
def test_progress_only_uses_a_valid_workbench_attempt(tmp_path, monkeypatch, token):
    if token is None:
        monkeypatch.delenv("JUNCTIONRL_LOCAL_ATTEMPT", raising=False)
    else:
        monkeypatch.setenv("JUNCTIONRL_LOCAL_ATTEMPT", token)
    assert progress.TrainingProgress.for_local_attempt(tmp_path, 13, 8, None) is None
    assert not list(tmp_path.iterdir())


def test_headroom_is_checked_during_unrecorded_training(tmp_path, monkeypatch):
    env = SimpleNamespace(completed=0, episode_decisions=0)
    monkeypatch.setattr(runner, "Diagnostics", lambda *args: None)
    now = [1.0]
    checked = []
    monkeypatch.setattr(runner, "monotonic", lambda: now[0])

    def check(directory):
        checked.append(directory)
        if len(checked) > 1:
            raise OSError("simulated low space")

    monkeypatch.setattr(runner, "check_run_headroom", check)
    callback = runner.TrainingCheckpoints(tmp_path, "ppo", {}, env, None, {}, None)
    callback.locals = {"infos": [{}]}
    assert callback._on_step()
    now[0] += 1
    assert callback._on_step()
    assert checked == [tmp_path]
    now[0] += 1
    with pytest.raises(OSError, match="simulated low space"):
        callback._on_step()
    assert checked == [tmp_path, tmp_path]


def test_train_and_resume_check_space_before_opening_run(tmp_path, monkeypatch):
    config = starter()["config"]
    config["training"].pop("recording", None)
    run = tmp_path / "blocked"
    monkeypatch.setattr(runner, "_device", lambda _: "cpu")
    monkeypatch.setattr(runner, "REGISTRY", {"ppo": SimpleNamespace(resolve=lambda: None)})
    checked = []

    def check(path):
        checked.append(path)
        raise OSError("simulated low space")

    monkeypatch.setattr(runner, "check_run_headroom", check)
    with pytest.raises(OSError, match="simulated low space"):
        runner.train(run, config)
    with pytest.raises(OSError, match="simulated low space"):
        runner.resume(run)
    assert checked == [run, run]
    assert not run.exists()
