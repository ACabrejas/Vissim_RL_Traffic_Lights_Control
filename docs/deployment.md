# Export a CPU job for Google Batch or Slurm

Start with one small experiment that works locally. Export and preview are local operations. Neither needs a cloud account, upload, scheduler client or simulator process. **Live Google Batch controls are experimental.** Choose one submission route per job. The Workbench, Python operator and manual commands can each start a separate billable job.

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
- The templates request a 15-minute Batch task timeout or a 15-minute Slurm allocation. Allow for staging and final copies. Provisioning, teardown and retained storage can extend beyond the Batch timeout. If extra spending is prohibited and credit coverage is uncertain, stop at local preview.

## Google Cloud Batch

### What has been tested

A Windows operator using the Python interface ran the single collection example below on Google Batch in London. The development build at `856dc61` collected four transitions in 12 simulated seconds. After reconnecting, the operator downloaded the results and verified the input files, attempt identifier and dataset. This exercise tested one successful submission. Browser submission, cancellation and recovery were checked with simulated provider responses. Allow time for VM startup and shutdown when estimating the cost of even a short simulation.

### Choose the operating mode

Ordinary Workbench sessions keep Batch controls off. ZIP export remains available. For a local review, start the Workbench with the GUI extra installed and a trusted private workspace.

```sh
junctionrl-gui --workspace my-study --batch-preview
```

Choose **Review Batch** for one CPU training variant, then **Prepare review**. Check the ordered seeds, worker identity, image digest, resource request and reviewed files. The journal stays under the workspace's `batch` directory. Preview cannot contact Batch or check permissions, prices or credit balances. For the single 12-second **collection** example, use the [Python operator](#track-a-single-batch-job-from-python). The GUI training variant is a different workload and needs its own approval.

Only an authorised operator should start a live session. Complete the access and cost checks below first. Use a trusted machine and keep the loopback server private. Local processes may be able to access it.

```sh
junctionrl-gui --workspace my-study --batch-live
```

These flags are mutually exclusive. `--batch-live` enables provider commands for this session using the server's active Google Cloud CLI identity. Starting the Workbench, preparing a review and opening history do not submit or poll. This switch applies only to the Workbench. Python and manual commands have independent access to the provider.

Follow the [Workbench confirmation and recovery steps](gui.md#7-use-google-batch-with-explicit-approval). Verify **LIVE**, the exact attempt ID, review SHA-256 and spending approval before submission. The Workbench enforces no financial cap. Closing it leaves the remote job running. Reopen **Batch history** in the same workspace and explicitly refresh the original attempt after a disconnect. Never resubmit to resolve an uncertain status.

After `SUCCEEDED`, find the exact `artifacts-<32 lowercase hex digits>.tar.gz` basename in that attempt's logs. The suffix is independent of the job ID. **Retrieve and verify** transfers the archive to the server workspace and can incur charges. **Import evidence** is a separate trust decision for training results. It leaves models unopened. Check collection sweeps directly using the [cleanup checklist](#clean-up-one-attempt).

### Check your access before staging files

For a real deployment, install the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) and open a fresh terminal. On Windows, ensure `gcloud.cmd` is on PATH. Keep account credentials out of forms, bundles and journals.

On your own workstation, run the following commands. Replace `PROJECT_ID` with the project that will own the job. If your organisation manages sign-in, use its instructions in place of `gcloud auth login`.

```sh
gcloud version
gcloud auth login
gcloud auth list --filter=status:ACTIVE
gcloud billing projects describe PROJECT_ID --format="value(billingEnabled)"
gcloud services list --enabled --project=PROJECT_ID
```

Check the account shown after browser sign-in. An account can see a project even when billing is disabled. If the billing check returns `False` or you lack permission to check it, stop here and ask the project administrator. A `True` result only confirms the billing link. Check the remaining credits, expiry and eligible services separately before approving any expense.

### Prepare the project and worker

