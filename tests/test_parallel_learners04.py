"""Local worker orchestration checks without starting a simulation."""

import os
import subprocess
from io import BytesIO
from threading import Event, Thread

import pytest

from junctionrl.experiments import policy_worker, runner
from junctionrl.experiments.storage import lock_run
from junctionrl.gui.execution import starter


def test_worker_limit_is_resource_setting_only(monkeypatch):
    monkeypatch.setattr(runner.os, "sched_getaffinity", lambda _: {0, 1}, raising=False)
    config = starter()["config"]
    original = config["training"]["policy_seeds"] = [17, 4, 39]
    assert runner._worker_count(config, 2) == 2
    assert config["training"]["policy_seeds"] == original
    for invalid in (0, -1, True, 3):
        with pytest.raises(ValueError, match="workers"):
            runner._worker_count(config, invalid)
    config["algorithm"]["device"] = "auto"
    with pytest.raises(ValueError, match="device"):
        runner._worker_count(config, 2)
    assert runner._worker_count(config, 1) == 1


def test_failed_worker_leaves_other_learners_eligible(monkeypatch, tmp_path):
    launched, active = [], set()

    class Worker:
        def __init__(self, seed):
            self.seed = seed
            self.stdin = BytesIO()
            self.poll_count = 0

        def poll(self):
            self.poll_count += 1
            if self.poll_count == 1:
                return None
            active.remove(self.seed)
            return 1 if self.seed == 11 else 0

    def launch(args, *, env, stdin, stdout, **_):
        seed = int(args[-1])
        assert len(active) < 2
        assert stdin == subprocess.PIPE and stdout == 2
        assert env["OMP_NUM_THREADS"] == env["MKL_NUM_THREADS"] == env["OPENBLAS_NUM_THREADS"] == "1"
        assert args[-2] == str(tmp_path.resolve())
        worker = Worker(seed)
        active.add(seed)
        launched.append(worker)
        return worker

    monkeypatch.setattr(runner.subprocess, "Popen", launch)
    monkeypatch.setattr(runner, "sleep", lambda _: None)
    with pytest.raises(RuntimeError, match=r"11: worker exited"):
        runner._parallel_policies(tmp_path, [11, 7, 52], 2)
    assert [w.seed for w in launched] == [11, 7, 52]
    assert not active and all(w.stdin.closed for w in launched)


def test_interrupt_closes_pipes_and_reaps_owned_workers(monkeypatch, tmp_path):
    launched = []

    class Worker:
        def __init__(self):
            self.stdin = BytesIO()
            self.killed = self.reaped = False

        def poll(self):
            return None

        def wait(self, timeout=None):
            assert self.stdin.closed
            if not self.killed:
                raise subprocess.TimeoutExpired("fake worker", timeout)
            self.reaped = True

        def kill(self):
            self.killed = True

    def launch(*args, **kwargs):
        worker = Worker()
        launched.append(worker)
        return worker

    def interrupt(_):
        raise KeyboardInterrupt

    monkeypatch.setattr(runner.subprocess, "Popen", launch)
    monkeypatch.setattr(runner, "sleep", interrupt)
    with pytest.raises(KeyboardInterrupt):
        runner._parallel_policies(tmp_path, [11, 7, 52], 2)
    assert len(launched) == 2 and all(w.stdin.closed and w.reaped for w in launched)


def test_workbench_cancel_file_prevents_parallel_launch(monkeypatch, tmp_path):
    stop = tmp_path / "cancel"
    stop.touch()
    monkeypatch.setenv("JUNCTIONRL_LOCAL_CANCEL_FILE", str(stop))

    def unexpected(*args, **kwargs):
        pytest.fail("A worker was launched after cancellation")

    monkeypatch.setattr(runner.subprocess, "Popen", unexpected)
    with pytest.raises(RuntimeError, match="cancelled"):
        runner._parallel_policies(tmp_path, [11, 7], 2)


def test_learner_lease_blocks_recovery_and_stopped_worker(monkeypatch, tmp_path):
    directory = runner.policy_directory(tmp_path, 7)
    directory.mkdir(parents=True)
    stopped = Event()
    called = []
    monkeypatch.setattr(runner, "_train_policy", lambda *args: called.append(args))

    with lock_run(directory, initializing=True):
        with pytest.raises(RuntimeError, match="Another command"):
            runner._leased_policy(tmp_path, {}, 7, {})
    stopped.set()
    with pytest.raises(RuntimeError, match="coordinator stopped"):
        runner._leased_policy(tmp_path, {}, 7, {}, stopped=stopped)
    assert not called
    runner._leased_policy(tmp_path, {}, 7, {})
    assert len(called) == 1


def test_parent_pipe_eof_signals_worker():
    descriptor, parent = os.pipe()
    stopped, finished = Event(), Event()
    watcher = Thread(target=policy_worker._watch_parent, args=(descriptor, stopped, finished))
    watcher.start()
    try:
        assert not stopped.is_set()
        os.close(parent)
        assert stopped.wait(2)
    finally:
        finished.set()
        watcher.join(2)
    assert not watcher.is_alive()
