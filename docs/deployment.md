# Export a CPU job for Google Batch or Slurm

Start with a small experiment that works locally. You can export a bundle and inspect a proposed job without a simulator, cloud account or scheduler client. The examples below stop at local review. Leave **Settings → Cloud → Allow cloud spending** off.

**Live Google Batch execution is experimental.** In a new workspace, spending is off and the limit is zero. The Workbench, study CLI and Python operator use the same [workspace spending controls](cloud-budget.md). An exported file carries no approval. Direct provider commands and cluster submissions run outside these controls.

## Choose a Workbench workflow

| Goal | How to start | What changes |
| --- | --- | --- |
| Inspect files for Batch or Slurm | In the study review, choose **Export deployment plan**. | Prepare and download a ZIP locally. No scheduler receives a request. |
| Review a Batch attempt | Launch with `--batch-preview` and choose **Review Batch…**. | Save a receipt and estimate locally. **Batch history** shows saved observations. |
| Operate an authorised Batch job | Launch with `--batch-live` in the same workspace. | Explicit actions can contact Google Cloud. Each submission requires spending permission, allowance and confirmation. |

Choose at most one Batch flag per launch. **Simulation** appears in tests with a substitute provider. For local training from recorded requests, see [offline learning](batch-learning.md).

## Prepare a bundle

Install the same JunctionRL release on both machines. The experiment extra supplies PyYAML and the CPU training dependencies. Use the advanced extra on the worker when `plan.json` lists `advanced`. Custom Python registrations must already be available to the worker. The supplied recipes assume built-in methods.

From a source checkout with the installed commands, prepare separate bundles for the two matched variants.

```sh
junctionrl-deploy --config examples/configs/matched-9s.yaml --target batch --out review-nine
junctionrl-deploy --config examples/configs/matched-6s.yaml --target slurm --out review-six
```

Use an unused output directory each time. For a local module invocation use `python -m junctionrl.deployment` with the same arguments. In the Workbench, select the deployment target and study variant, then choose **Prepare ZIP**. Inspect the file list before choosing **Download ZIP**. Changing the target or variant clears the previous download. Prepare a new ZIP and extract it to a fresh directory. Both interfaces use the same Python function.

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
- The templates request a 15-minute Batch task timeout or a 15-minute Slurm allocation. Allow for staging and final copies. Provisioning, teardown and retained storage can extend beyond the Batch timeout. If spending is prohibited, stop at local preview.

## Google Cloud Batch

### What has been tested

The automated checks use simulated provider responses for spending controls and submission. They cannot establish live permissions, prices or available credit. An earlier Windows build (`856dc61`) ran one live collection in London. It collected four transitions in 12 simulated seconds and verified the downloaded archive after reconnecting. That exercise covered one successful Python submission. That result covers neither browser submission nor the current training workflow.

### Choose the operating mode

The ordinary Workbench lets you inspect the workspace spending settings and export ZIP files. To review one job offline, install the GUI extra and start a preview session in a trusted private workspace.

```sh
junctionrl-gui --workspace my-study --batch-preview
```

Choose **Review Batch** for one CPU training variant, then **Prepare review**. Check the ordered seeds, worker identity, image digest, resource request and reviewed files. In `plan.json`, inspect `resources.minimum_free_bytes` and the warnings. Allow room on worker scratch for inputs, results and the compressed archive together. The free-space guard cannot predict final output size. The journal stays under the workspace's `batch` directory. Preview cannot contact Batch or check permissions, prices or credit balances. For the single 12-second **collection** example, use the [Python operator](#track-a-single-batch-job-from-python). The GUI training variant is a different workload and needs its own approval.

For the offline exercise, stop here. The remaining operator instructions apply to separately authorised deployments.

### Approve a live attempt

Check the project, access and costs described below. Use a trusted machine and keep the loopback server private. An authorised operator can start the Workbench with `junctionrl-gui --workspace my-study --batch-live`. This session uses the active Google Cloud CLI account on the server. The flag permits provider commands for this session. It leaves the workspace spending choice unchanged. A session started with `--batch-preview` always stays offline.

1. Open the saved review and check the target, attempt ID, gross estimate before credits, assumptions and remaining allowance. Follow the [spending controls](cloud-budget.md) to save a positive limit and enable spending only when authorised.
2. Reopen the receipt after saving settings. Choose **Review live submission…**. Verify the resources and charges, enter the full attempt ID including `jr-`, confirm your authority and select **Submit live job**. Each attempt needs separate approval. The operator checks allowance before staging and permission again before requesting the job.
3. After a disconnect, reopen **Batch history** in the same workspace. Check the attempt ID and time of the last provider observation. Use **Refresh status** on the original attempt. Never resubmit to resolve an uncertain status.

