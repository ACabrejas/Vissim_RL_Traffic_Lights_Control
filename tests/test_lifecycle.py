import gzip
import io
import json
from pathlib import Path

import pytest

from junctionrl.cli import main
from junctionrl.experiments.config import load_config, normalize
from junctionrl.experiments.storage import latest_checkpoint, read_json


def configuration(name="dqn"):
    return {
        "environment": {"kind": "single_cross", "scenario": "single_cross", "duration_s": 9},
        "algorithm": {"name": name},
        "training": {
            "episodes": 4, "policy_seeds": [41, 42], "traffic_seeds": [11, 12, 13],
            "checkpoint_every_episodes": 1,
        },
        "validation": {"traffic_seeds": [21]},
        "evaluation": {"traffic_seeds": [31, 32]},
    }


def test_config_requires_independent_traffic_seeds():
    config = configuration()
    config["evaluation"]["traffic_seeds"] = {"start": 10, "count": 3}
    with pytest.raises(ValueError, match="traffic seeds must be disjoint"):
        normalize(config)


@pytest.mark.parametrize("filename", ["single-cross.yaml", "protected-cross.yaml", "corridor.yaml"])
def test_example_experiment_configs(filename):
    pytest.importorskip("yaml")
    config = load_config(Path(__file__).resolve().parents[1] / "examples" / "configs" / filename)
    assert config["training"]["episodes"] >= 1500
    assert len(config["training"]["policy_seeds"]) > 1
    assert len(config["training"]["traffic_seeds"]) >= config["training"]["episodes"]


def test_dqn_resume_preserves_real_episodes_and_replay(monkeypatch, tmp_path):
    gym = pytest.importorskip("gymnasium")
    np = pytest.importorskip("numpy")
    sb3 = pytest.importorskip("stable_baselines3")
    from junctionrl.experiments import runner

    class InterruptibleEnvironment(gym.Env):
        observation_space = gym.spaces.Box(0, 1, shape=(1,), dtype=np.float32)
        action_space = gym.spaces.Discrete(2)

        def reset(self, *, seed=None, options=None):
            super().reset(seed=seed)
            self.episode_seed = options["sumo_seed"]
            seen_seeds.append(self.episode_seed)
            self.time = 0
            return np.zeros(1, np.float32), {"sumo_seed": self.episode_seed}

        def step(self, action):
            if interrupt and len(seen_seeds) == 2 and self.time == 3:
                raise KeyboardInterrupt
            self.time += 3
            info = {"sim_time_s": self.time}
            if self.time == 9:
                info["traffic_metrics"] = {"scheduled": 2, "arrived": 1, "mean_queue_vehicles": 1}
            return np.zeros(1, np.float32), -1.0, self.time == 9, False, info

    config = configuration()
    config["training"]["policy_seeds"] = [41]
    config["algorithm"]["parameters"] = {
        "buffer_size": 32, "learning_starts": 0, "batch_size": 4, "train_freq": 2,
    }
    run = tmp_path / "resume"
    directory = run / "policies" / "41"
    seen_seeds = []
    interrupt = True
    monkeypatch.setattr(runner, "make_environment", lambda config: InterruptibleEnvironment())
    monkeypatch.setattr(runner, "learned_metrics", lambda config, seed, model: {"scheduled": 2})
    with pytest.raises(KeyboardInterrupt):
        runner.train(run, normalize(config))

    first, state = latest_checkpoint(directory)
    assert state["completed_episodes"] == 1
    assert state["partial_episode_decisions"] == 1
    assert state["decisions"] == 4
    assert seen_seeds == [11, 12]
    assert (first / "replay.pkl.gz").is_file()

    interrupt = False
    runner.resume(run)
    last, state = latest_checkpoint(directory)
    assert state["completed_episodes"] == 4
    assert state["decisions"] == 14
    assert state["partial_episode_decisions"] == 1
    assert state["discarded_decisions_on_resume"] == 1
    assert [row["traffic_seed"] for row in state["episodes"]] == [11, 12, 13, 11]
    assert seen_seeds[:3] == [11, 12, 12]
    model = sb3.DQN.load(last / "model.zip", device="cpu")
    with io.BufferedReader(gzip.open(last / "replay.pkl.gz", "rb")) as handle:
        model.load_replay_buffer(handle)
    assert model.replay_buffer.size() == 14
    assert read_json(run / "validation.json")["pairs"][0]["traffic_seed"] == 21


def test_missing_tensorboard_keeps_run_path_available(monkeypatch, tmp_path):
    pytest.importorskip("stable_baselines3")
    from junctionrl.experiments import runner

    def missing(module):
        raise ImportError(module)

    monkeypatch.setattr(runner, "import_module", missing)
    config = configuration()
    config["training"]["tensorboard"] = True
    run = tmp_path / "run"
    with pytest.raises(ValueError, match=r"junctionrl\[experiment\]"):
        runner.train(run, normalize(config))
    assert not run.exists()


