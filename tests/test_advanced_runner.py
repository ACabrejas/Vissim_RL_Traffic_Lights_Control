"""Bounded end-to-end fixtures exercising the shared online runner."""

import json
from math import exp, isclose
from types import SimpleNamespace

import pytest

from junctionrl.cli import main
from junctionrl.dataset import Dataset
from junctionrl.experiments.algorithms import REGISTRY, register
from junctionrl.experiments.config import normalize
from junctionrl.experiments.storage import latest_checkpoint, read_json
from junctionrl.stages import StageClock, StageTiming


def config(name="ppo", **parameters):
    return normalize({
        "environment": {"kind": "junction", "scenario": "protected_cross", "duration_s": 72,
                        "decision_s": 9, "demand": "arterial"},
        "algorithm": {"name": name, "parameters": parameters},
        "training": {"episodes": 2, "policy_seeds": [15], "traffic_seeds": [30, 31],
                     "checkpoint_every_episodes": 1, "recording": {"profile": "research"}},
        "validation": {"traffic_seeds": [32]}, "evaluation": {"traffic_seeds": [33]},
    })


def test_registry_cli_and_validation(capsys):
    main(["algorithms"])
    providers = json.loads(capsys.readouterr().out)
    assert providers["maskable_ppo"]["masked"]
    assert providers["recurrent_ppo"]["recurrent"]
    assert providers["qrdqn"]["off_policy"]
    assert "corridor" not in providers["qrdqn"]["kinds"]
    invalid = config("qrdqn")
    invalid["environment"] = dict(kind="corridor", scenario="pair", duration_s=72)
    with pytest.raises(ValueError, match="corridor"):
        normalize(invalid)
    invalid = config()
    invalid["training"]["recording"]["every_episodes"] = 0
    with pytest.raises(ValueError, match="every_episodes"):
        normalize(invalid)
    invalid = config("ppo", gamma=0.5)
    invalid["environment"]["interval_reward"] = dict(objective="queue", scale=30, discount_s=90)
    with pytest.raises(ValueError, match="gamma"):
        normalize(invalid)


def test_masks_retain_deferred_requests_and_distinguish_committed_target():
    pytest.importorskip("gymnasium")
    from junctionrl.experiments.policies import stage_mask

    clock = StageClock(3, StageTiming(minimum_green_s=6, maximum_green_s=45, all_red_s=3), 1)
    assert stage_mask(clock, 6) == [False, True, False]
    # All requests emit six identical green seconds. At second seven alternative
    # requests emit the same amber but commit to two distinct targets.
    assert stage_mask(clock, 7) == [True, True, True]
    assert clock.green_age_s == 0
    for _ in range(45):
        clock.step(1)
    # Staying would force the cyclic fallback to 2.
    assert stage_mask(clock, 3) == [True, False, True]
    clock.step(0)
    assert stage_mask(clock, 3) == [True, False, False]
    assert stage_mask(clock, 12) == [True, True, True]


def test_recurrent_and_masked_inference_reset():
    gym = pytest.importorskip("gymnasium")
    import numpy as np
    from junctionrl.experiments.policies import episode_policy

    base = SimpleNamespace(request_mask=lambda: [True, False])
    env = SimpleNamespace(unwrapped=base, action_space=gym.spaces.Discrete(2))
    calls = []

    def predict(obs, *, state, episode_start, action_masks, deterministic):
        calls.append((state, episode_start.item(), action_masks.tolist(), deterministic))
        return np.array(0), 7

    model = SimpleNamespace(predict=predict, policy=SimpleNamespace(lstm_actor=True))
    policy = episode_policy(env, model)
    policy(None)
    policy(None)
    episode_policy(env, model)(None)
    assert calls == [(None, True, [True, False], True), (7, False, [True, False], True),
                     (None, True, [True, False], True)]


@pytest.fixture
def runner(monkeypatch):
    pytest.importorskip("libsumo")
    pytest.importorskip("stable_baselines3")
    monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")
    from junctionrl.experiments import runner

    return runner


