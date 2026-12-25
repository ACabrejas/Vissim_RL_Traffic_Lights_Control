"""Offline Slurm recipe generation; this module never submits a job."""

from __future__ import annotations

from .resources import (SLURM_MEMORY_MIB_PER_WORKER, WALL_TIME_LIMIT_SECONDS,
                        guard_arguments, review_resources)


def slurm_files(workers: int, filename: str, *, resources=None) -> dict[str, str]:
    """Return a manual, single-allocation CPU recipe for an exported plan.

    The operator supplies a durable working directory through ``sbatch --chdir``
    and an absolute Linux virtualenv directory as the script's only argument.
    ``run.sh`` accepts that virtualenv's Python executable as its only argument.
    """
    if type(workers) is not int or not 1 <= workers <= 8:
        raise ValueError("workers must be an integer from 1 to 8")
    if filename not in ("config.yaml", "sweep.json"):
        raise ValueError("filename must be config.yaml or sweep.json")
    if filename == "config.yaml" and workers != 1:
        raise ValueError("a training variant requires workers=1")

    if resources is None:
        resources = review_resources("slurm", workers)
    minutes, seconds = divmod(WALL_TIME_LIMIT_SECONDS, 60)
    hours, minutes = divmod(minutes, 60)
    script = f'''#!/bin/bash -p
#SBATCH --job-name=junctionrl
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task={workers}
#SBATCH --mem={SLURM_MEMORY_MIB_PER_WORKER * workers // 1024}G
#SBATCH --time={hours:02d}:{minutes:02d}:{seconds:02d}
#SBATCH --no-requeue
#SBATCH --output=slurm-%j.out
#SBATCH --error=slurm-%j.out
#SBATCH --open-mode=append

# Offline recipe only. Review the deployment guide before manual submission.
# Use --chdir with a new durable shared directory containing the whole bundle.
# Supply one absolute Linux venv directory argument; do not activate a venv.
# Submit from a clean environment with JUNCTIONRL_ALLOW_SLURM=1 explicitly set.
# Site account/partition/QoS must be supplied by the operator when required.
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin
unset PYTHONPATH PYTHONHOME

trap 'rc=$?; printf "junctionrl batch exit=%s job=%s\\n" "$rc" "${{SLURM_JOB_ID:-unset}}" >&2; exit "$rc"' EXIT
fail() {{ printf '%s\\n' "$*" >&2; exit 2; }}
[[ ${{JUNCTIONRL_ALLOW_SLURM:-}} == 1 ]] || fail 'Set JUNCTIONRL_ALLOW_SLURM=1 explicitly to opt in.'
[[ -n ${{SLURM_JOB_ID:-}} ]] || fail 'Run only as a Slurm batch job.'
[[ $SLURM_JOB_ID != *[!a-zA-Z0-9_-]* ]] || fail 'Invalid Slurm job identifier.'
[[ ${{SLURM_JOB_NUM_NODES:-}} == 1 && ${{SLURM_NTASKS:-}} == 1 && ${{SLURM_CPUS_PER_TASK:-}} == {workers} ]] || fail 'Expected one node, one task and {workers} CPUs per task.'
[[ $# == 1 ]] || fail 'Pass the absolute path of an installed Linux venv as the only argument.'
[[ $1 == /* && -x $1/bin/python ]] || fail 'Pass the absolute path of an installed Linux venv as the only argument.'
venv=$1
[[ -f plan.json && ! -L plan.json ]] || fail 'The working directory must contain its own plan.json.'
[[ -f {filename} && ! -L {filename} ]] || fail 'The working directory must contain its own {filename}.'
[[ -f run.sh && ! -L run.sh ]] || fail 'The working directory must contain its own run.sh.'
[[ ! -e results && ! -L results ]] || fail 'Use a fresh run directory without results.'
guard() {{
  /usr/bin/env -i PATH="$venv/bin:/usr/bin:/bin" "$venv/bin/python" {guard_arguments(resources)} \
    --volume "$PWD" --measure "slurm-$SLURM_JOB_ID.out" \
    --measure job.sbatch --measure plan.json --measure {filename} --measure run.sh "$@"
}}
guard

# Atomic claim prevents duplicate execution and site-forced requeue.
(set -o noclobber; : > .junctionrl-slurm-claimed) || fail 'Run directory already claimed; inspect prior run and use a fresh directory.'
temp=$(mktemp -d "$PWD/.junctionrl-temp.XXXXXX")
trap 'rc=$?; rmdir "$temp" 2>/dev/null || :; printf "junctionrl batch exit=%s job=%s\\n" "$rc" "$SLURM_JOB_ID" >&2; exit "$rc"' EXIT

# run.sh verifies the manifest and inputs and refuses an existing results path.
# The compute process receives no ambient credentials or shell initialization.
guard --measure results --measure "$temp" -- \
  /usr/bin/env -i PATH="$venv/bin:/usr/bin:/bin" TMPDIR="$temp" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONUNBUFFERED=1 /bin/sh run.sh "$venv/bin/python"
'''
    return {"job.sbatch": script}
