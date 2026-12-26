# Operate one approved study

Use JunctionRL from a terminal or an external assistant with permission to call the installed package. The researcher chooses the question, approves execution and decides whether to start another study. The external client translates the design, handles corrections and explains the evidence. JunctionRL runs no language model. The [Workbench](gui.md) can inspect the same workspace and keep manual notes.

## Discover and preview

Use the [installation guide](install.md) for local CPU training dependencies. Discovery lists the installed choices. Preview checks your request without creating a job. From a source checkout, copy `examples/study.json` to `request.json` in the current directory. With a wheel, use the Python example below to create `request.json` or save just the `exampleRequest` field from discovery as UTF-8 JSON. Choose one starting file. Discovery includes the demo’s research recording and 1 MB limit. The checkout example omits recording.

~~~sh
junctionrl study discover
junctionrl study preview --workspace my-workspace --request request.json
~~~

Replace `junctionrl` with `python -m junctionrl.cli` if needed. Use `--request -` for JSON on standard input. A study command writes one JSON object with `schemaVersion` 1 to standard output. Exit **0** means the request succeeded, including a status response reporting a failed job or incomplete evidence. Exit **2** signals a handled request or argument error with an `error` string. Inspect job state and evidence separately. Help is plain text. Keep standard error separate from JSON.

The public Python interface takes the same data. Run this alternative in a directory where `request.json` does not exist. It creates the file and previews it without starting work.

~~~python
import json
from pathlib import Path
from junctionrl import study

workspace = Path("my-workspace")
catalog = study.discover()
request = catalog["exampleRequest"]
request["question"] = "What is the mean queue on held-out traffic?"
with Path("request.json").open("x", encoding="utf-8") as output:
    json.dump(request, output, indent=2)
plan = study.preview(workspace, request)
print(plan["studyId"], plan["workload"], plan["reasons"])
~~~

A request requires `schemaVersion` 1, `target` set to `"local"`, one to six ordered `configs` and a nonempty list of distinct held-out `metrics`. The optional `question` records the research aim. Use `kinds` to check scenario, algorithm, reward and metric combinations. Check `observations`, `rewardOptions`, `dependencies` and `constraints`. A reward available during training may lack a corresponding held-out measurement. Ask the researcher before substituting a measurement or changing the design.

Start each variant from a fresh copy of `template`. Replace the algorithm's parameters with its own catalogue defaults when changing methods. Keep identical ordered policy seeds and training, validation and evaluation traffic seed lists across variants. The three traffic lists must be disjoint. For example, PPO and DQN at each of three demands with five policy seeds make six variants and 30 learners. Pair methods only within comparable conditions.

Review `definition.variants` in order, `changes` relative to the first configuration, warnings, metrics, target, backend, destination and workload. Check the full corrected plan against the previous preview. `locallyRunnable` and `reasons` describe dependency preflight. Corridors and pedestrian networks need SUMO netconvert. Passing preflight cannot guarantee runtime success.

### Check the same experiment in the Workbench

For a comparable GUI plan, choose **Home → Start with demo**, then **Study → Review study**. Match the variants, **Learner seeds** (`policy_seeds`), traffic lists in order, recording policy, workers and exposure. To match the checkout example, first set **Study → Recording → Recording detail** to **off**. A different question, metric or local destination can change the approval even when the simulation settings match.

**Export definition** creates a portable planning document. **Home → Import definition** checks that document on the same package version. A CLI request has its own structure. To preview exported configurations in Python, take the ordered `config` objects from the checked document’s `variants`, supply them as `configs` and specify `schemaVersion`, `target`, `metrics` and the desired worker limit. Review the new preview against the original, including `definition.definitionId`. The portable ID identifies the scientific definition. Only the local preview’s full `studyId` identifies what to approve.

### Planned work and rollout overshoot

