"""Check input meaning and validation/test isolation with small software fixtures."""

from pathlib import Path

import pytest

from junctionrl.experiments.config import normalize
from junctionrl.experiments.storage import read_json


def test_policy_input_layouts():
    torch = pytest.importorskip("torch")
    gym = pytest.importorskip("gymnasium")
    pytest.importorskip("stable_baselines3")
    import numpy as np
    from junctionrl.experiments.features import TrafficFeatures, model_parameters

    def encode(kind, values, high):
        space = gym.spaces.Box(0, np.asarray(high, dtype=np.float32))
        raw = torch.tensor([values], dtype=torch.float32)
        result = TrafficFeatures(space, kind=kind)(raw)
        assert raw[0].tolist() == values
        assert torch.all((result >= 0) & (result <= 1))
        return result[0].tolist()

    assert encode("junction", [0, 5, 20, 2, 45, 3, 1, .5],
                  [90, 90, 90, 2, 90, 6, 2, 1]) == pytest.approx([0, .5, .8, 0, 0, 1, 1, .5, 0, 1, 0, .5])
    assert encode("single_cross", [0, 5, 20, 0, 1, .5], [90]*4+[1, 1]) == pytest.approx([0, .5, .8, 0, 1, .5])
    assert encode("corridor", [5]*8+[1, 9, 0, 1, 1], [99]*8+[1, 45, 3, 2, 1]) == pytest.approx(
        [.5]*8+[1, .2, 0, .5, 1])
    with pytest.raises(ValueError, match="stage bounds"):
        encode("junction", [0]*6, [90, 2, 45, 6, 3, 1])
    with pytest.raises(ValueError, match="corridor inputs"):
        encode("corridor", [0]*12, [1]*12)
    with pytest.raises(IndexError):
        encode("junction", [0, -1, 0, 0, 0, 1], [90, 2, 45, 6, 2, 1])
    assert model_parameters({"algorithm": {"parameters": {}}}) == {}
    assert model_parameters({"algorithm": {"inputs": "raw", "parameters": {}}}) == {}


def test_checkpoint_validation(tmp_path, monkeypatch):
    pytest.importorskip("libsumo")
    pytest.importorskip("stable_baselines3")
    pytest.importorskip("yaml")
    monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")
    from junctionrl.experiments import dashboard, runner, reporting
    from junctionrl.experiments.config import load_config
    from junctionrl.experiments.features import TrafficFeatures
    from junctionrl.experiments.storage import latest_checkpoint

    config = load_config(Path(__file__).resolve().parents[1] / "examples/configs/recorded-junction.yaml")
    assert config["algorithm"]["inputs"] == "traffic_v1"
    run = tmp_path / "inputs"
    runner.train(run, config)
    checkpoint, state = latest_checkpoint(run / "policies/15")
    model = runner.ALGORITHMS["ppo"].load(checkpoint / "model.zip")
    assert isinstance(model.policy.features_extractor, TrafficFeatures)
    assert state["checkpoint_payload_bytes"] > 0 and state["training_elapsed_s"] > 0
    assert runner.validate_checkpoints(run)["measurements"] == 4
    assert not (run / "evaluation.json").exists()
    runner.evaluate(run)
    p = next(dashboard.read_run(run))
    assert {x["traffic_seed"] for x in p["checkpoints"]} == {40}
    assert {x["completed_episodes"] for x in p["checkpoints"]} == {1, 2, 3, 4}
    assert p["checkpoints"][-1]["metrics"] == read_json(run / "validation.json")["pairs"][0]["policies"]["15"]
    assert p["evaluation"]["traffic_seed"] == [50, 51]
    report = reporting.report(run)
    assert "Checkpoint" in (run / "summary.md").read_text(encoding="utf8")
    if report["figures"]:
        assert "Seed 15" in (run / "training-return.svg").read_text(encoding="utf8")
    config["algorithm"]["inputs"] = "unknown"
    with pytest.raises(ValueError, match="algorithm.inputs"):
        normalize(config)
