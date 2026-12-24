import shutil
from importlib.util import find_spec

import pytest


gym = pytest.importorskip("gymnasium")
np = pytest.importorskip("numpy")
env_checker = pytest.importorskip("gymnasium.utils.env_checker")
pytest.importorskip("traci")
pytestmark = pytest.mark.skipif(
    find_spec("sumo") is None and shutil.which("sumo") is None,
    reason="install the optional SUMO extra to run real-simulator tests",
)

from junctionrl.gymnasium_env import SingleCrossEnv


def test_gymnasium_environment_checker():
    with SingleCrossEnv(duration=45) as env:
        env_checker.check_env(env, skip_render_check=True)


def test_seeded_reset_and_finite_horizon():
    def rollout(env):
        steps = []
        terminated = False
        while not terminated:
            obs, reward, terminated, truncated, info = env.step(np.int64(1))
            assert env.observation_space.contains(obs)
            assert reward == -sum(obs[:4])
            assert not truncated
            steps.append((obs.tolist(), reward, terminated, info))
        return steps

    with SingleCrossEnv(duration=45) as env:
        with pytest.raises(gym.error.ResetNeeded):
            env.step(0)

        initial, reset_info = env.reset(seed=73)
        np.testing.assert_array_equal(initial, [0, 0, 0, 0, 0, 1])
        assert reset_info["sim_time_s"] == 0
        with pytest.raises(ValueError, match="action must be"):
            env.step(2)
        first_trace = rollout(env)
        assert first_trace[0][0][4] == 1
        assert first_trace[0][3]["step_duration_s"] == 9
        final_obs, _, _, final_info = first_trace[-1]
        assert final_obs[-1] == 0
        assert final_info["sim_time_s"] == 45
        assert "mean_queue_vehicles" in final_info["traffic_metrics"]
        with pytest.raises(gym.error.ResetNeeded):
            env.step(0)

        initial, next_reset_info = env.reset(seed=73)
        assert reset_info == next_reset_info
        assert rollout(env) == first_trace

        _, next_reset_info = env.reset()
        assert reset_info["sumo_seed"] != next_reset_info["sumo_seed"]


def test_reset_replaces_live_episode_and_close_is_idempotent():
    env = SingleCrossEnv(duration=60)
    try:
        _, reset_info = env.reset(seed=7)
        env.step(1)
        observation, repeated_reset_info = env.reset(seed=7)
        assert reset_info == repeated_reset_info
        np.testing.assert_array_equal(observation, [0, 0, 0, 0, 0, 1])
        _, _, _, _, info = env.step(0)
        assert info["sim_time_s"] == 6
    finally:
        env.close()
        env.close()


def test_custom_reward_and_explicit_sumo_seed():
    from junctionrl.control import TwoStageTiming

    timing = TwoStageTiming(minimum_green_s=8)
    with SingleCrossEnv(duration=8, timing=timing, reward_fn=lambda queues: 42) as env:
        _, reset = env.reset(options={"sumo_seed": 1001})
        assert reset["sumo_seed"] == 1001
        _, reward, terminated, _, info = env.step(0)
        assert reward == 42 and terminated
        assert info["step_duration_s"] == 8