Turning spending off blocks new submissions and retries. Existing jobs and stored files can still incur charges. To stop active work, choose **Cancel attempt…**, enter the exact attempt ID, acknowledge the risk of losing work and confirm cancellation. Refresh until the scheduler reports a terminal state. See [recovery by receipt state](cloud-budget.md#approval-and-recovery) before preparing a replacement.

After `SUCCEEDED`, find the exact `artifacts-<32 lowercase hex digits>.tar.gz` basename in that attempt's logs. The suffix is independent of the job ID. **Retrieve and verify** transfers the archive to the server workspace and can incur charges. Once the archive is verified locally, save your draft before choosing **Import evidence…**. Choose **Trust and import** only if you trust the source. It leaves models unopened. Check collection sweeps directly using the [cleanup checklist](#clean-up-one-attempt).

### Check your access before staging files

For a real deployment, install the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) and open a fresh terminal. On Windows, ensure `gcloud.cmd` is on PATH. Keep account credentials out of forms, bundles and journals.

Check the active identity with `gcloud auth list --filter=status:ACTIVE`. Follow your site's sign-in procedure if needed. Confirm billing and enabled services with the project administrator. A billing link alone gives no information about the remaining credits, expiry or eligible services.

### Prepare the project and worker

Use an authorised project with billing, Batch, Compute Engine and Logging enabled. Prepare a private Cloud Storage bucket, a supported region, and a Linux x86-64 CPU image in a registry accessible from that region. The image needs the matching package, its dependencies, Python on PATH, `/bin/sh`, `cp`, `cat`, `mkdir`, `mktemp`, `tar` and gzip. The recipe overrides the image entrypoint. Choose a VM environment supporting Docker and Cloud Storage FUSE. Keep these instructions separate from personal Drive storage.

