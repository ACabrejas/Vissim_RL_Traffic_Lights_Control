"""Adversarial checks for matched traffic, checkpoint recovery and terminal handling."""

from pathlib import Path

import pytest

from junctionrl.experiments.storage import (
    latest_checkpoint, read_json, retained_checkpoints, validate_measurements, write_json,
)


def test_counts_alone_cannot_certify_route_identity():
    config = {"training": {"policy_seeds": [5]}, "evaluation": {"traffic_seeds": [41]}}
    policy = {"scheduled": 7}
    fixed, queue = policy.copy(), policy.copy()
    pair = dict(traffic_seed=41, policies={"5": policy}, baselines={"fixed": fixed, "queue": queue})
    result = dict(phase="evaluation", checkpoints={"5": "final"}, pairs=[pair])
    assert not validate_measurements(config, "evaluation", result)
    for row in (policy, fixed, queue):
        row["routes_sha256"] = "a" * 64
    assert validate_measurements(config, "evaluation", result)
    fixed["routes_sha256"] = "b" * 64
    with pytest.raises(ValueError, match="scheduled demand"):
        validate_measurements(config, "evaluation", result)
    del pair["baselines"]["fixed"]
    with pytest.raises(ValueError, match="coverage"):
        validate_measurements(config, "evaluation", result)
    result["pairs"] = []
    with pytest.raises(ValueError, match="coverage"):
        validate_measurements(config, "evaluation", result)


@pytest.mark.parametrize("truncated", [True, False])
def test_early_termination_and_truncation_never_enter_training_or_evaluation(truncated):
    gym = pytest.importorskip("gymnasium")
    pytest.importorskip("stable_baselines3")
    from junctionrl.experiments.runner import SeededEpisodes
    from junctionrl.experiments.traffic import _evaluate_episode

    class Early(gym.Env):
        duration = 6

        def reset(self, *, seed=None, options=None):
            return 0, options

        def step(self, action):
            return 0, 1., not truncated, truncated, {"sim_time_s": 3, "traffic_metrics": {}}

    training = SeededEpisodes(Early(), [11], 0, 6)
    training.reset()
    with pytest.raises(RuntimeError, match="horizon"):
        training.step(0)
    assert training.completed == 0
    with pytest.raises(RuntimeError, match="horizon"):
        _evaluate_episode(Early(), 11, lambda observation: 0)


def test_recovery_ignores_unpublished_model_and_rebuilds_partial_validation(tmp_path, monkeypatch):
    pytest.importorskip("yaml")
    pytest.importorskip("libsumo")
    pytest.importorskip("stable_baselines3")
    import torch
    from junctionrl.dataset import Dataset
    from junctionrl.experiments import runner, storage
    from junctionrl.experiments.config import load_config

    monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")
    config = load_config(Path(__file__).resolve().parents[1] / "examples/configs/recorded-junction.yaml")
    run = tmp_path / "run"
    policy = run / "policies" / "15"
    features = []

    def interrupt_before_commit(path, payload):
        if path == policy / "latest.json" and path.exists():
            raise KeyboardInterrupt
        write_json(path, payload)

    def capture_features(directory, algorithm, model, state):
        observation = torch.zeros((1, *model.observation_space.shape), device=model.device)
        observation[0, 0] = 5
        observation[0, -5:] = torch.tensor([0, 6, 3, 1, .5], device=model.device)
        features.append((observation, model.policy.extract_features(observation).detach()))
        storage.save_checkpoint(directory, algorithm, model, state)

    monkeypatch.setattr(runner, "save_checkpoint", capture_features)
    with monkeypatch.context() as crash:
        crash.setattr(storage, "write_json", interrupt_before_commit)
        with pytest.raises(KeyboardInterrupt):
            runner.train(run, config)
    orphan, = (policy / "checkpoints").glob("episode-000002-*")
    runner.resume(run)
    final, state = latest_checkpoint(policy)
    assert [episode["traffic_seed"] for episode in state["episodes"]] == [30, 31, 32, 33]
    assert Dataset(policy / "experience").validate()["transitions"] == 32
    assert runner.validate_checkpoints(run)["measurements"] == 4
    measurements = read_json(run / "checkpoint-validation.json")["pairs"]
    assert [row["completed_episodes"] for row in measurements] == [1, 2, 3, 4]
    assert orphan.name not in {row["checkpoint"] for row in measurements}
    observation, encoded = features[-1]
    model = runner.ALGORITHMS["ppo"].load(final / "model.zip", device="cpu")
    assert encoded[0, 0].item() == .5 and observation[0, 0].item() == 5
    torch.testing.assert_close(model.policy.extract_features(observation.cpu()), encoded.cpu())
    original = read_json(run / "validation.json")
    write_json(run / "validation.json", {**original, "pairs": []})
    runner.resume(run)
    assert read_json(run / "validation.json")["pairs"] == original["pairs"]
    assert latest_checkpoint(policy)[0] == final
    assert not (run / "evaluation.json").exists()


def test_legacy_prefix_with_indistinguishable_models_requires_review(tmp_path):
    final = tmp_path / "checkpoints" / "episode-000002-final"
    write_json(tmp_path / "latest.json", {"checkpoint": final.name})
    write_json(final / "state.json", dict(completed_episodes=2, episodes=[1, 2], decisions=4))
    for suffix in ("first", "second"):
        path = final.parent / f"episode-000001-{suffix}"
        write_json(path / "state.json", dict(completed_episodes=1, episodes=[1], decisions=2))
    with pytest.raises(ValueError, match="Ambiguous legacy"):
        list(retained_checkpoints(final))


def test_missing_published_checkpoint_cannot_reduce_validation_coverage(tmp_path):
    final = tmp_path / "checkpoints" / "episode-000002-final"
    write_json(tmp_path / "latest.json", {
        "checkpoint": final.name, "history": ["episode-000001-missing", final.name],
    })
    write_json(final / "state.json", dict(completed_episodes=2, episodes=[1, 2], decisions=4))
    with pytest.raises(ValueError, match="Missing or unordered"):
        list(retained_checkpoints(final))
