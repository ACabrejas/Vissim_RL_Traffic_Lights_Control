"""Independent arithmetic and boundary checks using a disposable simulator double."""
from math import exp
import gymnasium as gym
import pytest
from junctionrl.control import discounted_interval, discount_factor
from junctionrl.reward_catalog import RewardMeasurements, score_reward
from junctionrl.experiments.interval import IntervalReward
from junctionrl.experiments.runner import SeededEpisodes


class Clock(gym.Env):
    decision_s = 6
    on_second = None

    def __init__(self, duration=6, terminated=True, truncated=False):
        self.duration = duration
        self.terminated = terminated
        self.truncated = truncated
        self.observation_space = gym.spaces.Discrete(1)
        self.action_space = gym.spaces.Discrete(1)

    def reset(self, *, seed=None, options=None):
        return 0, {"sumo_seed": options["sumo_seed"]}

    def step(self, action):
        for _ in range(self.duration):
            if self.on_second:
                self.on_second(None, (2, 3))
        return 0, -5, self.terminated, self.truncated, {
            "sim_time_s": self.duration, "step_duration_s": self.duration,
            "traffic_metrics": {}}


def test_queue_population_and_time_arithmetic():
    measurement = RewardMeasurements(6, (2, 3), queue_seconds=30)
    assert score_reward("queue_sum", measurement) == -5
    assert score_reward("queue_pln", measurement) == pytest.approx(-5/6)
    assert score_reward("queue_integral", measurement) == -30


def test_end_of_second_discount_and_continuation():
    reward, continuation = discounted_interval([-2, -4], half_life_s=1)
    assert reward == -2
    assert continuation == 0.25
    assert discount_factor(6, half_life_s=6) == 0.5


@pytest.mark.parametrize("duration", [1, 5, 6])
def test_interval_first_sample_origin_and_partial_hold(duration):
    env = Clock(duration)
    hook_calls = []
    hook = lambda connection, queues: hook_calls.append(queues)
    env.on_second = hook
    wrapped = IntervalReward(env, "queue", 3, 2)
    _, reward, done, truncated, info = wrapped.step(0)
    expected = sum(-5 * exp(-second/3) for second in range(duration)) / 6
    assert reward == pytest.approx(expected)
    assert info["second_scores"] == [-5] * duration
    assert env.on_second is hook
    assert len(hook_calls) == duration
    assert done and not truncated


def test_finite_horizon_counts_and_seed_cycle():
    wrapped = SeededEpisodes(Clock(), [101, 102], 0, 6)
    wrapped.reset()
    *_, info = wrapped.step(0)
    assert info["completed_episode"]["traffic_seed"] == 101
    assert info["completed_episode"]["episode_decisions"] == 1
    assert info["completed_episode"]["return"] == -5
    wrapped.reset()
    *_, info = wrapped.step(0)
    assert info["completed_episode"]["traffic_seed"] == 102


@pytest.mark.parametrize(("duration", "terminated", "truncated"),
                         [(5, True, False), (6, False, True)])
def test_broken_or_truncated_simulation_cannot_complete_training(duration, terminated, truncated):
    wrapped = SeededEpisodes(Clock(duration, terminated, truncated), [101], 0, 6)
    wrapped.reset()
    with pytest.raises(RuntimeError, match="configured horizon"):
        wrapped.step(0)
    assert wrapped.completed == 0
