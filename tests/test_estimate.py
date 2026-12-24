from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from junctionrl.estimate import GB, main, project


def test_projection_includes_existing_temporary_and_shard_bytes():
    result = project(
        episodes=10_000, seconds_per_episode=0.2, bytes_per_episode=18_000,
        workers=2, worker_efficiency=0.7, existing_bytes=31 * GB, temporary_margin_bytes=2 * GB,
        fixed_dataset_bytes_per_worker=1200,
    )
    assert result.projected_dataset_bytes == 180_002_400
    assert result.projected_total_bytes == 33_180_002_400
    assert result.speedup == pytest.approx(1.4)
    assert result.wall_seconds == pytest.approx(2000 / 1.4)
    assert result.maximum_episodes_under_limit == (67 * GB - 2400) // 18_000
    assert result.fits


def test_projection_caps_workers_and_reports_when_budget_runs_out():
    result = project(
        episodes=2, seconds_per_episode=1, bytes_per_episode=700,
        workers=6, worker_efficiency=0.4, global_limit_bytes=1000,
        fixed_dataset_bytes_per_worker=100, existing_bytes=100,
    )
    assert result.workers == 2
    assert result.maximum_episodes_under_limit == 1
    assert not result.fits
    with pytest.raises(ValueError, match="100 GB"):
        project(episodes=1, seconds_per_episode=1, bytes_per_episode=1, global_limit_bytes=101 * GB)


def test_projection_cli_reads_profile_and_observed_workers(tmp_path, capsys):
    path = tmp_path / "report.json"
    path.write_text(json.dumps({
        "seed": 1021, "duration_s": 300,
        "scenarios": {"protected_cross": {"research": {
            "episodes": 10, "wall_seconds": 4, "max_episode_bytes": 1000,
            "fixed_dataset_bytes": 500,
        }}},
        "parallel": {"scenario": "protected_cross", "profile": "research", "workers": 2,
                     "serial_wall_s": 5, "parallel_wall_s": 4},
    }), encoding="utf-8")
    args = ["--report", str(path), "--scenario", "protected_cross", "--existing-gb", "30.2"]
    main([*args, "--workers", "2", "--temporary-gb", "2"])
    result = json.loads(capsys.readouterr().out)
    assert result["episodes"] == 10_000
    assert result["duration_s"] == 300
    assert result["speedup"] == 1.25
    assert result["wall_seconds"] == 3200
    assert result["existing_bytes"] == 30_200_000_000
    with pytest.raises(SystemExit, match="2"):
        main([*args, "--workers", "4"])
    assert "worker count outside the local benchmark" in capsys.readouterr().err


@pytest.mark.skipif(
    os.name != "nt" or os.environ.get("RL_TSC_BACKEND", "libsumo") != "libsumo"
    or find_spec("libsumo") is None or find_spec("gymnasium") is None,
    reason="Worker measurement uses local Windows libsumo.",
)
def test_worker_schedules_produce_identical_episode_shards(tmp_path):
    script = Path(__file__).resolve().parents[1] / "examples" / "profile_collection.py"
    output = tmp_path / "profile.json"
    subprocess.run(
        [sys.executable, str(script), "--duration", "91", "--episodes", "2", "--output", str(output)],
        capture_output=True, text=True, check=True, timeout=60,
    )
    result = json.loads(output.read_text(encoding="utf-8"))
    workers = result["parallel"]
    assert workers["identical_episode_shards"] is True
    assert workers["active_worker_processes"] == 2
    assert workers["parallel_bytes"] == workers["serial_bytes"] > 0
    assert result["reconstruction"]["branch_dataset"]["simulated_seconds"] == 29
