"""Exercise legacy import paths, command aliases, and model serialization."""

from base64 import b64decode
from importlib import import_module
import json
import pickle
import subprocess
import sys
from zipfile import ZipFile

import pytest


@pytest.mark.parametrize("first", ("rl_tsc", "junctionrl"))
def test_legacy_imports_share_registries_and_resources(tmp_path, first):
    # Exercise both import orders in a process with no preloaded project modules.
    source = """
from importlib import import_module
from importlib.resources import files
import sys

first = sys.argv[1]
second = 'junctionrl' if first == 'rl_tsc' else 'rl_tsc'
for child in ('', '.demand', '.experiments.algorithms', '.simulators'):
    old = import_module(first + child)
    new = import_module(second + child)
    assert old is new
    assert old.__spec__.name == 'junctionrl' + child

legacy = import_module('rl_tsc.experiments.algorithms')
current = import_module('junctionrl.experiments.algorithms')
assert legacy.REGISTRY is current.REGISTRY
assert legacy.capabilities() == current.capabilities()
assert files('rl_tsc').joinpath('data', 'single_cross.net.xml').is_file()
assert not {'torch', 'gymnasium', 'libsumo'}.intersection(sys.modules)
"""
    subprocess.run([sys.executable, "-c", source, first], cwd=tmp_path, check=True)
    playback = subprocess.run([sys.executable, "-m", "rl_tsc.watch", "--help"], cwd=tmp_path,
                              text=True, capture_output=True, check=True)
    assert "--checkpoint" in playback.stdout


def test_legacy_batch_registry():
    pytest.importorskip("torch")
    from junctionrl import batch_learning
    from rl_tsc import batch_learning as legacy

    assert legacy is batch_learning
    assert legacy.METHODS is batch_learning.METHODS


def test_model_with_legacy_feature_policy_and_replay_classes(tmp_path, monkeypatch):
    gym = pytest.importorskip("gymnasium")
    pytest.importorskip("stable_baselines3")
    import numpy as np

    from junctionrl.experiments.features import TrafficFeatures
    from junctionrl.online import PriorityBuffer, Rainbow, TrafficPolicy

    class SmallEnv(gym.Env):
        observation_space = gym.spaces.Box(0, np.array([80, 80, 80, 80, 1, 1], dtype=np.float32))
        action_space = gym.spaces.Discrete(2)

    model = Rainbow("MlpPolicy", SmallEnv(), buffer_size=8, n_steps=2, device="cpu", seed=7,
                    policy_kwargs={"features_extractor_class": TrafficFeatures,
                                   "features_extractor_kwargs": {"kind": "single_cross"}})
    observation = np.array([4, 3, 2, 1, 0, 1], dtype=np.float32)
    expected, _ = model.predict(observation, deterministic=True)
    model.replay_buffer.add(observation, observation, np.array([0]), np.array([-10.]), np.array([False]), [{}])
    archive = tmp_path / "old.zip"
    replay = tmp_path / "old.pkl"
    with monkeypatch.context() as patch:
        for cls, module in ((TrafficFeatures, "rl_tsc.experiments.features"),
                            (TrafficPolicy, "rl_tsc.online"), (PriorityBuffer, "rl_tsc.online")):
            assert getattr(import_module(module), cls.__name__) is cls
            patch.setattr(cls, "__module__", module)
        model.save(archive)
        model.save_replay_buffer(replay)

    with ZipFile(archive) as saved:
        fields = json.loads(saved.read("data"))
        assert b"rl_tsc.experiments.features" in b64decode(fields["policy_kwargs"][":serialized:"])
        assert b"rl_tsc.online" in b64decode(fields["policy_class"][":serialized:"])
    assert b"rl_tsc.online" in replay.read_bytes()
    assert pickle.loads(b"crl_tsc.experiments.features\nTrafficFeatures\n.") is TrafficFeatures

    restored = Rainbow.load(archive, device="cpu")
    restored.load_replay_buffer(replay)
    assert type(restored.policy) is TrafficPolicy
    assert type(restored.q_net.features_extractor) is TrafficFeatures
    assert type(restored.replay_buffer) is PriorityBuffer
    assert restored.replay_buffer.size() == 1
    assert restored.predict(observation, deterministic=True)[0] == expected
    canonical = tmp_path / "new.zip"
    restored.save(canonical)
    with ZipFile(canonical) as saved:
        fields = json.loads(saved.read("data"))
        assert b"junctionrl.experiments.features" in b64decode(fields["policy_kwargs"][":serialized:"])
    assert Rainbow.load(canonical, device="cpu").predict(observation, deterministic=True)[0] == expected
