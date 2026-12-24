# Operate one approved study

Use JunctionRL from a terminal or an external assistant with permission to call the installed package. The researcher chooses the question, approves execution and decides whether to start another study. The external client translates the design, handles corrections and explains the evidence. JunctionRL runs no language model. The [Workbench](gui.md) can inspect the same workspace and keep manual notes.

## Discover and preview

Use the [installation guide](install.md) for local CPU training dependencies. Start with these read-only commands. In a source checkout, the example is in `examples/study.json`. With a wheel, save the `exampleRequest` field from discovery as a UTF-8 JSON file.

~~~sh
junctionrl study discover
junctionrl study preview --workspace my-workspace --request examples/study.json
~~~

Replace `junctionrl` with `python -m junctionrl.cli` if needed. Use `--request -` for JSON on standard input. A study command writes one JSON object with `schemaVersion` 1 to standard output. Exit **0** means the request succeeded, including a status response reporting a failed job or incomplete evidence. Exit **2** signals a handled request or argument error with an `error` string. Inspect job state and evidence separately. Help is plain text. Keep standard error separate from JSON.

The public Python interface takes the same data. This example creates a file and previews it without starting work.

~~~python
import json
from pathlib import Path
from junctionrl import study

workspace = Path("my-workspace")
catalog = study.discover()
request = catalog["exampleRequest"]
request["question"] = "What is the mean queue on held-out traffic?"
Path("request.json").write_text(json.dumps(request, indent=2), encoding="utf-8")
plan = study.preview(workspace, request)
print(plan["studyId"], plan["workload"], plan["reasons"])
~~~

A request requires `schemaVersion` 1, `target` set to `"local"`, one to six ordered `configs` and a nonempty list of distinct held-out `metrics`. The optional `question` records the research aim. Use `kinds` to check scenario, algorithm, reward and metric combinations. Check `observations`, `rewardOptions`, `dependencies` and `constraints`. A reward available during training may lack a corresponding held-out measurement. Ask the researcher before substituting a measurement or changing the design.

Start each variant from a fresh copy of `template`. Replace the algorithm's parameters with its own catalogue defaults when changing methods. Keep identical ordered policy seeds and training, validation and evaluation traffic seed lists across variants. The three traffic lists must be disjoint. For example, PPO and DQN at each of three demands with five policy seeds make six variants and 30 learners. Pair methods only within comparable conditions.

Review `definition.variants` in order, `changes` relative to the first configuration, warnings, metrics, target, backend, destination and workload. Check the full corrected plan against the previous preview. `locallyRunnable` and `reasons` describe dependency preflight. Corridors and pedestrian networks need SUMO netconvert. Passing preflight cannot guarantee runtime success.

### Planned work and rollout overshoot

`workload.episodes` and `seconds` sum requested training episodes and simulated training seconds over all learners. One worker runs the variants in sequence. Validation, held-out evaluation and recovery work are additional. The trainer saves after rollout updates. `rolloutEstimates` shows extra decisions and whole extra episodes **per learner** beyond the plan, assuming uninterrupted fixed junction intervals. Other kinds report unknown extras as null. Off-policy collection uses train frequency, while on-policy collection uses rollout length.

For example, six 108-second episodes at nine seconds per decision request 72 decisions and 648 simulated seconds per learner. A six-step PPO rollout fits exactly. A 128-step rollout would add an estimated 56 decisions, including four complete episodes and part of another. Check actual exposure in results. Very short runs can finish before an off-policy learner starts updating.

`recordingBytes` sums the per-learner recording allowances, capped at 100 GB combined. Models, logs, reports and temporary files need additional space. Unknown total bytes and wall time are null. Check disk headroom and use representative local measurements before approving.

## Approve and follow one local job

Present the exact preview and command to the researcher. A hash identifies settings and cannot attest to human consent. Restrict shell, Python, filesystem, credentials and direct training commands through host permissions. Require host approval for the exact execution and any recovery. An unrestricted client could bypass the study interface. Accepting a draft grants no execution rights.

Replace the uppercase placeholders with returned identifiers. Use the same request and workspace as the preview.

~~~sh
junctionrl study run --workspace my-workspace --request request.json --approve STUDY_ID
junctionrl study plan --workspace my-workspace --job JOB_ID
junctionrl study status --workspace my-workspace --job JOB_ID
junctionrl study logs --workspace my-workspace --job JOB_ID
junctionrl study results --workspace my-workspace --job JOB_ID
~~~

Python equivalents are `study.run(workspace, request, approved_study_id)` and `study.plan(workspace, job_id)`, `study.status(workspace, job_id)`, `study.logs(workspace, job_id)` and `study.results(workspace, job_id)`. Keep the full `studyId`, `jobId` and `attemptId`. The local job directory under `jobs/JOB_ID` contains the approved plan in `study.json`, status, reviewed YAML files, logs and variant outputs. Keep this private workspace intact. Replaying the same approval reopens the existing job. Changed inputs require fresh review. After a disconnect, read status and logs. Reconcile missing or damaged records before further action.

Use these commands only when requested. Cancellation targets the current attempt. Wait for the worker to stop. Explicit recovery of a cancelled, failed or interrupted attempt can resume from saved checkpoints in the original workspace. It creates a new attempt ID. Replaying the immediately preceding recovery returns that successor.

~~~sh
junctionrl study cancel --workspace my-workspace --job JOB_ID --attempt ATTEMPT_ID
junctionrl study recover --workspace my-workspace --job JOB_ID --attempt ATTEMPT_ID --approve STUDY_ID
~~~

Python exposes `study.cancel(workspace, job_id, attempt_id)` and `study.recover(workspace, job_id, attempt_id, approved_study_id)`.

## Explain verified evidence

Check `complete`, each variant's `verified`, `exclusion`, training exposure, units, learner and traffic coverage, citations and limitations. Cite the study, job, contributing attempt, variant, metric and returned evidence paths and digests. Learner ranges describe observed variation. They provide no confidence interval. Use only returned matched comparisons, with differences computed right minus left. Incomplete studies withhold comparisons. Preserve verified partial observations, explain missing evidence and stop after reporting. A proposed follow-up requires a new researcher decision.

## Experimental Google Batch

Read the workspace switch using `junctionrl study batch budget --workspace my-workspace` or `study.batch(workspace, "budget")`. **Settings → Cloud → Allow cloud spending** defaults off, including credit-funded submissions and retries. Local work, offline review, history and cancellation remain available. Switching off leaves running charges possible. Switching on launches nothing. The study client has no setting or price editor.

Use `junctionrl study batch ACTION --workspace my-workspace --request data.json` or `study.batch(workspace, action, data)`. For offline `prepare`, supply the preview's `definition` containing junction variants, a one-based `variant` and the exact Batch `target`. Local approval grants no cloud authority. Review gross estimated cost before credits, assumptions, previous commitments and remaining allowance. An unknown price or zero limit blocks submission. Each attempt requires separate operator approval of the current `budget.approval`. A stale approval must be reviewed again. See [cloud spending controls](cloud-budget.md) for fields, provider actions, reconciliation, verified retrieval and billing limitations. Live Batch remains experimental. Slurm is export only.