`workload.episodes` and `seconds` sum requested training episodes and simulated training seconds over all learners. Variants run in sequence. An optional positive integer `workers` sets the ceiling for simultaneous CPU learners within a variant and defaults to one. The local CPU limit also applies. Review the ceiling before approving. Changing it requires a new approval. `exposure` shows the scientific budget and estimated checkpoint boundaries per variant.

Validation, held-out evaluation and recovery work are additional. The trainer saves after rollout updates. `rolloutEstimates` shows extra decisions and whole extra episodes **per learner** beyond the plan, assuming uninterrupted fixed junction intervals. Other kinds report unknown extras as null. Off-policy collection uses train frequency, while on-policy collection uses rollout length.

Junction configurations can set `environment.signal_timing` with minimum and maximum green, amber and all-red durations in seconds. Existing defaults are 6, 45, 3 and 3 seconds respectively. An explicit null maximum disables forced advance. The optional `environment.fixed_green_s` sets the cyclic reference threshold within the allowed green range. The default threshold is 24 seconds, bounded by any configured maximum. The fixed reference requests changes at decision boundaries and obeys the signal constraints. The queue reference uses the same fixed rule when it falls back to cycling. Review `referenceControls` before approval. Cross-variant contrasts require common signal timing and fixed thresholds. Exact replay of research recordings still requires the default clock.

Junction studies using `algorithm.inputs: raw` can opt into `environment.observation_profile` with `version: 1`, an ordered list of fields and `history` from 1 to 8. Include `remaining_time` for the finite horizon. The preview reports the frame dimensions and order. History repeats the reset observation initially and advances once per decision. Omitting sensors can make the task partially observed. Exact replay refuses these recorded profiles.

Junction studies can opt into `environment.reward_combination` with `version: 1` and two to eight distinct catalogue terms. Each term has a name, a positive finite weight and optional catalogue parameters. Omit the legacy reward selector or use `reward: weighted`. Put parameters in each term and omit `interval_reward`. `rewardControls` shows the resolved coefficients, parameters, equations and required measurements. The runner measures one decision window and sums the weighted scores on that same record without scaling the coefficients. A catalogue term named `queue_sum` uses ending queues. Use `queue_integral` for the sum of one-second queue measurements. Demand-normalized terms require positive demand in every bin. Weighted combinations currently exclude C51 and Rainbow, whose fixed return support needs a separate range review. Exact replay also refuses weighted reward recordings.

Current episodes use an empty start, a fixed scored horizon and an episode-count training budget. A separate traffic warm-up would require a declared loading policy, a separately generated pre-window cohort and a scored departure schedule identical to the matched run. Travel, queues and admission would need an explicit rule for pre-window vehicles still present when scoring starts. Extending the current duration would alter the demand bins. A continuing task or an alternative stop rule also needs an agreed observation clock, scored and actual cutoff accounting, and terminal versus truncated transitions with the correct final observation and bootstrap. These protocols remain unavailable. Learner exploration warm-up remains a separate algorithm setting. Recording frequency is configurable. Automatic eviction of committed evidence is unavailable.

The demo's six episodes and 1 MB recording cap are for a short workflow check. Before extending it, review `training.recording`. In Designer the corresponding controls are under **Study → Recording**. Set **Record every (episodes)** to 1 and **Recording detail** to **research** when you need every training decision in Inspector. Keep the native observation layout.

New research recordings without `training.recording.byte_limit` use the local volume reserve. An explicit cap remains part of the approved configuration. At the process level, `JUNCTIONRL_LOCAL_RESERVE_BYTES` controls the minimum free space on each output and temporary volume. It defaults to 512 MiB and applies even with recording off. The preview checks current headroom separately from the approval. Disk usage can change after preview.

When reopening an older run, final validation can use a different measurement schema from freshly scored checkpoints. Review the mismatch before running `junctionrl validate-checkpoints --run RUN --refresh-final-validation`. This scores existing checkpoints without retraining, derives final validation from those scores and saves previous validation files under `validation-history`. Regenerate the report if you want it to cover the refreshed evidence.

