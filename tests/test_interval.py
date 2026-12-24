"""Check interval reward hooks without a traffic simulator."""

from math import exp

import pytest

gym = pytest.importorskip("gymnasium")

from junctionrl.experiments.interval import IntervalReward


class TimedEnvironment(gym.Env):
    decision_s = 2
    on_second = None

    def reset(self, *, seed=None, options=None):
        return 0, {}

    def step(self, action):
        for queues in ((2,), (3,)):
            self.on_second(None, queues)
        return 0, 0, False, False, {"step_duration_s": 2}


def test_interval_preserves_observers_composed_between_resets():
    base = TimedEnvironment()
    env = IntervalReward(base, objective="queue", discount_s=10, scale=1)
    calls = []
    base.on_second = lambda conn, queues: calls.append(("original", queues))
    env.reset()
    original = base.on_second

    def observer(conn, queues):
        calls.append(("external", queues))
        original(conn, queues)

    base.on_second = observer
    env.reset()
    _, reward, _, _, info = env.step(0)
    assert calls == [("external", (2,)), ("original", (2,)), ("external", (3,)), ("original", (3,))]
    assert info["second_scores"] == [-2, -3]
    assert reward == pytest.approx((-2 - 3 * exp(-0.1)) / 10)
    assert base.on_second is observer


def test_interval_restores_observer_after_step_failure():
    def observer(_conn, _queues):
        raise ValueError("observer failure")

    base = TimedEnvironment()
    base.on_second = observer
    env = IntervalReward(base, objective="queue", discount_s=10, scale=1)
    env.reset()
    with pytest.raises(ValueError, match="observer failure"):
        env.step(0)
    assert base.on_second is observer