Use a dedicated VM service account. Grant Batch Agent Reporter and Logs Writer on the project, object read and write permissions scoped to the staging bucket, and Artifact Registry Reader for a private image. The operator needs job creation, permission to act as that account, and access for staging and retrieval. Check [Batch prerequisites](https://docs.cloud.google.com/batch/docs/get-started) and [storage mounts](https://docs.cloud.google.com/batch/docs/create-run-job-storage) against local policy.

The template requests a standard E2 VM with 2, 4 or 8 vCPUs and allocates one CPU and 3 GiB per worker. Automatic task retries are disabled. Check the single task's `maxRunDuration` and allow for startup, teardown and storage. Cancellation, timeout or VM loss can destroy scratch data before upload.

### Track a single Batch job from Python

The experimental Python operator stages files, submits a job and tracks an attempt in a local journal. It does not provision the project, approve spending, continuously monitor the job or remove cloud resources.

This offline example prepares a single synthetic collection in a new local workspace. The names and image digest are fictional. No credentials are needed. The journal records the attempt and the budget view explains why submission is blocked.

```python
import json
from pathlib import Path
from junctionrl.deployment.operator import BatchOperator

workspace = Path("batch-lesson")
workspace.mkdir()
operator = BatchOperator(workspace / "trial.sqlite", workspace=workspace)

study = {"root": "local", "seed": 1234, "tasks": [
    {"id": "check", "kind": "collect", "settings": {
        "scenario": "protected_cross", "duration": 12, "episodes": 1
    }}
]}
receipt = operator.prepare(
    study, project="example-study", region="europe-west2",
    bucket="example-study-results",
    image="europe-west2-docker.pkg.dev/example-study/cpu/junctionrl@sha256:" + "a" * 64,
    service_account="worker@example-study.iam.gserviceaccount.com"
)
print(json.dumps(receipt, indent=2))
print(operator.budget())
```

Check the package version, files, target, worker limits and maximum duration. In the fresh workspace, `operator.budget()` reports `enabled=False`, `allowed=False` and `approval=None`. Stop here for the tutorial. Reopen the existing journal to inspect it again.

### Use the Python operator for an authorised deployment

Use the same workspace for every variant and keep a separate journal for each logical job. If you omit `workspace`, the journal's parent directory holds the spending ledger. For a multi-variant training study, supply the shared `definition_id` and one-based `variant` to `prepare`. The operator trusts you to match each configuration to its definition. Without that reference, the ledger groups commitments by job ID, including its retries. Use the study interface when you want JunctionRL to select the variant from a validated definition.

1. Follow the [operator's spending controls](cloud-budget.md) to record the gross estimate and assumptions against `receipt["review_sha256"]`. This digest identifies the exact target, files and attempt.
2. Read `allowance = operator.budget()`. If `allowed` is false, inspect `reason`. Otherwise show the operator the review and the full allowance, including prior commitments. The approval digest is `allowance["approval"]`. It also covers the estimate and current settings.
3. After explicit approval of that exact attempt, pass the saved approval digest to `operator.submit(approved_sha256=approved_digest)`. This action can incur charges. The review digest alone is insufficient. If approval has expired, present the current review and allowance again.

### Reconnect and recover

| Question | Operator action |
| --- | --- |
| What happened before I closed Python? | Reopen `BatchOperator(workspace / "trial.sqlite", workspace=workspace)` and call `current()` for the last stored state and UTC timestamp. Use `history()` to inspect prior attempts. Both read local records only. |
| Did a timed-out submission start? | Call `refresh()` to query the recorded project, region and attempt. A failed query leaves the last observation unchanged. If `SUBMISSION_UNKNOWN` persists, reconcile with the operator of the project before taking any other action. |
| Can I stop the current task? | Check the latest state and call `cancel(attempt)` with the reviewed attempt ID. Poll until the scheduler confirms the outcome. Cancellation may destroy checkpoints on scratch storage. |
| Can I repeat an interrupted job? | After failure, cancellation or interrupted staging, `retry(attempt)` prepares a successor if spending is enabled, the remaining allowance is positive and prior commitments are known. It needs a fresh estimate and approval and starts from the beginning. For checkpoint recovery use the downloaded training directory as described below. |
| How do I retrieve a successful result? | Call `retrieve(attempt, archive, destination)` with the exact archive basename from the logs and a new directory. The operator checks the attempt ID, reviewed files, zero exit code and gzip integrity. It records the SHA-256 digest and leaves the archive compressed. |

Here `attempt` is the value of `receipt["review"]["attempt"]`. On Windows, make sure `gcloud.cmd` is on PATH. Keep the journal with the operator. Duplicate prevention applies within that journal. Starting a new journal or copying an earlier version of one can bypass those checks. A successful scheduler state alone gives no assurance about scientific completeness.

If an upload fails, check for staged objects before approving a fresh attempt. Once the submit command has started, even a CLI rejection can leave the receipt at `SUBMISSION_UNKNOWN`. A missing job in a single query could reflect propagation delay or the wrong permissions. Verify the exact project, region, job ID and audit history with an authorised administrator. If they confirm a permanent rejection with no job created, retain the journal, reconcile any staged files and obtain fresh approval for a replacement journal. Never reset the old receipt. The same caution applies to an unresolved cancellation. A running status returned immediately after cancellation may be stale. Continue polling and check the actual job with the administrator if cancellation remains pending.

If the cancellation command fails, `CANCEL_FAILED` records the client error. A timeout can leave `CANCEL_UNCERTAIN`. Run `refresh()` to obtain the scheduler state. If the scheduler still shows active work after reconciliation, the operator can explicitly retry cancellation of the same attempt. Once the service accepts a cancellation request, the journal keeps it pending until the service confirms the outcome.

### Distinguish a local action from a scheduler observation

Opening the journal shows the last saved receipt. It makes no network request. To see when Batch last supplied a valid status, read `provider_state` and `provider_observed_at`. The local `updated` timestamp can change when you request cancellation even if the scheduler has yet to respond. If the observation is missing, the scheduler status is unknown. Use an explicit refresh to reconcile that attempt before deciding what to do next.

Keep one journal per logical job on a local disk. A second operator can read a journal while a command is running. A concurrent command on that journal is refused. Wait for the original action to finish and inspect the stored attempt before trying again. A staging record can survive a closed process, so check for uploaded objects even if the scheduler never received a job.

### Check the downloaded results before cleanup

A complete report can still be missing the model required to reproduce it. The operator checks that each learner has a checkpoint pointer, model and state. If you requested training recordings, it also checks for the expected recording files. For a sweep, the operator checks the plan, task receipts, collection episodes and evaluation reports. For a single training job it checks the validation files and report checksums, compares the manifest with the reviewed configuration and checks the held-out learners, reference controllers, traffic seed order and scheduled demand.

After verification, reopen the receipt and match the bucket, attempt, `archive`, `archive_generation` and `archive_sha256`. The generation is a decimal string. Keep every digit. An absent or null generation means unknown for older receipts or unversioned test transports. A digest alone cannot identify which object version supplied the bytes. Once a generation is recorded, retrieving a different object or generation for that attempt is blocked.

The operator requires a known object size and generation before downloading. It checks free space, pins that generation and verifies the received length. It accepts up to 1 GB compressed and 4 GB expanded per archive, with at most 100,000 members and 64 MiB of parsed result metadata. The expanded limit includes tar headers and padding. Plan space for the archive and the evidence you intend to open. Track the total across jobs separately. If a job will exceed these limits, split the study before submission or arrange a separate reviewed transfer.

Keep the remote copy until you have checked a trusted local copy. File presence alone cannot establish that an episode is readable or that a model loads. Open the report, run [the report check](reports.md) and [inspect the recorded episodes](collection.md). If you need to reuse a model, check it in a compatible environment with the original package version. Only load models from a source you trust.

### Bound an initial deployment

Use a clean checkout and record its revision with the image build, for example `docker build --build-arg SOURCE_REVISION="$(git rev-parse HEAD)" -t junctionrl:trial .`. Record the base image, installed dependency versions, local image ID and the pushed registry digest separately. The source revision label traces a build. The registry digest pins the exact image because base tags and package versions can change between builds.

For the synthetic job above, allow one E2 standard VM with two vCPUs, a single worker requesting one CPU and 3 GiB, one 12-second simulated episode, no task retries and a 900-second task limit. The task limit excludes provisioning, retention and cleanup time. Before authorising any upload, estimate the cost of the VM, boot disk, image storage, bucket operations, retained output, logs and network transfers in the chosen region. Establish the applicable credits, expiry, maximum allowed charges and the person responsible for cleanup. Where spending is prohibited, stay with the offline preview even if you have credits.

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