For example, six 108-second episodes at nine seconds per decision request 72 decisions and 648 simulated seconds per learner. A six-step PPO rollout fits exactly. Requesting a batch of 32 with a six-step rollout still leaves only six observations per batch for one learner. Inspect the effective batch and the number of updates separately. A 128-step rollout would add an estimated 56 decisions, including four complete episodes and part of another. Check actual exposure in results. Very short runs can finish before an off-policy learner starts updating.

When all recordings have explicit caps, `workload.recordingBytes` sums the caps over all learners and variants. It is zero with recording off throughout and null if any recording has no explicit cap. Explicit allowances combined must stay within 100 GB. Models, logs, reports and temporary files need additional space. Unknown total bytes and wall time are null. Check disk headroom and use representative local measurements before approving.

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

To follow this job in a browser, open `junctionrl-gui --workspace my-workspace` from the same directory. Choose **Execution** and match the job and current attempt in **Job IDs, timestamps and exit code**. **Inspect study** opens the plan and the available held-out measurements. **Open results** opens readable run evidence. A partial result can describe a learner even when a comparison is unavailable.

Workspaces dispatch approved local attempts in queue order. Reopening the Workbench restarts dispatch of queued attempts. An interrupted active attempt requires explicit recovery. The status response keeps checkpoint counts separate from live learner observations in `progressInfo`. **Learner progress** can advance between saves. A stalled or missing observation warrants a look at **Process logs → Errors** and a status refresh. Only the saved checkpoint defines the recovery point. Use the study CLI or Python to recover externally submitted jobs.

When a saved cap prevents recovery, `junctionrl study copy-without-cap --workspace my-workspace --job JOB_ID` returns a new request linked to the source study. Save the returned JSON under a new name and preview it in the same workspace. Check `sourceStudyId`, disk headroom and the new study identifier before seeking fresh approval. The new study starts from the beginning. The original request, saved checkpoints and recording files stay available.

~~~sh
junctionrl study cancel --workspace my-workspace --job JOB_ID --attempt ATTEMPT_ID
junctionrl study recover --workspace my-workspace --job JOB_ID --attempt ATTEMPT_ID --approve STUDY_ID
~~~

Python exposes `study.cancel(workspace, job_id, attempt_id)` and `study.recover(workspace, job_id, attempt_id, approved_study_id)`.

## Explain verified evidence

Check `complete`, each variant's `verified`, `exclusion`, training exposure, units, learner and traffic coverage, citations and limitations. Cite the study, job, contributing attempt, variant, metric and returned evidence paths and digests. Learner ranges describe observed variation. They provide no confidence interval. Use only returned matched comparisons, with differences computed right minus left. Do not transpose that sign into the Workbench’s learner-minus-reference table or the [Tempe](benchmark-tempe.md) dropout-minus-clean comparison. Report the two operands and units explicitly. Incomplete studies withhold comparisons. Preserve verified partial observations, explain missing evidence and stop after reporting. A proposed follow-up requires a new researcher decision.

## Experimental Google Batch

Read the workspace switch using `junctionrl study batch budget --workspace my-workspace` or `study.batch(workspace, "budget")`. **Settings → Cloud → Allow cloud spending** defaults off, including credit-funded submissions and retries. Local work, offline review, history and cancellation remain available. Switching off leaves running charges possible. Switching on launches nothing. The study client has no setting or price editor.

Use `junctionrl study batch ACTION --workspace my-workspace --request data.json` or `study.batch(workspace, action, data)`. For offline `prepare`, supply the preview's `definition` containing junction variants, a one-based `variant` and the exact Batch `target`. Local approval grants no cloud authority. Review gross estimated cost before credits, assumptions, previous commitments and remaining allowance. An unknown price or zero limit blocks submission. Each attempt requires separate operator approval of the current `budget.approval`. A stale approval must be reviewed again. See [cloud spending controls](cloud-budget.md) for fields, provider actions, reconciliation, verified retrieval and billing limitations. Live Batch remains experimental. Slurm is export only.
