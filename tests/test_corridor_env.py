"""Exercise the corridor Gymnasium API and optional PPO integration."""

import json
import os
import shutil
from importlib.util import find_spec

import pytest


gym = pytest.importorskip("gymnasium")
np = pytest.importorskip("numpy")
env_checker = pytest.importorskip("gymnasium.utils.env_checker")
pytest.importorskip("traci")
if os.getenv("RL_TSC_BACKEND", "libsumo" if os.name == "nt" else "traci") == "libsumo":
    pytest.importorskip("libsumo")
pytestmark = pytest.mark.skipif(
    find_spec("sumo") is None and shutil.which("sumo") is None,
    reason="install the optional SUMO extra to run real-simulator tests",
)

from junctionrl.corridor_env import CorridorEnv


def test_gymnasium_environment_checker():
    with CorridorEnv(duration=25) as env:
        env_checker.check_env(env, skip_render_check=True)


def test_joint_requests_use_independent_clearance_and_partial_final_interval():
    with CorridorEnv(duration=13) as env:
        with pytest.raises(gym.error.ResetNeeded):
            env.step([0, 1])
        observation, reset_info = env.reset(options={"sumo_seed": 1001})
        assert reset_info == {"sumo_seed": 1001, "sim_time_s": 0}
        np.testing.assert_array_equal(observation, [0] * 24 + [1])
        with pytest.raises(ValueError, match="one integer stage"):
            env.step([0.5, 1])
        with pytest.raises(ValueError, match="one integer stage"):
            env.step([0])

        lengths = []
        total_reward = 0.0
        timings = []
        for expected_time in (3, 6, 9, 12, 13):
            observation, reward, terminated, truncated, info = env.step([0, 1])
            assert env.observation_space.contains(observation)
            assert info["sim_time_s"] == expected_time
            assert not truncated
            assert terminated == (expected_time == 13)
            lengths.append(info["step_duration_s"])
            total_reward += reward
            timings.append(observation[:-1].reshape(2, 12)[:, 8:].tolist())

        assert timings[2] == [[0, 9, 0, 0], [0, 0, 1, 0]]
        assert timings[3] == [[0, 12, 0, 0], [1, 1, 0, 0]]
        assert lengths == [3, 3, 3, 3, 1]
        assert observation[-1] == 0
        assert -total_reward == pytest.approx(info["traffic_metrics"]["mean_queue_vehicles"] * 13)
        with pytest.raises(gym.error.ResetNeeded):
            env.step([0, 1])


def test_reward_scope_preserves_traffic_for_equal_joint_actions():
    def run(reward_mode, focus):
        rewards = []
        with CorridorEnv(duration=45, demand="near_saturation", reward_mode=reward_mode, focus_junction=focus) as env:
            env.reset(options={"sumo_seed": 1001})
            for _ in range(15):
                _, reward, _, _, info = env.step([0, 0])
                rewards.append(reward)
        return np.asarray(rewards), info["traffic_metrics"]

    network, network_metrics = run("network", 0)
    north, north_metrics = run("local", 0)
    south, south_metrics = run("local", 1)
    assert network_metrics == north_metrics == south_metrics
    assert np.any(north < 0) and np.any(south < 0)
    assert np.any(north != south)
    np.testing.assert_array_equal(network, north + south)
    for index, local in enumerate((north, south)):
        assert -local.sum() == sum(network_metrics["queue_vehicle_seconds_by_approach"][index].values())


def test_seeded_training_resets_exclude_held_out_seed():
    with CorridorEnv() as env:
        _, before_exclusion = env.reset(seed=42)
    held_out = before_exclusion["sumo_seed"]
    with CorridorEnv(excluded_sumo_seeds=[held_out]) as env:
        _, reset = env.reset(seed=42)
        _, repeated = env.reset(seed=42)
        _, evaluation = env.reset(options={"sumo_seed": held_out})

    assert reset == repeated
    assert reset["sumo_seed"] != held_out
    assert evaluation["sumo_seed"] == held_out


def test_train_rejects_repeated_evaluation_seed(capsys):
    pytest.importorskip("stable_baselines3")
    from examples.train_corridor import main

    with pytest.raises(SystemExit, match="2"):
        main(["--eval-seed", "1001", "--eval-seed", "1001"])
    assert "each eval-seed must occur once" in capsys.readouterr().err


def test_saved_policy_matches_held_out_metrics_with_partial_interval(tmp_path, capsys):
    sb3 = pytest.importorskip("stable_baselines3")
    torch = pytest.importorskip("torch")
    from examples.train_corridor import main
    from junctionrl.corridor_run import run

    archive = tmp_path / "ppo.zip"
    previous_threads = torch.get_num_threads()
    torch.set_num_threads(1)
    try:
        main([
            "--steps", "1", "--duration", "31", "--train-seed", str(2**32 - 1),
            "--eval-seed", "0", "--save-model", str(archive),
        ])
        report = json.loads(capsys.readouterr().out)
        model = sb3.PPO.load(archive, device="cpu")
        replay = run("ppo", duration=31, seed=0, model=model, trace=True)
    finally:
        torch.set_num_threads(previous_threads)

    assert report["training_decisions"] == 128
    assert report["training_episode_lengths"] == [11] * 11
    assert report["evaluations"][0]["evaluation_seconds"] == len(replay["samples"]) == 31
    assert report["evaluations"][0]["traffic_metrics"] == replay["metrics"]
