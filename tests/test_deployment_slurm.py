"""Offline tests: generation and local shell execution only; never sbatch."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest

from junctionrl.deployment.slurm import slurm_files


@pytest.mark.parametrize("workers", [1, 2, 8])
def test_slurm_single_allocation_and_manual_launch(workers):
    files = slurm_files(workers, "sweep.json")
    assert set(files) == {"job.sbatch"}
    script = files["job.sbatch"]
    assert script.startswith("#!/bin/bash -p\n")
    assert "\r" not in script
    assert script.endswith("\n")
    assert "#SBATCH --nodes=1\n" in script
    assert "#SBATCH --ntasks=1\n" in script
    assert f"#SBATCH --cpus-per-task={workers}\n" in script
    assert f"#SBATCH --mem={workers * 4}G\n" in script
    assert "#SBATCH --time=00:15:00\n" in script
    assert "#SBATCH --no-requeue\n" in script
    assert "JUNCTIONRL_ALLOW_SLURM" in script
    assert '/bin/sh run.sh "$venv/bin/python"' in script
    assert '/usr/bin/env -i PATH="$venv/bin:/usr/bin:/bin"' in script


@pytest.mark.parametrize("workers", [True, False, 0, 9, -1, 1.0, "1", None])
def test_slurm_rejects_invalid_worker_counts(workers):
    with pytest.raises(ValueError, match="workers"):
        slurm_files(workers, "sweep.json")


@pytest.mark.parametrize("filename", ["../config.yaml", "input.yaml", "sweep.json;id", "", None])
def test_slurm_rejects_unrecognized_input_names(filename):
    with pytest.raises(ValueError, match="filename"):
        slurm_files(1, filename)


def test_training_variant_is_single_worker():
    assert "-f config.yaml" in slurm_files(1, "config.yaml")["job.sbatch"]
    with pytest.raises(ValueError, match="variant"):
        slurm_files(2, "config.yaml")


_POSIX_BASH = shutil.which("bash") if os.name == "posix" else None


@pytest.mark.skipif(not _POSIX_BASH, reason="requires local POSIX bash; no remote execution")
def test_local_shell_isolation_claim_and_exit_status(tmp_path):
    script = tmp_path / "job.sbatch"
    script.write_text(slurm_files(2, "sweep.json")["job.sbatch"], encoding="utf-8")
    for filename in ("plan.json", "sweep.json"):
        (tmp_path / filename).write_text("{}", encoding="utf-8")
    venv = tmp_path / "venv with spaces"
    (venv / "bin").mkdir(parents=True)
    python = venv / "bin/python"
    python.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    python.chmod(0o700)
    (tmp_path / "run.sh").write_text(
        '#!/bin/sh\n[ -z "${TEST_SECRET+x}" ] || exit 90\n'
        '[ "$#" = 1 ] && [ -x "$1" ] || exit 91\nexit 17\n', encoding="utf-8"
    )
    env = dict(os.environ, JUNCTIONRL_ALLOW_SLURM="1", SLURM_JOB_ID="offline-test",
               SLURM_JOB_NUM_NODES="1", SLURM_NTASKS="1", SLURM_CPUS_PER_TASK="2",
               TEST_SECRET="must-not-reach-runner")
    args = [_POSIX_BASH, "-p", str(script), str(venv)]
    result = subprocess.run(args, cwd=tmp_path, env=env, capture_output=True, text=True)
    assert result.returncode == 17, result.stderr
    assert "batch exit=17" in result.stderr
    assert "must-not-reach-runner" not in result.stderr
    assert (tmp_path / ".junctionrl-slurm-claimed").is_file()
    repeated = subprocess.run(args, cwd=tmp_path, env=env, capture_output=True, text=True)
    assert repeated.returncode == 2
    assert "already claimed" in repeated.stderr