def test_tensorboard_separates_training_attempts(monkeypatch, tmp_path):
    gym = pytest.importorskip("gymnasium")
    np = pytest.importorskip("numpy")
    pytest.importorskip("stable_baselines3")
    pytest.importorskip("tensorboard")
    from tensorboard.backend.event_processing.event_accumulator import EventAccumulator

    from junctionrl.experiments import runner

    class InterruptibleEnvironment(gym.Env):
        observation_space = gym.spaces.Box(0, 1, shape=(1,), dtype=np.float32)
        action_space = gym.spaces.Discrete(2)

        def reset(self, *, seed=None, options=None):
            super().reset(seed=seed)
            self.episode_seed = options["sumo_seed"]
            return np.zeros(1, np.float32), {"sumo_seed": self.episode_seed}

        def step(self, action):
            if interrupt and self.episode_seed == 14:
                raise KeyboardInterrupt
            info = {"sim_time_s": 3, "traffic_metrics": {"scheduled": 2}}
            return np.zeros(1, np.float32), -1.0, True, False, info

    config = configuration("a2c")
    config["environment"]["duration_s"] = 3
    config["algorithm"]["parameters"] = {"n_steps": 1}
    config["training"].update(
        policy_seeds=[41], traffic_seeds=[11, 12, 13, 14], checkpoint_every_episodes=2, tensorboard=True,
    )
    monkeypatch.setattr(runner, "make_environment", lambda config: InterruptibleEnvironment())
    monkeypatch.setattr(runner, "learned_metrics", lambda config, seed, model: {"scheduled": 2})
    run = tmp_path / "run"
    interrupt = True
    with pytest.raises(KeyboardInterrupt):
        runner.train(run, normalize(config))

    interrupt = False
    runner.resume(run)
    timesteps = []
    for attempt in (run / "policies" / "41" / "tensorboard").glob("attempt-*"):
        event_file, = attempt.rglob("events.out.tfevents.*")
        events = EventAccumulator(str(event_file)).Reload()
        timesteps.append([event.step for event in events.Scalars("traffic/episode_return")])
    assert sorted(timesteps) == [[1, 2, 3], [3, 4]]


def test_cli_lifecycle_with_short_libsumo_episodes(monkeypatch, tmp_path, capsys):
    libsumo = pytest.importorskip("libsumo")
    pytest.importorskip("stable_baselines3")
    pytest.importorskip("yaml")
    pytest.importorskip("tensorboard")
    monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")

    config = configuration("ppo")
    config["algorithm"]["parameters"] = {"n_steps": 4, "batch_size": 4, "n_epochs": 1}
    config["training"].update(episodes=2, tensorboard=True)
    filename = tmp_path / "tiny.yaml"
    filename.write_text(json.dumps(config), encoding="utf-8")
    run = tmp_path / "run"
    main(["train", "--config", str(filename), "--run", str(run)])
    trained = json.loads(capsys.readouterr().out)
    assert len(trained["policies"]) == 2
    for policy in trained["policies"]:
        seed = policy["policy_seed"]
        directory = run / "policies" / str(seed)
        _, state = latest_checkpoint(directory)
        assert state["completed_episodes"] >= 2
        assert state["decisions"] % 4 == 0
        assert state["overshoot_episodes"] == state["completed_episodes"] - 2
        assert state["episodes"][0]["traffic_seed"] == 11
        assert list((directory / "tensorboard").rglob("events.out.tfevents.*"))

    main(["resume", "--run", str(run)])
    assert json.loads(capsys.readouterr().out) == trained
    main(["evaluate", "--run", str(run)])
    capsys.readouterr()
    evaluation = read_json(run / "evaluation.json")
    assert [pair["traffic_seed"] for pair in evaluation["pairs"]] == [31, 32]
    for pair in evaluation["pairs"]:
        assert set(pair["policies"]) == {"41", "42"}
        assert set(pair["baselines"]) == {"fixed", "queue"}
        measured = (*pair["policies"].values(), *pair["baselines"].values())
        assert len({metrics["scheduled"] for metrics in measured}) == 1

    main(["report", "--run", str(run)])
    report = json.loads(capsys.readouterr().out)
    assert report == read_json(run / "report.json")
    assert report["policies"][0]["paired_differences"]["fixed"]["mean_queue_vehicles"]["pairs"] == 2
    assert not report["all_policies_at_least_1500_episodes"]
    assert not libsumo.isLoaded()


@pytest.mark.parametrize(("kind", "scenario", "algorithm"), [
    ("junction", "protected_cross", "a2c"),
    ("corridor", "pair", "ppo"),
])
def test_short_libsumo_lifecycle_on_extended_environments(kind, scenario, algorithm, monkeypatch, tmp_path):
    libsumo = pytest.importorskip("libsumo")
    pytest.importorskip("stable_baselines3")
    from junctionrl.experiments import runner

    monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")
    config = configuration(algorithm)
    config["environment"].update(kind=kind, scenario=scenario, duration_s=4)
    config["algorithm"]["parameters"] = {"n_steps": 2}
    if kind == "junction":
        config["environment"]["stage_indices"] = [0, 1, 2, 3]
    else:
        config["algorithm"]["parameters"].update(batch_size=2, n_epochs=1)
    config["training"].update(episodes=1, policy_seeds=[41])
    config["evaluation"]["traffic_seeds"] = [31]
    run = tmp_path / "run"

    runner.train(run, normalize(config))
    runner.evaluate(run)
    pair, = read_json(run / "evaluation.json")["pairs"]
    assert pair["traffic_seed"] == 31
    assert set(pair["policies"]) == {"41"}
    assert set(pair["baselines"]) == {"fixed", "queue"}
    assert not libsumo.isLoaded()