@pytest.mark.parametrize("name, parameters, diagnostic", [
    ("qrdqn", dict(batch_size=4, train_freq=4, learning_starts=0, buffer_size=32,
                   policy_kwargs={"n_quantiles": 8}), "train/loss"),
    ("maskable_ppo", dict(n_steps=8, batch_size=8, n_epochs=1), "train/value_loss"),
    ("recurrent_ppo", dict(n_steps=8, batch_size=8, n_epochs=1,
                           policy_kwargs={"lstm_hidden_size": 8}), "train/value_loss"),
    ("trpo", dict(n_steps=8, batch_size=8, n_critic_updates=1, cg_max_steps=2), "train/value_loss"),
])
def test_contrib_lifecycle(tmp_path, name, parameters, diagnostic, runner, capsys):
    pytest.importorskip("sb3_contrib")
    from junctionrl.watch import main as watch

    run = tmp_path / name
    runner.train(run, config(name, **parameters))
    runner.evaluate(run)
    result = read_json(run / "evaluation.json")["pairs"][0]["policies"]["15"]
    watch(["--run", str(run), "--headless", "--seed", "33"])
    assert json.loads(capsys.readouterr().out)["traffic_metrics"] == result
    directory = run / "policies" / "15"
    checkpoint, state = latest_checkpoint(directory)
    assert (checkpoint / "replay.pkl.gz").exists() == REGISTRY[name].off_policy
    rows = [json.loads(line) for line in (directory / "diagnostics.jsonl").read_text().splitlines()]
    assert len(rows) == (4 if name == "qrdqn" else 2)
    assert rows[-1]["updates"] == state["optimizer_updates"]
    assert all(diagnostic in row["metrics"] for row in rows)
    if name == "qrdqn":
        assert rows[0]["metrics"]["probe/quantile_sd"] >= 0
        assert rows[0]["metrics"]["probe/sample_count"] == 4
    dataset = Dataset(directory / "experience")
    assert dataset.validate()["transitions"] == 16
    for meta, episode in dataset.episodes():
        assert meta["family"] == f"protected_cross:{meta['seed']}"
        assert episode[-1]["terminated"] and not episode[-1]["truncated"]
        for row in episode:
            assert ("action_mask" in row) == REGISTRY[name].masked
            assert row["duration_s"] == sum(r[0] for r in row["executed"]) == 9
            if name == "maskable_ppo":
                assert row["action_mask"][row["action"]]
    runner.resume(run)
    assert dataset.validate()["transitions"] == 16
    if name in ("maskable_ppo", "recurrent_ppo"):
        options = run / "replay.json"
        options.write_text(json.dumps({"seed": 33, "episodes": 2}), encoding="utf-8")
        main(["collect", "--config", str(options), "--checkpoint-run", str(run),
              "--run", str(run / "collected")])
        data = Dataset(run / "collected")
        assert data.metadata["checkpoint"] == checkpoint.name
        for header, collected in data.episodes():
            if header["seed"] == 33:
                assert collected[-1]["traffic_metrics"] == result
            assert ("action_mask" in collected[0]) == (name == "maskable_ppo")


def test_provider_extension_and_interruption(tmp_path, monkeypatch, runner, request):
    import stable_baselines3 as sb3
    from junctionrl.experiments import algorithms

    class OtherPPO(sb3.PPO):
        pass

    register("another_ppo", OtherPPO, defaults=dict(n_steps=8, batch_size=8, n_epochs=1), parameters=set())
    request.addfinalizer(lambda: algorithms._REGISTRY.pop("another_ppo"))
    with pytest.raises(ValueError, match="registered"):
        register("another_ppo", OtherPPO, defaults={}, parameters=set())
    run = tmp_path / "example"
    original = runner.save_checkpoint

    def interrupt(directory, name, model, state):
        if state["completed_episodes"] == 2:
            raise KeyboardInterrupt
        original(directory, name, model, state)

    cfg = config("another_ppo")
    cfg["training"]["recording"] = dict(every_episodes=2, profile="diagnostic")
    cfg["environment"]["interval_reward"] = dict(objective="squared", scale=130, discount_s=90)
    cfg = normalize(cfg)
    assert cfg["algorithm"]["parameters"]["gamma"] == exp(-9/90)
    monkeypatch.setattr(runner, "save_checkpoint", interrupt)
    with pytest.raises(KeyboardInterrupt):
        runner.train(run, cfg)
    directory = run / "policies" / "15"
    assert not Dataset(directory / "experience").ids()
    monkeypatch.setattr(runner, "save_checkpoint", original)
    runner.resume(run)
    records = [json.loads(s) for s in (directory / "diagnostics.jsonl").read_text().splitlines()]
    assert [(r["attempt"], r["decisions"]) for r in records] == [(0, 8), (1, 16)]
    [(head, rows)] = Dataset(directory / "experience").episodes()
    assert head["seed"] == 31
    for row in rows:
        assert row["second_scores"] == [-sum(q*q for q in tick) for tick in row["queue_trace"]]
        reference = sum(exp(-i/90)*score for i, score in enumerate(row["second_scores"])) / (90*130)
        assert isclose(reference, row["reward"])
    runner.evaluate(run)


def test_after_checkpoint_failure_and_recovery(tmp_path, monkeypatch, runner):
    run = tmp_path / "promotion"
    cfg = config("a2c", n_steps=8)
    original = runner.TrainingDataset.commit
    directory = run / "policies" / "15"
    data = directory / "experience"

    def interrupt(dataset):
        if dataset.completed == 0 and (directory / "latest.json").exists():
            raise KeyboardInterrupt
        original(dataset)

    monkeypatch.setattr(runner.TrainingDataset, "commit", interrupt)
    with pytest.raises(KeyboardInterrupt):
        runner.train(run, cfg)
    assert latest_checkpoint(directory)[1]["completed_episodes"] == 1
    assert Dataset(data).ids() == set()
    monkeypatch.setattr(runner.TrainingDataset, "commit", original)
    runner.resume(run)
    assert Dataset(data).ids() == {"a2c:15:1", "a2c:15:2"}
    assert not list((data / ".pending").glob("*.episode"))


