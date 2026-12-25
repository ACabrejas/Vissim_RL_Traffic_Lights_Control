"""Verify a stalled TraCI learner's hard-exit fallback with a disposable simulator."""

import json
import os
import subprocess
import sys
from contextlib import suppress
from time import monotonic, sleep

import pytest

from junctionrl.sumo_tools import sumo_binary


_STALL_WITH_LIVE_TRACI = """
import json
import os
from pathlib import Path
import sys
from threading import Event, Thread
from time import sleep

from junctionrl.experiments.policy_worker import _watch_parent
from junctionrl.sumo import SingleCross

stopped, finished = Event(), Event()
with SingleCross(seed=13, duration=60) as env:
    assert not env.step(0).done
    simulator = env._connection._process
    descriptor = os.dup(sys.stdin.fileno())
    Thread(target=_watch_parent, args=(descriptor, stopped, finished), daemon=True).start()
    ready = Path(sys.argv[1])
    temporary = ready.with_suffix(".tmp")
    temporary.write_text(json.dumps([os.getpid(), simulator.pid]), encoding="ascii")
    temporary.replace(ready)
    assert stopped.wait(30), "Coordinator EOF did not reach the worker watcher"
    ready.with_suffix(".eof").touch()
    # Simulate a learner stuck inside a call while its TraCI connection is live.
    sleep(60)
"""


_COORDINATOR = """
import os
import subprocess
import sys

group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
         else {"start_new_session": True})
worker = subprocess.Popen([sys.argv[1], "-B", "-c", sys.argv[2], sys.argv[3]], stdin=subprocess.PIPE, **group)
raise SystemExit(worker.wait())
"""


def _wait_for_simulator(ready, coordinator):
    deadline = monotonic() + 15
    while monotonic() < deadline and coordinator.poll() is None:
        try:
            return json.loads(ready.read_text(encoding="ascii"))
        except FileNotFoundError:
            sleep(0.05)
    pytest.fail("The disposable TraCI worker did not publish its active SUMO PID.")


def _running(process, psutil):
    with suppress(psutil.NoSuchProcess):
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    return False


def test_traci_process_exits_with_stalled_learner(tmp_path):
    pytest.importorskip("traci")
    psutil = pytest.importorskip("psutil")
    try:
        sumo_binary()
    except RuntimeError as error:
        pytest.skip(str(error))
    scratch = str(tmp_path)
    ready = tmp_path / "active-simulator"
    env = dict(os.environ, RL_TSC_BACKEND="traci", TEMP=scratch, TMP=scratch, TMPDIR=scratch)
    log = tmp_path / "worker.log"
    owned = []
    with log.open("wb") as stream, subprocess.Popen(
        # The coordinator only needs the standard library. Launch the actual
        # base executable so a Windows venv redirector cannot outlive its kill.
        [sys._base_executable, "-B", "-c", _COORDINATOR, sys.executable, _STALL_WITH_LIVE_TRACI, str(ready)],
        stdin=subprocess.DEVNULL, stdout=stream, stderr=stream, env=env,
    ) as coordinator:
        try:
            learner_pid, simulator_pid = _wait_for_simulator(ready, coordinator)
            owned = psutil.Process(coordinator.pid).children(recursive=True)
            descendants = {process.pid: process for process in owned}
            assert {learner_pid, simulator_pid} <= descendants.keys()
            coordinator.kill()
            assert coordinator.wait(timeout=10) != 0
            _, alive = psutil.wait_procs(owned, timeout=12)
            assert ready.with_suffix(".eof").is_file(), log.read_text(encoding="utf-8", errors="replace")
            running = [process.pid for process in alive if _running(process, psutil)]
            assert not running, f"Fixture processes still running: {running}\n" + log.read_text(
                encoding="utf-8", errors="replace",
            )
        finally:
            if coordinator.poll() is None:
                with suppress(psutil.NoSuchProcess):
                    owned.extend(psutil.Process(coordinator.pid).children(recursive=True))
                coordinator.kill()
            for process in set(owned):
                if _running(process, psutil):
                    with suppress(psutil.NoSuchProcess):
                        process.kill()
            psutil.wait_procs(owned, timeout=5)
