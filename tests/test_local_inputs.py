import os

import pytest

from junctionrl.experiments.config import normalize
from junctionrl.experiments.storage import latest_checkpoint, write_json


@pytest.fixture
def config():
    return {
        "environment": {"kind": "single_cross", "scenario": "single_cross", "duration_s": 9},
        "algorithm": {"name": "dqn"},
        "training": {
            "episodes": 3, "policy_seeds": [42, 7, 18], "traffic_seeds": [113, 102, 108],
            "checkpoint_every_episodes": 1,
        },
        "validation": {"traffic_seeds": [219, 205]},
        "evaluation": {"traffic_seeds": [313, 301, 310]},
    }


def test_explicit_seed_lists_preserve_order(config):
    result = normalize(config)
    assert result["training"]["policy_seeds"] == [42, 7, 18]
    assert result["training"]["traffic_seeds"] == [113, 102, 108]
    assert result["validation"]["traffic_seeds"] == [219, 205]
    assert result["evaluation"]["traffic_seeds"] == [313, 301, 310]


def test_compact_seed_range_expands_in_order(config):
    config["training"]["traffic_seeds"] = {"start": 101, "count": 3}
    assert normalize(config)["training"]["traffic_seeds"] == [101, 102, 103]


@pytest.mark.parametrize("phase", ["training", "validation", "evaluation"])
def test_compact_seed_range_rejects_large_count(config, phase):
    config[phase]["traffic_seeds"] = {"start": 101, "count": 1_000_001}
    with pytest.raises(ValueError, match=rf"{phase}\.traffic_seeds\.count must be at most 1,000,000"):
        normalize(config)


def test_latest_checkpoint_accepts_existing_checkpoint(tmp_path):
    assert latest_checkpoint(tmp_path) == (None, None)
    checkpoint = tmp_path / "checkpoints" / "episode-000005-0a1b2c3d4e"
    state = {"completed_episodes": 5}
    write_json(checkpoint / "state.json", state)
    write_json(tmp_path / "latest.json", {"checkpoint": checkpoint.name})
    assert latest_checkpoint(tmp_path) == (checkpoint, state)


@pytest.mark.parametrize("name", ["", ".", "..", "../other", "nested/child", r"nested\child", r"C:child", 42])
def test_latest_checkpoint_rejects_non_child_names(tmp_path, name):
    write_json(tmp_path / "latest.json", {"checkpoint": name})
    with pytest.raises(ValueError, match="Invalid checkpoint name"):
        latest_checkpoint(tmp_path)


def test_latest_checkpoint_rejects_absolute_path(tmp_path):
    checkpoint = tmp_path / "elsewhere"
    write_json(checkpoint / "state.json", {"completed_episodes": 5})
    write_json(tmp_path / "latest.json", {"checkpoint": str(checkpoint)})
    with pytest.raises(ValueError, match="Invalid checkpoint name"):
        latest_checkpoint(tmp_path)


def test_latest_checkpoint_rejects_link_outside_checkpoints(tmp_path):
    target = tmp_path / "elsewhere"
    write_json(target / "state.json", {"completed_episodes": 5})
    checkpoints = tmp_path / "checkpoints"
    checkpoints.mkdir()
    link = checkpoints / "linked"
    try:
        if os.name == "nt":
            winapi = pytest.importorskip("_winapi")
            winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory links unavailable")
    write_json(tmp_path / "latest.json", {"checkpoint": "linked"})
    with pytest.raises(ValueError, match="must resolve to a direct child"):
        latest_checkpoint(tmp_path)