@pytest.mark.parametrize("kind, scenario", [("single_cross", "short_blocks"), ("corridor", "pair")])
def test_masked_other_layouts(tmp_path, runner, kind, scenario):
    pytest.importorskip("sb3_contrib")
    cfg = config("maskable_ppo", n_steps=8, batch_size=8, n_epochs=1)
    cfg["environment"] = dict(kind=kind, scenario=scenario, duration_s=24)
    cfg["training"].update(episodes=1, recording={"profile": "minimal"})
    runner.train(tmp_path, normalize(cfg))
    runner.evaluate(tmp_path)
    data = Dataset(tmp_path / "policies" / "15" / "experience")
    for _, rows in data.episodes():
        for row in rows:
            assert "measurements" not in row
            if kind == "corridor":
                assert len(row["action_mask"]) == 4
                assert all(row["action_mask"][2*i+a] for i, a in enumerate(row["action"]))
            else:
                assert row["action_mask"][row["action"]]


def test_sweep_recording_limits_and_dataset_index(tmp_path, runner):
    from junctionrl.sweep import _plan, run_sweep

    cfg = config("a2c", n_steps=8)
    cfg["training"] = dict(episodes=1, recording={"byte_limit": 99_990_000_000}, checkpoint_every_episodes=1)
    del cfg["validation"], cfg["evaluation"]
    settings = {
        "root": "jobs", "seed": 101,
        "tasks": [
            dict(id="a", kind="train", config=cfg,
                 seed_counts=dict(policies=1, training=1, validation=1, evaluation=1)),
            dict(id="b", kind="collect", settings=dict(scenario="protected_cross", duration=18)),
        ],
    }
    with pytest.raises(ValueError, match="100 GB"):
        _plan(settings)
    cfg["training"]["recording"]["byte_limit"] = 1_000_000
    result = run_sweep(settings, base_directory=tmp_path)
    assert len(result["datasets"]) == 2
    from junctionrl.offline import OfflineData
    data = OfflineData([tmp_path / "jobs" / folder for folder in result["datasets"]])
    assert len(list(data.episodes())) == 2


def test_integration_with_branch_and_offline_archive(tmp_path, capsys, runner):
    import os
    from pathlib import Path
    from zipfile import ZipFile
    from junctionrl.experiments.config import load_config
    from junctionrl.offline import OfflineData

    if os.name != "nt":
        pytest.skip("Replay qualification currently requires Windows libsumo.")
    pytest.importorskip("yaml")
    recipe = Path(__file__).resolve().parents[1] / "examples/configs/recorded-junction.yaml"
    runner.train(tmp_path, load_config(recipe))
    data = tmp_path / "policies" / "15" / "experience"
    alternatives = tmp_path / "branches"
    cmd = ["branch", "--source", str(data), "--episode-id", "ppo:15:1",
           "--decision", "0", "--horizon", "14", "--run", str(alternatives), "--all-distinct"]
    main(cmd)
    report = json.loads(capsys.readouterr().out)
    assert len(report["reward_deltas"]) == 8
    assert report["reward_deltas"][str(report["source_request"])] == 0
    main(cmd)
    assert json.loads(capsys.readouterr().out) == report
    other = Dataset(alternatives)
    assert other.validate()["episodes"] == 9
    for header, rows in other.episodes():
        if header["parent"]:
            assert header["parent"] == report["source_id"]
            assert [r["duration_s"] for r in rows] == [9, 5]
            assert rows[-1]["truncated"] and not rows[-1]["terminated"]
    merged = OfflineData([data, alternatives])
    assert all("reward" in row for row in merged.transitions(reward="queue_squared_integral"))
    split = merged.split(seed=101)
    assert ("protected_cross:30" in split.train) == (report["source_id"] in split.train)
    with ZipFile(other.archive(tmp_path / "branches.zip")) as archive:
        assert archive.testzip() is None
        assert "SHA256SUMS" in archive.namelist()


@pytest.mark.parametrize("name", ["c51", "rainbow"])
def test_return_support_covers_direction(name):
    cfg = config(name)
    cfg["environment"]["reward"] = "average_speed"
    with pytest.raises(ValueError, match="v_max"):
        normalize(cfg)
    cfg["algorithm"]["parameters"].update(v_min=0, v_max=100)
    assert normalize(cfg)["algorithm"]["parameters"]["v_max"] == 100
    cfg["environment"]["reward"] = "queue_sum"
    with pytest.raises(ValueError, match="v_min"):
        normalize(cfg)


def test_pedestrian_pauses_are_outside_clock_mask():
    cfg = config("maskable_ppo")
    cfg["environment"]["pedestrians"] = 180
    with pytest.raises(ValueError, match="vehicle-only"):
        normalize(cfg)
