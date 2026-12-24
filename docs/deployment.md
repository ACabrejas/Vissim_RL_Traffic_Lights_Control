# Export a CPU job for Google Batch or Slurm

Start with one small experiment that works locally. JunctionRL writes a directory of text files for review. Exporting needs no provider account, upload, scheduler client or simulator process. Only a separate operator submission can allocate machines. Keep all inputs, results and credentials on approved systems.

## Prepare a bundle

Install the same JunctionRL release on both machines. The experiment extra supplies PyYAML and the CPU training dependencies. Use the advanced extra on the worker when `plan.json` lists `advanced`. Custom Python registrations must already be available to the worker. The supplied recipes assume built-in methods.

From a source checkout with the installed commands, prepare separate bundles for the two matched variants.

```sh
junctionrl-deploy --config examples/configs/matched-9s.yaml --target batch --out review-nine
junctionrl-deploy --config examples/configs/matched-6s.yaml --target slurm --out review-six
```

Use an unused output directory each time. For a local module invocation use `python -m junctionrl.deployment` with the same arguments. In the GUI, export one reviewed variant and extract its ZIP to a new directory. Both interfaces use the same Python function.

```python
from pathlib import Path
import yaml
from junctionrl.deployment import build_plan

variant = yaml.safe_load(Path("examples/configs/matched-9s.yaml").read_text(encoding="utf-8"))
files = build_plan(variant, target="slurm")
print(files["plan.json"])
```

The training route runs one variant serially with one worker. It runs train, validate-checkpoints, evaluate and report in order, with the same `results` directory. The matched examples use learner seeds 11, 12 and 13, training traffic 101 through 106, validation 23 and evaluation 24 and 25. Check these ordered lists in both plans and again in the returned manifests. A common traffic seed across variants is deliberate.

For a small collection sweep save this as `pair.json`.

```json
{
  "root": "local-example",
  "seed": 1234,
  "tasks": [
    {"id": "first", "kind": "collect", "settings": {"scenario": "protected_cross", "episodes": 1, "duration": 12}},
    {"id": "second", "kind": "collect", "settings": {"scenario": "protected_cross", "episodes": 1, "duration": 12}}
  ]
}
```

```sh
junctionrl-deploy --config pair.json --target batch --workers 2 --out review-pair
```

JSON sweeps use the core sweep planner, including its count-based seed allocation and explicit evaluation dependencies. Only the output root changes to `results`. Use 1 to 8 workers on a single machine. The exporter bounds expanded seed requests at 100,000 per bundle. Compare actual seed allocations when splitting studies. Independent sweeps must never share a writable root.

## Review before running

- Inspect `plan.json` for the package version, required extra, worker count, input digest and resolved settings. Confirm the expected tasks and resources. Keep `run.sh`, `plan.json` and the selected `config.yaml` or `sweep.json` together with unchanged UTF-8 bytes and LF endings. Regenerate the bundle for scientific changes.
- Review scripts before execution. Their SHA-256 checks detect accidental changes to the plan and input. They cannot authenticate a script from another person. Use trusted inputs and pinned software. Keep passwords, keys and tokens out of all bundle files.
- The worker checks package version, resolved settings, seeds and a fresh output path before it starts. The recipes require CPU settings. The exporter cannot verify scheduler policy, memory sufficiency, model convergence, dependencies, or all simulator-specific settings. Linux sweeps use headless TraCI. These recipes do not provide Windows-only replay or counterfactual generation.
- Both scheduler limits start at **15 minutes for the entire job**. Allow for staging and final copies. Review the actual time limit, memory, storage, image, network and logging costs, eligible credits and their expiry before submitting. A timeout or a budget alert cannot guarantee zero cost. If no extra spending is permitted and coverage is uncertain, stop after local export.

## Google Cloud Batch

Use an authorised project with billing, Batch, Compute Engine and Logging enabled. Prepare a private Cloud Storage bucket, a supported region, and a Linux x86-64 CPU image in a registry accessible from that region. The image needs the matching package, its dependencies, Python on PATH, `/bin/sh`, `cp`, `cat`, `mkdir`, `mktemp`, `tar` and gzip. The recipe overrides the image entrypoint. Choose a VM environment supporting Docker and Cloud Storage FUSE. Keep these instructions separate from personal Drive storage.

