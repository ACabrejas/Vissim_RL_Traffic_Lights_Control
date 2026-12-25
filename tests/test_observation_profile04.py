"""Synthetic checks of versioned junction-observation profiles."""

import pytest

from junctionrl.experiments.observation_profile import (
    normalize_profile, observation_controls, wrap_observation,
)


def test_profile_requires_explicit_version_and_remaining_time():
    valid = dict(version=1, fields=["remaining_time", "queues", "clearance_remaining"], history=3)
    effective = observation_controls(valid, queue_count=3)
    assert effective["frameWidth"] == 5
    assert effective["observationWidth"] == 15
    assert effective["frameOrder"] == "oldest_to_newest"
    assert effective["resetPadding"] == "repeat_initial_observation"
    assert effective["omitsNativeFields"]
    assert observation_controls(valid)["observationWidth"] is None
    normalized = normalize_profile(valid)
    valid["fields"].append("stage")
    assert normalized["fields"] == ["remaining_time", "queues", "clearance_remaining"]
    for invalid in (
        dict(valid, version=True), dict(valid, history=True), dict(valid, history=9),
        dict(valid, fields=["queues"]), dict(valid, fields=["remaining_time", "remaining_time"]),
        dict(valid, fields=["remaining_time", ["queues"]]), dict(valid, fields=["remaining_time", "speed"]),
    ):
        with pytest.raises(ValueError, match="observation_profile"):
            normalize_profile(invalid)


def test_observation_history_preserves_rewards_boundaries_and_steps():
    gym = pytest.importorskip("gymnasium")
    np = pytest.importorskip("numpy")

    class ScriptedJunction(gym.Env):
        action_space = gym.spaces.Discrete(4)
        observation_space = gym.spaces.Box(
            low=np.zeros(8, dtype=np.float32),
            high=np.array([11, 12, 13, 3, 45, 6, 3, 1], dtype=np.float32),
        )

        def __init__(self):
            self.actions = []
            self.info = {"sim_time_s": 0}

        def reset(self, *, seed=None, options=None):
            self.reset_arguments = seed, options
            self.steps = 0
            return np.array([2, 4, 6, 1, 9, 3, 2, 1], dtype=np.float32), self.info

        def step(self, action):
            self.actions.append(action)
            self.steps += 1
            first = self.steps == 1
            observation = [3, 5, 7, 1, 12, 2, 2, 0.75] if first else [4, 6, 8, 2, 0, 0, 2, 0.5]
            return np.asarray(observation, dtype=np.float32), -4.0, not first, False, self.info

    raw = ScriptedJunction()
    env = wrap_observation(raw, dict(version=1, fields=["remaining_time", "queues", "clearance_remaining"], history=2))
    assert env.action_space is raw.action_space
    assert env.unwrapped is raw
    np.testing.assert_array_equal(env.observation_space.high, [1, 11, 12, 13, 6] * 2)
    initial, info = env.reset(seed=7, options={"sumo_seed": 9})
    assert raw.reset_arguments == (7, {"sumo_seed": 9})
    assert info is raw.info
    assert env.observation_space.contains(initial)
    np.testing.assert_array_equal(initial, [1, 2, 4, 6, 3] * 2)
    initial[:] = -1
    first, reward, terminated, truncated, info = env.step(2)
    np.testing.assert_array_equal(first, [1, 2, 4, 6, 3, 0.75, 3, 5, 7, 2])
    assert (reward, terminated, truncated) == (-4.0, False, False)
    assert info is raw.info
    final, reward, terminated, truncated, _ = env.step(3)
    np.testing.assert_array_equal(final, [0.75, 3, 5, 7, 2, 0.5, 4, 6, 8, 0])
    assert (reward, terminated, truncated) == (-4.0, True, False)
    assert raw.actions == [2, 3]
    np.testing.assert_array_equal(env.reset()[0], [1, 2, 4, 6, 3] * 2)
