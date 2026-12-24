import shutil
from importlib.util import find_spec

import pytest

from junctionrl.sumo import SingleCross


pytest.importorskip("traci")
pytestmark = pytest.mark.skipif(
    find_spec("sumo") is None and shutil.which("sumo") is None,
    reason="install the optional SUMO extra to run real-simulator tests",
)


def test_decisions_apply_switch_and_extension_times_and_record_resulting_queue():
    with SingleCross(seed=1001, duration=120) as env:
        assert env.observe().stage == 0
        first = env.step(0)
        change = env.step(1)
        extension = env.step(1)
        assert (first.seconds, change.seconds, extension.seconds) == (6, 9, 3)
        assert (first.observation.stage, change.observation.stage, extension.observation.stage) == (0, 1, 1)
        step = extension
        while not step.done:
            step = env.step(1)
            assert step.reward == -sum(step.observation.queues)
        assert step.time == 120
        assert step.reward < 0  # A vehicle queued on the held-red approaches.
        metrics = env.metrics()
        assert 0 <= metrics["arrived"] <= metrics["inserted"] <= metrics["scheduled"]
        assert metrics["mean_queue_vehicles"] > 0


def test_fixed_cycle_and_episode_horizon():
    with SingleCross(seed=1001, duration=60) as env:
        first, second, last = (env.fixed_step() for _ in range(3))
        assert (first.time, second.time, last.time) == (28, 56, 60)
        assert (first.observation.stage, second.observation.stage) == (1, 0)
        assert last.done and last.seconds == 4


def test_uniform_samples_include_amber_and_match_metrics():
    from junctionrl.rewards import queue_squared

    samples = []
    with SingleCross(seed=1001, duration=180, reward_fn=queue_squared, on_sample=samples.append) as env:
        step = env.step(1)
        while not step.done:
            step = env.step(1)
            assert step.reward == queue_squared(step.observation.queues)
        assert [sample.time for sample in samples] == list(range(1, 181))
        assert [s.indication for s in samples[:4]] == ["amber", "amber", "amber", "green"]
        assert sum(sum(s.queues) for s in samples) / 180 == env.metrics()["mean_queue_vehicles"]


@pytest.mark.parametrize("fixed, horizon", [(False, 4), (True, 29), (False, 11), (True, 31)])
def test_all_red_signal_and_horizon(fixed, horizon):
    from junctionrl.control import TwoStageTiming

    states = []

    def record(sample):
        state = env._connection.trafficlight.getRedYellowGreenState("cross")
        states.append((sample.stage, sample.indication, state))

    timing = TwoStageTiming(all_red_s=2)
    with SingleCross(seed=7, duration=horizon, timing=timing, on_sample=record) as env:
        step = env.fixed_step() if fixed else env.step(1)
        if not step.done:
            step = env.fixed_step()
        assert step.done and step.time == horizon
        assert step.observation.stage == int(horizon in (11, 31))
    expected = [(0, "green", "GrGr")] * (25 if fixed else 0)
    expected += [(0, "amber", "yryr")] * 3 + [(0, "all_red", "rrrr")] * 2
    expected += [(1, "green", "rGrG")] * 6
    assert states == expected[:horizon]


def test_in_process_simulation_never_launches_traci(monkeypatch):
    import os
    import traci

    pytest.importorskip("libsumo")
    if os.name == "nt":
        monkeypatch.delenv("RL_TSC_BACKEND", raising=False)
    else:
        monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")
    monkeypatch.setattr(traci, "start", lambda *a, **kw: pytest.fail("started TraCI"))
    with SingleCross(seed=7, duration=6) as env:
        with pytest.raises(RuntimeError, match="one active simulation"):
            with SingleCross(seed=8):
                pytest.fail("opened a second simulation")
        assert env.step(0).done
    with SingleCross(seed=9, duration=6) as env:
        assert env.step(0).done