Use an authorised project with billing, Batch, Compute Engine and Logging enabled. Prepare a private Cloud Storage bucket, a supported region, and a Linux x86-64 CPU image in a registry accessible from that region. The image needs the matching package, its dependencies, Python on PATH, `/bin/sh`, `cp`, `cat`, `mkdir`, `mktemp`, `tar` and gzip. The recipe overrides the image entrypoint. Choose a VM environment supporting Docker and Cloud Storage FUSE. Keep these instructions separate from personal Drive storage.

Use a dedicated VM service account. Grant Batch Agent Reporter and Logs Writer on the project, object read and write permissions scoped to the staging bucket, and Artifact Registry Reader for a private image. The operator needs job creation, permission to act as that account, and access for staging and retrieval. Check [Batch prerequisites](https://docs.cloud.google.com/batch/docs/get-started) and [storage mounts](https://docs.cloud.google.com/batch/docs/create-run-job-storage) against local policy.

### Manual submission alternative

Skip this section if using the Workbench or Python operator. These **manual operations can incur charges** and bypass the journal, transfer preflight and archive verification. Set shell variables to approved values. Use a fresh job ID starting with a letter, using lowercase letters, digits and hyphens. Use the bare bucket name and a registry image pinned by digest. Authenticate through the site's normal Google Cloud CLI process. In the extracted directory edit only `job.json`.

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
gcloud storage cp --if-generation-match=0 run.sh plan.json "$INPUT" "$PREFIX/" --project="$PROJECT"
gcloud batch jobs submit "$JOB" --location="$REGION" --project="$PROJECT" --config=job.json
gcloud batch jobs describe "$JOB" --location="$REGION" --project="$PROJECT"
```

Record the project, region and job ID. The task stages the inputs on local disk so locks and atomic writes stay off the bucket mount. The job definition pins the SHA-256 of the reviewed script. Before invoking the shell the worker checks the scratch copy of `run.sh`. That script in turn checks the plan and its input. Keep the reviewed `job.json` under operator control. The worker writes the job ID to `attempt-id.txt` and prints the archive destination in Cloud Logging. After the job finishes, list objects and retrieve the exact archive named in that attempt's log. Set `ARCHIVE` to its basename.

```sh
gcloud storage ls "$PREFIX/" --project="$PROJECT"
gcloud storage cp "$PREFIX/${ARCHIVE:?}" . --project="$PROJECT"
tar -tzf "$ARCHIVE"
```

Check the transfer, inspect member paths and extract trusted archives into a fresh directory. Look for `run.log`, `exit-code.txt`, the staged inputs and any `results/` tree. The wrapper attempts to archive failed runs too. Status 74 after successful execution indicates publication failure. VM loss, cancellation or timeout can destroy scratch data before upload. Size scratch for both the output and its archive. Retained objects, registry images, logs and transfers may incur charges after compute stops.

### Track a single Batch job from Python

The experimental Python operator stages files, submits a job and tracks an attempt in a local journal. It does not provision the project, approve spending, continuously monitor the job or remove cloud resources.

The following example prepares a small, synthetic collection job on your computer. Set the five environment variables to the proposed target names. Use a dedicated service account and a digest-pinned Artifact Registry image. Preparing the job requires no credentials or network access. It writes a local SQLite journal, so choose a private directory on a durable local disk.

```python
import json
import os
from junctionrl.deployment.operator import BatchOperator

operator = BatchOperator("trial.sqlite")
study = {"root": "local", "seed": 1234, "tasks": [
    {"id": "check", "kind": "collect", "settings": {
        "scenario": "protected_cross", "duration": 12, "episodes": 1
    }}
]}
receipt = operator.prepare(
    study, project=os.environ["PROJECT"], region=os.environ["REGION"],
    bucket=os.environ["BUCKET"], image=os.environ["IMAGE"],
    service_account=os.environ["SERVICE_ACCOUNT"]
)
print(json.dumps(receipt, indent=2))
```

Review the exact files, package version, image, region, service account, worker limits, storage location and maximum duration in the receipt. The review digest covers these inputs and the new attempt ID. For an explicit training variant you may also supply the study's `definition_id` and its one-based `variant` together. The receipt keeps that reference alongside the actual exported configuration and its own digest. The operator trusts the caller to associate the correct variant.

**The operations below can incur charges.** Obtain separate authorisation for the particular digest and cost envelope. The digest detects changes, while your site's permissions and approval process establish who may run the job. Only then use `operator.submit(approved_sha256)` with the digest copied from the approved record. This invokes the installed `gcloud` client with the operator's active account. The client needs permission to stage objects and [submit](https://docs.cloud.google.com/sdk/gcloud/reference/batch/jobs/submit), [describe](https://docs.cloud.google.com/sdk/gcloud/reference/batch/jobs/describe) and [cancel](https://docs.cloud.google.com/sdk/gcloud/reference/batch/jobs/cancel) the selected job.

| Question | Operator action |
| --- | --- |
| What happened before I closed Python? | Reopen `BatchOperator("trial.sqlite")` and call `current()` for the last stored state and UTC timestamp. Use `history()` to inspect prior attempts. Both read local records only. |
| Did a timed-out submission start? | Call `refresh()` to query the recorded project, region and attempt. A failed query leaves the last observation unchanged. If `SUBMISSION_UNKNOWN` persists, reconcile with the operator of the project before taking any other action. |
| Can I stop the current task? | Check the latest state and call `cancel(attempt)` with the reviewed attempt ID. Poll until the scheduler confirms the outcome. Cancellation may destroy checkpoints on scratch storage. |
| Can I repeat an interrupted job? | After a confirmed failure, cancellation or interrupted staging upload, `retry(attempt)` prepares a successor. It needs a fresh review and starts from the beginning. For checkpoint recovery use the downloaded training directory as described below. |
| How do I retrieve a successful result? | Call `retrieve(attempt, archive, destination)` with the exact archive basename from the logs and a new directory. The operator checks the attempt ID, reviewed files, zero exit code and gzip integrity. It records the SHA-256 digest and leaves the archive compressed. |

Here `attempt` is the value of `receipt["review"]["attempt"]`. On Windows, make sure `gcloud.cmd` is on PATH. Keep the journal with the operator. Duplicate prevention applies within that journal. Starting a new journal or copying an earlier version of one can bypass those checks. A successful scheduler state alone gives no assurance about scientific completeness.

If an upload fails, check for staged objects before approving a fresh attempt. Once the submit command has started, even a CLI rejection can leave the receipt at `SUBMISSION_UNKNOWN`. A missing job in a single query could reflect propagation delay or the wrong permissions. Verify the exact project, region, job ID and audit history with an authorised administrator. If they confirm a permanent rejection with no job created, retain the journal, reconcile any staged files and obtain fresh approval for a replacement journal. Never reset the old receipt. The same caution applies to an unresolved cancellation. A running status returned immediately after cancellation may be stale. Continue polling and check the actual job with the administrator if cancellation remains pending.

If the cancellation command fails, `CANCEL_FAILED` records the client error. A timeout can leave `CANCEL_UNCERTAIN`. Run `refresh()` to obtain the scheduler state. If the scheduler still shows active work after reconciliation, the operator can explicitly retry cancellation of the same attempt. Once the service accepts a cancellation request, the journal keeps it pending until the service confirms the outcome.

### Distinguish a local action from a scheduler observation

Opening the journal shows the last saved receipt. It makes no network request. To see when Batch last supplied a valid status, read `provider_state` and `provider_observed_at`. The local `updated` timestamp can change when you request cancellation even if the scheduler has yet to respond. If the observation is missing, the scheduler status is unknown. Use an explicit refresh to reconcile that attempt before deciding what to do next.

Keep one journal per logical job on a local disk. A second operator can read a journal while a command is running. A concurrent command on that journal is refused. Wait for the original action to finish and inspect the stored attempt before trying again. A staging record can survive a closed process, so check for uploaded objects even if the scheduler never received a job.

### Check the downloaded results before cleanup

A complete report can still be missing the model required to reproduce it. The operator checks that each learner has a checkpoint pointer, model and state. If you requested training recordings, it also checks for the expected recording files. For a sweep, the operator checks the plan, task receipts, collection episodes and evaluation reports. For a single training job it checks the validation files and report checksums, compares the manifest with the reviewed configuration and checks the held-out learners, reference controllers, traffic seed order and scheduled demand.

The operator requires a known object size and generation before downloading. It checks free space, pins that generation and verifies the received length. It accepts up to 1 GB compressed and 4 GB expanded per archive, with at most 100,000 members and 64 MiB of parsed result metadata. The expanded limit includes tar headers and padding. Plan space for the archive and the evidence you intend to open. Track the total across jobs separately. If a job will exceed these limits, split the study before submission or arrange a separate reviewed transfer.

Keep the remote copy until you have checked a trusted local copy. File presence alone cannot establish that an episode is readable or that a model loads. Open the report, run [the report check](reports.md) and [inspect the recorded episodes](collection.md). If you need to reuse a model, check it in a compatible environment with the original package version. Only load models from a source you trust.

### Bound an initial deployment

Use a clean checkout and record its revision with the image build, for example `docker build --build-arg SOURCE_REVISION="$(git rev-parse HEAD)" -t junctionrl:trial .`. Record the base image, installed dependency versions, local image ID and the pushed registry digest separately. The source revision label traces a build. The registry digest pins the exact image because base tags and package versions can change between builds.

For the synthetic job above, allow one E2 standard VM with two vCPUs, a single worker requesting one CPU and 3 GiB, one 12-second simulated episode, no task retries and a 900-second task limit. The task limit excludes provisioning, retention and cleanup time. Before authorising any upload, estimate the cost of the VM, boot disk, image storage, bucket operations, retained output, logs and network transfers in the chosen region. Establish the applicable credits, expiry, maximum allowed charges and the person responsible for cleanup. If coverage is uncertain under a zero-spend requirement, stop at the offline preview.

[Batch](https://cloud.google.com/batch/pricing) adds no scheduling fee. The underlying resources can still incur charges. Check regional rates and [credit scope and expiry](https://docs.cloud.google.com/billing/docs/how-to/resolve-issues) on the linked account. Include registry storage from the time of upload, any image scans, external addresses, FUSE requests and downloads. Record the approved gross amount and a wall-clock stop time. A [budget alert](https://docs.cloud.google.com/billing/docs/how-to/budgets) cannot stop a job. Each extra attempt or cancellation exercise needs its own allowance.

### Clean up one attempt

1. Record the project, region, attempt ID and exact object prefix before staging. On failure, check for partial uploads even if no job was created. If submission or cancellation is uncertain, reconcile that ID before deleting anything. Verify the job is terminal and check that its VM and disks have been released.
2. Preserve the journal and archive digest. For the one-episode example, check `results/summary.json`, `results/task-check/result.json` and the dataset under `results/task-check/data/`. Confirm exactly one complete episode with the reviewed seed and 12 simulated seconds. Collection produces no learner checkpoint. Stop on missing or inconsistent evidence.
3. Inventory objects under `runs/<attempt-id>/` in the approved bucket. Match each staged input and returned archive to the attempt. Remove only explicitly authorised objects by exact name and generation. Avoid recursive deletion. Escalate unexpected objects or shared resources. Keep the bucket, registry, images, service accounts, permissions and logs unless their removal has separate approval.
4. Verify what remains, including object versions, [soft-deleted data](https://docs.cloud.google.com/storage/docs/soft-delete), logs and registry layers. Assign responsibility for retained costs. Reconcile gross usage, credits and net charges in [Billing reports](https://docs.cloud.google.com/billing/docs/how-to/reports) after usage posts. Check the project and individual services because job labels can miss costs.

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
