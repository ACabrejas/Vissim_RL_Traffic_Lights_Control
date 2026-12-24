"""Offline public API, CLI, and runner contract. No real scheduler or SUMO calls."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from junctionrl.deployment import build_plan, main
from junctionrl.experiments.config import load_config, normalize
from junctionrl.sweep import _plan


def training(interval=6):
    return {
        "environment": {"kind": "junction", "scenario": "protected_cross", "duration_s": 108,
                        "decision_s": interval, "demand": "arterial", "reward": "queue_sum"},
        "algorithm": {"name": "ppo", "parameters": {"n_steps": 6, "batch_size": 6}},
        "training": {"episodes": 6, "checkpoint_every_episodes": 2,
                     "policy_seeds": [11, 12, 13], "traffic_seeds": list(range(101, 107))},
        "validation": {"traffic_seeds": [23]},
        "evaluation": {"traffic_seeds": [24, 25]},
    }


def sweep():
    return {"root": "/private/local-folder", "seed": 1234, "tasks": [
        {"id": label, "kind": "collect",
         "settings": {"scenario": "protected_cross", "duration": 12, "episodes": 1}}
        for label in ("a", "b")
    ]}


def write_bundle(files, directory):
    for name, text in files.items():
        assert Path(name).name == name and "\r" not in text
        (directory / name).write_bytes(text.encode())


@pytest.mark.parametrize("target", ["batch", "slurm"])
@pytest.mark.parametrize("interval", [6, 9])
def test_matched_export(tmp_path, target, interval):
    pytest.importorskip("yaml")
    config = training(interval)
    files = build_plan(config, target=target)
    assert files == build_plan(deepcopy(config), target=target)
    assert config == training(interval)
    write_bundle(files, tmp_path)
    plan = json.loads(files["plan.json"])
    assert plan["junctionrl_version"] == version("junctionrl")
    assert plan["resolved"] == normalize(config) == load_config(tmp_path / "config.yaml")
    assert plan["input_sha256"] == sha256(files["config.yaml"].encode()).hexdigest()
    assert plan["required_extra"] == "experiment"
    assert "train validate-checkpoints evaluate report" in files["run.sh"]
    assert ("job.json" if target == "batch" else "job.sbatch") in files


def test_sweep_preserves_core_allocation(tmp_path):
    cfg = sweep()
    files = build_plan(cfg, target="batch", workers=2)
    assert cfg == sweep()
    assert "local-folder" not in str(files)
    assert json.loads(files["sweep.json"])["root"] == "results"
    assert json.loads(files["plan.json"])["resolved"] == _plan(cfg)
    assert "--workers 2" in files["run.sh"]
    source = tmp_path / "study.json"
    source.write_text(json.dumps(cfg))
    out = tmp_path / "review"
    args = ["--config", str(source), "--out", str(out), "--target", "batch", "--workers", "2"]
    main(args)
    assert {f.name: f.read_bytes().decode() for f in out.iterdir()} == files
    with pytest.raises(SystemExit, match="2"):
        main(args)


def test_training_sweep_linkage():
    cfg = training()
    del cfg["training"]["policy_seeds"]
    for phase in ("training", "evaluation", "validation"):
        del cfg[phase]["traffic_seeds"]
    study = sweep()
    study["tasks"] = [
        dict(kind="train", id="t", config=cfg,
             seed_counts=dict(policies=2, training=6, validation=1, evaluation=2)),
        dict(kind="evaluate", id="e", train_task="t"),
    ]
    plan = json.loads(build_plan(study, target="slurm")["plan.json"])
    assert plan["resolved"] == _plan(study)


def test_invalid_inputs():
    for kwargs in ({"target": "other"}, {"target": "batch", "workers": True},
                   {"target": "batch", "workers": 2}):
        with pytest.raises(ValueError):
            build_plan(training(), **kwargs)
    bad = training()
    bad["evaluation"]["traffic_seeds"] = [23]
    with pytest.raises(ValueError):
        build_plan(bad, target="batch")
    for settings in ({"episodes": 10**9}, {"scenario": "bogus"}, {"profile": "bogus"},
                     {"composition": "bogus"}, {"pedestrians": -1}, {"reward": "bogus"}):
        bad = sweep()
        bad["tasks"][0]["settings"].update(settings)
        with pytest.raises(ValueError):
            build_plan(bad, target="slurm")


@pytest.mark.parametrize("kind", ["yaml", "json"])
def test_runtime_checks_without_execution(tmp_path, kind):
    if kind == "yaml":
        pytest.importorskip("yaml")
    files = build_plan(training() if kind == "yaml" else sweep(), target="batch")
    write_bundle(files, tmp_path)
    preflight = files["run.sh"].split("<<'PY'\n")[1].split("\nPY\n")[0]

    def check():
        return subprocess.run([sys.executable, "-c", preflight], cwd=tmp_path, capture_output=True,
                              text=True, timeout=30)

    # A source-only checkout may not be installed in the subprocess.
    import junctionrl
    env_path = str(Path(junctionrl.__file__).resolve().parent.parent)
    preflight = f"import sys; sys.path.insert(0, {env_path!r})\n" + preflight
    result = check()
    assert result.returncode == 0, result.stderr
    (tmp_path / "results").mkdir()
    assert "fresh directory" in check().stderr
    name = json.loads(files["plan.json"])["input"]
    (tmp_path / name).write_text("{}")
    assert "Invalid deployment input" in check().stderr
    assert not (tmp_path / "results" / "manifest.json").exists()


@pytest.mark.skipif(not shutil.which("sh"), reason="requires sh")
@pytest.mark.parametrize("fail_on, expected", [("evaluate", 19), ("none", 0)])
def test_command_order_and_failure(tmp_path, fail_on, expected):
    pytest.importorskip("yaml")
    script = build_plan(training(), target="batch")["run.sh"]
    # Substitute a shell function for the interpreter. The preflight is tested separately.
    fake = """fakepython() {
    if [ "$2" = "-" ]; then return 0; fi
    echo "$4" >>invoked
    if [ "$4" = FAIL_ON ]; then return 19; fi
    return 0
}
""".replace("FAIL_ON", fail_on)
    proc = subprocess.run([shutil.which("sh"), "-s", "fakepython"], input=fake + script,
                          cwd=tmp_path, capture_output=True, text=True, timeout=15)
    assert proc.returncode == expected, proc.stderr
    assert (tmp_path / "invoked").read_text().splitlines() == (
        ["train", "validate-checkpoints", "evaluate"] + ([] if expected else ["report"]))
