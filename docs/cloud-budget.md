# Cloud spending controls

**Settings → Cloud → Allow cloud spending** is off in a new Workbench workspace. The maximum cloud spend per investigation starts at zero. Both controls apply to the experimental Google Batch operator, including jobs paid for with credits. You can run local studies, export Batch or Slurm bundles and review a Batch plan offline with spending off.

Turning the switch on does not submit a job. Turning it off blocks new staging, submissions and retries. It leaves existing jobs running. You can still inspect history and, in a live session, check status or request cancellation. A live session can also retrieve a successful archive while spending is off. Check transfer charges before requesting it. Cancellation can take time. Check the provider for retained objects, logs and continuing charges.

## Inspect a workspace without spending

Open the ordinary Workbench in your private workspace. Under **Settings → Cloud**, choose **Currency**, enter **Limit** under **Maximum cloud spend per investigation** and choose **Save changes**. If another session changed the settings, choose **Reload** and check the saved values before editing again. You can save a positive amount while leaving spending off. Reopen the same workspace to see the saved choice. An explicitly preview-only session stays offline even if spending is enabled.

Check the same setting from the [study interface](study.md).

~~~sh
junctionrl study batch budget --workspace my-workspace
~~~

~~~python
from pathlib import Path
from junctionrl import study

workspace = Path("my-workspace")
print(study.batch(workspace, "budget"))
~~~

A new workspace reports enabled false, limit "0", currency "EUR" and revision 0. Missing or unreadable settings disable spending. If you expected another value, check your workspace and ledger before proceeding. Keep the workspace's cloud-budget.sqlite file together with its batch directory and local journals.

The operator can also save settings directly in trusted Python. This example **keeps spending off** and demonstrates a stale-edit check.

~~~python
from junctionrl.deployment import budget

saved = budget.read(workspace)
budget.configure(workspace, enabled=False, currency="EUR", limit="5.00",
                 expected_revision=saved["revision"])
~~~

Use decimal strings in EUR, GBP or USD with at most six fractional digits. Negative amounts, floating-point inputs and non-finite values are rejected. The ledger uses integer millionths and performs no currency conversion.

## Review the gross estimate

Prepare one CPU variant at a time using [Batch review](deployment.md). Check the configuration, ordered seeds, project, region, bucket, service account and image digest. The Workbench recipe uses one worker, one task, a 900-second task timeout and no automatic scheduler retries. Provisioning and retained storage can outlast the timeout.

The operator supplies an estimate for this exact attempt. **No automatic pricing lookup runs.** Include compute, disk, object storage and operations, image storage, logging and data transfers including retrieval. State rates, region, expected duration, retention, volumes and uncertainty. Use a conservative gross amount before credits or discounts. If exposure is unknown, leave the estimate blank. Submission stays blocked.

In a prepared Batch review choose **Add estimate…**, enter the gross amount and assumptions, then choose **Save estimate**. Use **Edit estimate…** to revise it. You can do this in offline preview. Alternatively a trusted Python operator can record the estimate against the prepared receipt. The following amount is illustrative only and does not reflect provider pricing.

~~~python
# receipt is the result of preparing the exact attempt in this workspace.
budget.quote(workspace, review_sha256=receipt["review_sha256"],
             currency="EUR", amount="1.25",
             assumptions="Synthetic example only. Compute 0.90, storage 0.15, logs and transfers 0.20.")
job = {"jobId": receipt["review"]["job_id"]}
reviewed = study.batch(workspace, "current", job)
print(reviewed["budget"])
~~~

For a standalone Python journal use the same workspace when constructing BatchOperator and call operator.budget() instead of looking up a Workbench job. The journal's parent is the default workspace for standalone jobs.

Check estimated, committed, remaining, limit and currency before deciding. For example, under a EUR 5 cap an earlier EUR 3.75 commitment leaves EUR 1.25. A EUR 1.25 estimate fits exactly. A EUR 1.26 estimate is refused. A zero cap, unknown or nonpositive estimate, currency mismatch or unverifiable prior exposure blocks submission.

The workspace groups variants and retries by the reviewed definition ID, including different Batch targets. Standalone jobs without a definition ID use the logical job ID. Reuse one definition for all variants of an investigation. Separate workspaces and unrelated definitions do not share a global cap.

## Approval and recovery

Only approve after reviewing the exact attempt and its allowance. Use the current budget approval digest for approved_sha256. The raw review digest identifies the recipe alone. Saving settings or changing the estimate invalidates pending approval. Other commitments can also require a fresh review. Each attempt needs its own estimate and explicit approval.

The study client accepts the following Batch actions. Use the same action names in Python and after junctionrl study batch on the CLI. Pass a JSON object through --request for actions with fields.

| Action | Request fields | Effect |
| --- | --- | --- |
| budget, list | None | Read local settings or job receipts |
| prepare | definition, variant, target | Review one variant numbered from 1. Use the definition from study preview. The target contains project, region, bucket, image and service_account. |
| current, history | jobId | Reopen local receipts without polling |
| submit | jobId, attemptId, approved_sha256, live | Stage and submit the approved attempt |
| refresh, cancel | jobId, attemptId, live | Poll or request cancellation |
| reconcile | jobId, attemptId | Release a reservation for the current `PREPARED` attempt when `budget.can_reconcile_locally` is true. Runs offline. |
| retry | jobId, attemptId | Prepare a successor after failed or cancelled work or interrupted staging. Submission requires approval. |
| retrieve | jobId, attemptId, archive, live | Verify and store the successful attempt's archive under batch/downloads in the workspace |

Use review.job_id and review.attempt from the receipt. Provider actions require the JSON Boolean live set to true. This flag selects a transport and grants no spending authority. For retrieval supply only the exact archive basename. Check local_verified and archive_sha256. See [deployment](deployment.md) for archive bounds and provider setup.

The ledger reserves the full estimate before upload. Concurrent attempts recheck available funds. Submitted, failed, cancelled and uncertain attempts retain their commitments. After an interruption, reopen the current receipt. If it is `PREPARED` and `budget.can_reconcile_locally` is true, the ledger can prove that staging never started. Use `reconcile` without a `live` flag, or choose **Reconcile local reservation…** in Batch history. This works with spending off. Reopen the receipt afterward. The estimate carries forward and the quote changes, so you must review and approve the new quote before staging.

If submission is `SUBMISSION_UNKNOWN`, refresh the original attempt and resolve any uncertainty with the project operator before further work. A repeated accepted submission returns the recorded state. If cancellation is pending or uncertain, refresh until the provider confirms the outcome. A local timestamp alone cannot confirm a stop.

For `STAGING`, check whether the uploader is still active and inspect any partial uploads with the project operator. Keep the commitment. Only after confirming interruption should an operator consider the study or Python retry action. The Workbench offers **Prepare retry** for `FAILED` or `CANCELLED` attempts with a storage guard, spending enabled and positive remaining allowance. A retry prepares a new review from the beginning. It reserves additional allowance when submitted. If a legacy recipe is rejected because it lacks the storage guard, use **Prepare review** for a fresh guarded recipe. Keep the original receipt and resolve any existing provider work and costs first.

**This is a preflight limit on estimated commitments.** Actual invoices can differ. Lowering a limit does not undo charges. Protect the workspace and credentials with host permissions. The study client cannot edit settings or quotes. A client with unrestricted shell, Python, filesystem or provider access could bypass those boundaries. Require human approval at the host and restrict direct provider tools. Offline exports executed independently also fall outside the ledger.

See [deployment and cleanup](deployment.md#clean-up-one-attempt) for the resources to check after each attempt. Deleting a local receipt cannot stop a provider job or release its resources.