Use a dedicated VM service account. Grant Batch Agent Reporter and Logs Writer on the project, object read and write permissions scoped to the staging bucket, and Artifact Registry Reader for a private image. The operator needs job creation, permission to act as that account, and access for staging and retrieval. Check [Batch prerequisites](https://docs.cloud.google.com/batch/docs/get-started) and [storage mounts](https://docs.cloud.google.com/batch/docs/create-run-job-storage) against local policy.

The following commands illustrate **manual operations that can incur charges**. Set shell variables to approved values. Use a fresh job ID starting with a letter, using lowercase letters, digits and hyphens. Use the bare bucket name and a registry image pinned by digest. Authenticate through the site's normal Google Cloud CLI process. In the extracted directory edit only `job.json`.

| Placeholder | Replace with |
| --- | --- |
| `__IMAGE__` | Full image URI ending in `@sha256:` and the digest |
| `__BUCKET__` | Value of `BUCKET`, without a scheme or path |
| `__RUN_ID__` | Value of `JOB`, unique to this attempt |
| `__SERVICE_ACCOUNT__` | Dedicated VM account email |

One standard E2 VM provides 2, 4 or 8 vCPUs. The task requests one CPU and 3 GiB per worker. Automatic task retries are disabled. Check the single task's `maxRunDuration` before use. Review discounts and quota separately.

```sh
set -eu
: "${PROJECT:?}" "${REGION:?}" "${BUCKET:?}" "${JOB:?}"
INPUT=$(python -c 'import json; print(json.load(open("plan.json"))["input"])')
PREFIX="gs://$BUCKET/runs/$JOB"
gcloud storage cp run.sh plan.json "$INPUT" "$PREFIX/" --project="$PROJECT"
gcloud batch jobs submit "$JOB" --location="$REGION" --project="$PROJECT" --config=job.json
gcloud batch jobs describe "$JOB" --location="$REGION" --project="$PROJECT"
```

Record the project, region and job ID. The task stages the inputs on local disk so locks and atomic writes stay off the bucket mount. It prints the archive destination in Cloud Logging. After the job finishes, list objects and retrieve the exact archive named in that attempt's log. Set `ARCHIVE` to its basename.

```sh
gcloud storage ls "$PREFIX/" --project="$PROJECT"
gcloud storage cp "$PREFIX/${ARCHIVE:?}" . --project="$PROJECT"
tar -tzf "$ARCHIVE"
```

Check the transfer, inspect member paths and extract trusted archives into a fresh directory. Look for `run.log`, `exit-code.txt`, the staged inputs and any `results/` tree. The wrapper attempts to archive failed runs too. Status 74 after successful execution indicates publication failure. VM loss, cancellation or timeout can destroy scratch data before upload. Size scratch for both the output and its archive. Retained objects, registry images, logs and transfers may incur charges after compute stops.

## Slurm

Use a Linux cluster with a durable shared directory, a matching installed virtual environment visible on the compute node, and site-approved allocation settings. Review `job.sbatch` for one node, one task, one CPU per worker, 4 GiB per worker and the wall limit. Set `RUN_DIR` and `VENV` to absolute Linux paths. Provide site account, partition and QoS flags when required. The script uses the virtual environment's Python directly and clears inherited environment variables before running the workload. Sites requiring environment modules or special Slurm configuration should review this with their administrator.

These are manual scheduler operations. Keep the same extracted bundle in a fresh directory on shared storage. Use a clean submission environment. Record the returned job ID, and set `JOB_ID` to that number for accounting.

```sh
set -eu
: "${RUN_DIR:?}" "${VENV:?}"
SBATCH=$(command -v sbatch)
env -i PATH=/usr/bin:/bin JUNCTIONRL_ALLOW_SLURM=1 "$SBATCH" --export=ALL \
  --chdir="$RUN_DIR" "$RUN_DIR/job.sbatch" "$VENV"
sacct -j "${JOB_ID:?}" --format=JobID,State,ExitCode,Elapsed,MaxRSS
```

Check `slurm-<job-id>.out` in that directory and retain the whole results tree. The script requests no requeue and claims the directory once. If the scheduler forces a requeue, the claim prevents a second attempt. See the [Slurm submission reference](https://slurm.schedmd.com/sbatch.html).

## Inspect and recover

If a client disconnects, query the recorded job first. A lost connection says nothing about completion. Check scheduler state, process exit, result files, held-out coverage and receipts. Open a training run at `results/` or a sweep training run at `results/task-<id>/run/`. Sweep summaries and per-task receipts belong with their datasets. Preserve revision, image digest or environment record alongside the plan and scheduler ID.

The wrappers refuse to overwrite results. For an interrupted trusted training run, first confirm there is no writer and preserve a copy. On a compatible installation with a valid checkpoint, use `junctionrl resume --run results`, followed by `junctionrl validate-checkpoints --run results`, `junctionrl evaluate --run results` and `junctionrl report --run results`. For a sweep, keep its saved plan and receipts and use the original sweep command on a working copy with its original relative layout. A new scheduler attempt requires a new directory or run ID. Confirm retrieval and retention requirements before cleaning up temporary resources.
