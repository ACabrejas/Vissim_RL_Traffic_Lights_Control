import os
import pytest

np = pytest.importorskip("numpy")
gym = pytest.importorskip("gymnasium")
pytest.importorskip("sumo")
pytest.importorskip("traci")
if os.environ.get("RL_TSC_BACKEND", "libsumo" if os.name == "nt" else "traci") == "libsumo":
    pytest.importorskip("libsumo")

from gymnasium.utils.env_checker import check_env
from junctionrl.junction_env import JunctionEnv
from junctionrl.junctions import JUNCTIONS
from junctionrl.stages import StageTiming


def rollout(env, policy):
    obs, info = env.reset(options={"sumo_seed": 1234})
    assert info["sumo_seed"] == 1234
    assert env.observation_space.contains(obs)
    reward_sum = 0
    while True:
        obs, reward, terminated, truncated, info = env.step(env.baseline(policy))
        assert env.observation_space.contains(obs) and not truncated
        reward_sum += reward
        if terminated:
            break
    assert info["step_duration_s"] == 1 and info["sim_time_s"] == env.duration
    metrics = info["traffic_metrics"]
    assert metrics["teleports"] == metrics["colliding_vehicles"] == 0
    assert metrics["scheduled"] >= metrics["inserted"] >= metrics["arrived"] > 0
    assert metrics["mean_queue_vehicles"] == pytest.approx(-reward_sum / env.duration)
    with pytest.raises(gym.error.ResetNeeded):
        env.step(0)
    return metrics


@pytest.mark.parametrize("scenario", JUNCTIONS)
def test_matched_junction_baselines(scenario):
    with JunctionEnv(scenario, duration=181) as env:
        fixed = rollout(env, "fixed")
        queue = rollout(env, "queue")
        assert fixed["scheduled"] == queue["scheduled"]


def test_gym_interface_and_subset_validation():
    with JunctionEnv("protected_cross", duration=91, stage_indices=(2, 0, 3, 1)) as env:
        check_env(env, skip_render_check=True)
        assert env.action_space.n == 4
        env.reset(seed=19)
        with pytest.raises(ValueError):
            env.step(4)
        obs, *_ = env.step(1)
        assert obs[-5] == 0
        env.step(1)
        obs, *_ = env.step(1)
        assert tuple(obs[-5:-1]) == (0, 0, 3, 1)
        obs, *_ = env.step(3)
        assert tuple(obs[-5:-1]) == (0, 0, 0, 1)
        obs, *_ = env.step(3)
        assert tuple(obs[-5:-1]) == (1, 3, 0, 1)
    for invalid in ((0, 1), (2, 2), (-1, 4), (1, 8)):
        with pytest.raises(ValueError):
            JunctionEnv("protected_cross", stage_indices=invalid)


def test_broken_reward_releases_simulator():
    def bad_reward(_):
        raise ArithmeticError
    env = JunctionEnv(duration=7, reward_fn=bad_reward)
    env.reset(seed=42)
    with pytest.raises(ArithmeticError):
        env.step(0)
    with JunctionEnv(duration=1) as another:
        another.reset(seed=42)
        assert another.step(0)[2]


def test_custom_maximum_preserves_cycle_and_shared_lane_can_clear():
    with JunctionEnv("protected_cross", duration=25,
                     timing=StageTiming(maximum_green_s=12)) as env:
        env.reset(seed=15)
        for _ in range(4):
            env.step(env.baseline("fixed"))
        assert env.clock.stage == 2
        assert env.baseline("fixed") == 0
    with JunctionEnv("five_leg", duration=30) as env:
        env.reset(seed=15)
        env.queues = tuple(int(lane == "iNE_0") for lane in env.network.lanes)
        assert sum(env.queues) == 1
        assert env.baseline("queue") != 0
