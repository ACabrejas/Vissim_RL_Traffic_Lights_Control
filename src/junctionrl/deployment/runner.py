"""Generate the common POSIX entry point. Never interpolate user settings in shell."""


def runner(plan_hash, workers, sweep):
    preflight = """#!/bin/sh
set -eu
umask 077
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
py=python
if [ "$#" -eq 1 ]; then py="$1"; fi
"$py" -I - <<'PY'
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
import json

def checked(name, expected):
    path = Path(name)
    if path.is_symlink() or sha256(path.read_bytes()).hexdigest() != expected:
        raise SystemExit("Invalid deployment input: " + name)
    return path

plan = json.loads(checked("plan.json", "PLAN_HASH").read_text(encoding="utf-8"))
source = checked(plan["input"], plan["input_sha256"])
if version("junctionrl") != plan["junctionrl_version"]:
    raise SystemExit("Install the JunctionRL version recorded in plan.json.")
if plan["input"] == "config.yaml":
    from junctionrl.experiments.config import load_config
    actual = load_config(source)
else:
    from junctionrl.sweep import _plan
    actual = _plan(json.loads(source.read_text(encoding="utf-8")))
if json.dumps(actual, sort_keys=True, allow_nan=False) != json.dumps(plan["resolved"], sort_keys=True):
    raise SystemExit("Runtime configuration or allocated seeds differ from the plan.")
if Path("results").exists() or Path("results").is_symlink():
    raise SystemExit("Use a fresh directory. Preserve existing results for recovery.")
PY
""".replace("PLAN_HASH", plan_hash)
    if sweep:
        return preflight + f'exec "$py" -I -m junctionrl.sweep sweep.json --workers {workers}\n'
    return preflight + """for phase in train validate-checkpoints evaluate report; do
    echo "JunctionRL: $phase"
    if [ "$phase" = train ]; then
        "$py" -I -m junctionrl.cli train --config config.yaml --run results
    else
        "$py" -I -m junctionrl.cli "$phase" --run results
    fi
done
"""
