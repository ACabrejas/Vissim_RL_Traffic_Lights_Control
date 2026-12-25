"""Generate a single-VM Google Cloud Batch job without contacting Google Cloud."""

from hashlib import sha256
import json

from .resources import (BATCH_MEMORY_MIB_PER_WORKER, WALL_TIME_LIMIT_SECONDS,
                        batch_machine, guard_arguments, review_resources)


_MOUNT_PATH = "/mnt/disks/junctionrl"
_RUN_COMMAND = r'''set -eu
umask 077

case "${JUNCTIONRL_RUN_ID:-}" in
  ''|*[!a-z0-9-]*)
    echo 'JUNCTIONRL_RUN_ID must contain only lowercase letters, digits or hyphens.' >&2
    exit 64
    ;;
esac

run_dir="__MOUNT_PATH__/runs/$JUNCTIONRL_RUN_ID"
attempt=$(python -I -c 'import uuid; print(uuid.uuid4().hex)')
archive="$run_dir/artifacts-$attempt.tar.gz"
echo "Artifact destination: $archive"
if [ -e "$archive" ]; then
  echo "Run already has an archive: $archive" >&2
  exit 73
fi

scratch=$(mktemp -d "${TMPDIR:-/tmp}/junctionrl.XXXXXX")
mkdir "$scratch/payload" "$scratch/temp"
export TMPDIR="$scratch/temp"
cd "$scratch/payload"
printf '%s\n' "$JUNCTIONRL_RUN_ID" >attempt-id.txt

guard() {
  python __GUARD_ARGS__ --volume "$scratch" --measure "$scratch" "$@"
}
if guard --volume "$run_dir" --staged "$run_dir/run.sh" --staged "$run_dir/plan.json" \
       --staged "$run_dir/__INPUT_FILE__" >run.log 2>&1 &&
   cp "$run_dir/run.sh" "$run_dir/plan.json" "$run_dir/__INPUT_FILE__" . >>run.log 2>&1 &&
   python -I -c 'import hashlib, pathlib, sys
if hashlib.sha256(pathlib.Path("run.sh").read_bytes()).hexdigest() != "__RUN_SHA256__":
    sys.exit("Batch runner checksum mismatch")' >>run.log 2>&1 &&
   guard -- /bin/sh run.sh >>run.log 2>&1
then
  run_status=0
else
  run_status=$?
fi
printf '%s\n' "$run_status" >exit-code.txt
cat run.log

if guard -- tar -czf "$scratch/artifacts.tar.gz" . &&
   guard --copy "$scratch/artifacts.tar.gz" "$archive" -- \
       cp "$scratch/artifacts.tar.gz" "$archive"
then
  exit "$run_status"
fi

echo "Could not publish $archive" >&2
if [ "$run_status" -ne 0 ]; then
  exit "$run_status"
fi
exit 74
'''


def batch_files(workers: int, filename: str, script: str, *, resources=None) -> dict[str, str]:
    """Return the Batch recipe for the sibling configuration and run script."""
    if type(workers) is not int or not 1 <= workers <= 8:
        raise ValueError("Batch workers must be an integer from 1 through 8")
    if filename not in ("config.yaml", "sweep.json"):
        raise ValueError("Batch input must be config.yaml or sweep.json")

    if resources is None:
        resources = review_resources("batch", workers)
    run_command = _RUN_COMMAND.replace("__MOUNT_PATH__", _MOUNT_PATH).replace(
        "__INPUT_FILE__", filename
    ).replace("__RUN_SHA256__", sha256(script.encode("utf-8")).hexdigest()).replace(
        "__GUARD_ARGS__", guard_arguments(resources))
    task_spec = {
        "runnables": [
            {
                "container": {
                    "imageUri": "__IMAGE__",
                    "entrypoint": "/bin/sh",
                    "commands": ["-c", run_command],
                    "volumes": [f"{_MOUNT_PATH}:{_MOUNT_PATH}"],
                }
            }
        ],
        "computeResource": {"cpuMilli": 1000 * workers, "memoryMib": BATCH_MEMORY_MIB_PER_WORKER * workers},
        "maxRunDuration": f"{WALL_TIME_LIMIT_SECONDS}s",
        "maxRetryCount": 0,
        "environment": {
            "variables": {
                "JUNCTIONRL_RUN_ID": "__RUN_ID__",
                "PYTHONUNBUFFERED": "1",
                "OMP_NUM_THREADS": "1",
                "MKL_NUM_THREADS": "1",
                "OPENBLAS_NUM_THREADS": "1",
            }
        },
        "volumes": [
            {
                "gcs": {"remotePath": "__BUCKET__"},
                "mountPath": _MOUNT_PATH,
                "mountOptions": ["--implicit-dirs"],
            }
        ],
    }
    job = {
        "taskGroups": [{"taskCount": 1, "parallelism": 1, "taskSpec": task_spec}],
        "allocationPolicy": {
            "instances": [
                {
                    "policy": {
                        "machineType": batch_machine(workers),
                        "provisioningModel": "STANDARD",
                    }
                }
            ],
            "serviceAccount": {"email": "__SERVICE_ACCOUNT__"},
        },
        "logsPolicy": {"destination": "CLOUD_LOGGING"},
    }
    return {"job.json": json.dumps(job, indent=2) + "\n"}
