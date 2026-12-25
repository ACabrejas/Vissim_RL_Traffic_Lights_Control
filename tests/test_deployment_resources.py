"""Provider-free scheduler resource and actual-volume tests."""

import json
import shlex
from types import SimpleNamespace
import subprocess
import sys

import pytest

from junctionrl.deployment import build_plan
from junctionrl.deployment import _storage_guard as guard
from junctionrl.deployment.resources import guard_arguments, review_resources
from junctionrl.estimate import MAX_GLOBAL_BYTES


def sweep():
    return {
        "root": "unused",
        "seed": 4,
        "tasks": [{"id": "first", "kind": "collect",
                   "settings": {"scenario": "protected_cross", "duration": 12, "episodes": 1}}],
    }


@pytest.mark.parametrize("target, memory", [("batch", 6144), ("slurm", 8192)])
def test_review_matches_the_recipe_and_preserves_unknowns(target, memory):
    files = build_plan(sweep(), target=target, workers=2)
    resources = json.loads(files["plan.json"])["resources"]
    assert resources["wall_time_limit_seconds"] == 900
    assert resources["allocation"]["cpus"] == 2
    assert resources["allocation"]["memory_mib"] == memory
    assert resources["estimated_wall_seconds"] is None
    assert resources["estimated_output_bytes"] is None
    assert resources["max_job_storage_bytes"] == MAX_GLOBAL_BYTES
    assert any("Wall time is unknown" in warning for warning in resources["warnings"])
    if target == "batch":
        command = json.loads(files["job.json"])["taskGroups"][0]["taskSpec"]
        assert command["maxRunDuration"] == "900s"
        assert command["computeResource"]["memoryMib"] == memory
    else:
        assert "#SBATCH --time=00:15:00" in files["job.sbatch"]
        assert "#SBATCH --mem=8G" in files["job.sbatch"]


def test_operator_evidence_warns_without_changing_the_scheduler_limit():
    baseline = build_plan(sweep(), target="batch")
    files = build_plan(sweep(), target="batch", estimated_wall_seconds=1000,
                       estimated_output_bytes=MAX_GLOBAL_BYTES + 1, minimum_free_bytes=123)
    plan = json.loads(files["plan.json"])
    assert plan["resolved"] == json.loads(baseline["plan.json"])["resolved"]
    resources = plan["resources"]
    assert resources["estimated_wall_seconds"] == 1000
    assert resources["estimated_output_bytes"] == MAX_GLOBAL_BYTES + 1
    assert resources["wall_time_limit_seconds"] == 900
    assert any("reaches or exceeds the 900-second" in warning for warning in resources["warnings"])
    assert any("reaches or exceeds the 100 GB" in warning for warning in resources["warnings"])
    assert "--reserve 123" in files["job.json"]


@pytest.mark.parametrize("options", [
    {"estimated_wall_seconds": float("nan")},
    {"estimated_wall_seconds": True},
    {"estimated_output_bytes": -1},
    {"minimum_free_bytes": -1},
])
def test_invalid_resource_estimates(options):
    with pytest.raises(ValueError):
        build_plan(sweep(), target="batch", **options)


def test_batch_archive_copy_requires_both_volumes_and_coexistence(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    payload = scratch / "payload"
    payload.write_bytes(b"x" * 100)
    local_archive = scratch / "archive"
    local_archive.write_bytes(b"x" * 50)
    mounted = tmp_path / "mounted"
    mounted.mkdir()
    remote_archive = mounted / "archive"
    remote_archive.write_bytes(b"x" * 20)
    available = {scratch: 70, mounted: 39}
    monkeypatch.setattr(guard.shutil, "disk_usage", lambda path: SimpleNamespace(free=available[path]))
    volumes = [(scratch, False), (mounted, True)]

    with pytest.raises(ValueError, match="ceiling"):
        guard.check(volumes, [scratch], 10, 199, copy=(local_archive, remote_archive))
    with pytest.raises(ValueError, match="39 bytes free, 40 bytes required"):
        guard.check(volumes, [scratch], 10, 200, copy=(local_archive, remote_archive))
    available[mounted] = 40
    guard.check(volumes, [scratch], 10, 200, copy=(local_archive, remote_archive))
    available[scratch] = 9
    with pytest.raises(ValueError, match="9 bytes free, 10 bytes required"):
        guard.check(volumes, [scratch], 10, 200, copy=(local_archive, remote_archive))


def test_launch_checks_exact_staged_inputs_on_scratch(tmp_path, monkeypatch):
    staged = tmp_path / "plan.json"
    staged.write_bytes(b"x" * 91)
    monkeypatch.setattr(guard.shutil, "disk_usage", lambda path: SimpleNamespace(free=100))
    with pytest.raises(ValueError, match="101 bytes required"):
        guard.check([(tmp_path, True)], [], 10, 200, staged=[staged])


def test_watchdog_probes_while_command_is_running(monkeypatch):
    killed = []
    checked = []

    class Process:
        pid = 123

        def __init__(self):
            self.stopped = False

        def wait(self, timeout):
            if timeout == 1:
                raise subprocess.TimeoutExpired("fixture", timeout)
            self.stopped = True
            return 0

        def poll(self):
            return 0 if self.stopped else None

    monkeypatch.setattr(guard.subprocess, "Popen", lambda *args, **kwargs: Process())
    monkeypatch.setattr(guard.os, "killpg", lambda *args: killed.append(args), raising=False)

    def verify():
        checked.append(True)
        if len(checked) > 1:
            raise ValueError("simulated low space")

    with pytest.raises(ValueError, match="simulated low space"):
        guard.run(["fixture"], verify)
    assert killed == [(123, guard.signal.SIGTERM)]


def test_embedded_guard_rejects_low_space_before_launch(tmp_path):
    # Use a tiny fixture and a synthetic free-space observation, leaving the disk untouched.
    opts = shlex.split(guard_arguments(review_resources("slurm", 1, minimum_free_bytes=12)))
    opts[2] = ("import shutil\n"
               "from collections import namedtuple\n"
               "shutil.disk_usage = lambda path: namedtuple('Disk', 'free')(11)\n" + opts[2])
    marker = tmp_path / "started"
    result = subprocess.run(
        [sys.executable, *opts, "--volume", str(tmp_path), "--",
         sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"],
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 74, result.stderr
    assert "11 bytes free, 12 bytes required" in result.stderr
    assert not marker.exists()


def test_embedded_guard_counts_temporary_and_log_files_without_recordings(tmp_path):
    resources = review_resources("slurm", 1, minimum_free_bytes=0)
    opts = shlex.split(guard_arguments(resources))
    opts[-1] = "10"  # Test the production guard against a small synthetic ceiling.
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    log = tmp_path / "slurm-fixture.out"
    log.write_bytes(b"x" * 7)
    child = "from pathlib import Path; Path('temporary/checkpoint.tmp').write_bytes(b'1234')"
    result = subprocess.run(
        [sys.executable, *opts, "--volume", str(tmp_path), "--measure", str(log),
         "--measure", str(temporary), "--", sys.executable, "-c", child],
        cwd=tmp_path, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 74, result.stderr
    assert "needs 11 bytes" in result.stderr
    assert (temporary / "checkpoint.tmp").exists()
