# Changes and migration

## JunctionRL 0.6.0

JunctionRL 0.6.0 refines the local browser Workbench across study authoring, execution monitoring, and evidence analysis while keeping scientific defaults, approvals, and storage rules unchanged.

### Authoring and review

- **Structured forms and section index:** Designer groups settings into semantic sections for **Scenario**, **Controller**, and **Study** (timing, learning, comparison, replication, evaluation, and recording) with a compact section index, local JSON draft import/export, and independent portable `junctionrl-definition.json` imports via **Home → Import definition**.
- **Error summary and stale-revision checks:** Invalid settings appear in a focused summary paired with matching inline messages (**Go to setting**) that open collapsed disclosures and preserve help text, while keeping system failures separate. Reopening a saved draft revalidates against the workspace: clean cached drafts refresh automatically, missing clean drafts show **Draft unavailable**, and dirty conflicts or **Save outcome unknown** offer **Compare with saved draft** to preserve local edits safely.
- **Baseline recap before launch:** **Review & jobs** presents **Study review**'s readable baseline recap with direct edit links alongside resolved JSON, workload budget, capacity checks, source diff, portable definition/plan exports, and explicit local vs. deployment launch handoffs.

### Execution, recovery and Batch review

- **Explicit progress, duplicate protection and states:** **Execution** displays per-seed episode progress against the requested target separately from committed checkpoints, explains `queued`, `waiting`, `stale`, `interrupted`, and `cancelling` states without inferring completion or failure from silence, and provides independent scroll control for output and error log tails. Within one local server, simultaneous confirmations for the same draft/definition accept one job and reject the duplicate with HTTP 409 naming the winning job (**Check job**).
- **Safe cancellation and recovery:** Cancelling a queued or running attempt uses a focus-contained dialog (**Cancel this job?**) showing checkpoint risk and requiring confirmation of the current job identity. Failed jobs link matched causes, logs, and settings; recovery stays limited to unchanged eligible attempts, directs external studies to their own recovery path, and blocks exhausted caps.
- **Offline ZIP and Batch controls:** Changing the scheduler target (Batch or Slurm), variant, or worker settings invalidates any previously prepared offline ZIP. Batch review displays **Saved settings revision** (blocking changed revisions), records exact decimal `archive_generation` strings (`Unknown` for legacy/unversioned receipts) to block silent generation replacement, warns that retrieval can incur transfer charges even with spending off, and keeps local reservation reconciliation, status refresh, cancellation, fresh retry preparation, archive retrieval, verification, trust, and import as distinct actions with **Settings → Cloud → Allow cloud spending** off by default.

### Evidence, curves, inspector and notebook

- **Comparison with configuration context and draw persistence:** **Results** pairs held-out metrics with configuration differences, checks shared traffic and learners, withholds pairing on conflicting digests or scheduled counts (`route_check` in CSV) while allowing provisional differences when digests are absent, preserves the selected held-out draw when following **Inspect** from **Compare** to **Final evaluation**, and retains trade-off axes, filters, coverage checks, and CSV export.
- **Accessible learning curves and decision inspection:** Training vs. validation curves pair charts with textual readings of exact values and spread across narrowed histories; **Inspector** supports keyboard navigation, lane readings, span-first interval citations, automatic `reward_combination` recalculation, and explicit handling of unsupported `observation_profile` or non-research recordings.
- **Provenance-preserving notes:** **Notebook** verifies sources (including single intact copies relocated within the same workspace), reopens cited evidence, appends corrections via **Append entry** / **Append with selected evidence** without erasing prior entries, exports notes via **Export note (JSON) ↓**, and distinguishes storing a proposal (**Propose only**) from creating a draft on acceptance or authorising local work (**Run and report…**).

### Upgrading

Finish or recover active jobs with the package version that started them, then install 0.6.0 in a fresh virtual environment. Existing workspaces, run directories, explicit recording caps, and cloud spending settings remain readable without migration.

## JunctionRL 0.5.0

The Workbench opens on **Home**. Start a demo, choose the research preset, import an experiment definition or continue a saved study. **Studies** includes drafts whose source needs reopening. Existing workspaces and direct links remain usable. No study migration is required.

- Designer takes you from a validation issue to its setting. When comparing decision intervals, check the discount half-life and reference request interval alongside training time.
- Execution separates live activity from saved progress and explains blocked recovery. Results keep the job context and the selected held-out draw across reloads.
- Results separates service and safety readings. Check coverage before comparing learners. Inspector adds keyboard controls and lane readings. Notebook offers ways to recheck citations after moving results.
- Help works by pointer and keyboard. Single-key shortcuts can be disabled under **Settings → Display**.

Follow the [Workbench lesson](gui.md) to practise the end-to-end workflow. Existing job approvals and cloud spending controls still apply.

## JunctionRL 0.4.3

Designer help explains what settings change, including training parameters, traffic seeds, recording and detector dropout. Controller fields distinguish values saved in a draft from algorithm defaults. Clearing an override uses the default again.

Warnings give the affected counts and a next step. For example, a checkpoint warning says how many more decisions must finish before the save and suggests a save interval that lines up with training updates. A repeated-traffic warning says how many distinct seeds to enter to avoid reusing the same arrival schedules. Select **Go to setting** on a warning to edit the relevant field.

## JunctionRL 0.4.2

Batch archive verification now accepts the paired `comparison.csv` when an extended report lists it alongside SVG figures. The archive must include the CSV and its report receipt must contain a matching SHA-256 checksum. Other CSV names and paths in the figure list are rejected.

Workbench import also checks whether each learner can open in the result catalog. Live Batch training verification is pending.

## JunctionRL 0.4.1

### Reference controllers and paired detector dropout

Vehicle-only staged-junction studies with one-second decisions can add Webster, Detector-actuated and Max-pressure references alongside Fixed and Queue. Review the frozen Webster plan and calibration source, actuation gap and detection zone, or pressure movement weights and receiving-lane sensing before running a comparison.

The optional detector-dropout evaluation replaces one incoming-lane queue observation with zero over a repeatable interval. It pairs the learned policy and eligible references with clean runs over the same checkpoint, routes and horizon. Training and checkpoint validation use their ordinary observations.

### Pinned benchmark and offline figure regeneration

The [Sim2Signal Tempe i744 preset](benchmark-tempe.md) provides a bounded example and a 1200-second full-window option. The split uses two training windows, one validation window and three held-out windows from a single authored trace. Its Webster plan was calibrated only on training demand and frozen before evaluation.

With Matplotlib available, `junctionrl report` writes a paired comparison CSV and SVG for the reviewed evaluation protocol. Rebuild them from the saved run evidence and check the report receipt with `junctionrl verify-report`. The Workbench exposes the reviewed settings and matched results for these studies.

### Upgrading an existing workspace

Install 0.4.1 in a fresh environment and finish or recover active jobs with their original installation. Existing study settings retain their Fixed and Queue defaults and existing reports remain readable. The 0.4.0 release had Windows acceptance. Its Linux, Docker and live Batch paths remain unverified.

## JunctionRL 0.4.0

### Compare service alongside congestion

The [report](reports.md#final-policy-on-held-out-traffic) now shows how many vehicles were scheduled, entered and arrived (`scheduled`, `inserted`, `arrived`, `not_inserted`, `inserted_without_arrival`, `admission_fraction`, and `completion_fraction`) for each held-out traffic seed, for the learner and its references, alongside paired entered and arrival SVG plots. A controller can report lower in-network time loss while leaving more vehicles outside the network. Read the service counts before interpreting queue and loss differences. Earlier runs can still be opened; if a measurement was unavailable when the run was recorded, the report leaves it blank.

Checkpoint validation now checks each retained checkpoint against every reserved validation draw. A report with complete local checkpoint history can verify exactly which saved policies contributed to the learning curve. A copy without that history has less evidence, even when its report checksums match.

### Start from a named configuration and preview exposure

`junctionrl preset` lists the `demo` and editable `research` configurations. Export either as YAML (`junctionrl preset demo --output trial.yaml`), edit your settings, and run `junctionrl check-config --config trial.yaml --preview` to inspect effective batch size, rollout overshoot, discount half-life, checkpoint boundaries, and validation/evaluation work before launching SUMO. See the [preset-to-report walkthrough](runner-reference.md#start-from-an-editable-preset-and-preview-the-run). The `demo` preset keeps a small 1 MB recording limit for workflow checks; choose seeds, budget, and outcomes before using `research` for a study.

### Run independent learners concurrently and measure serial parity

`junctionrl train --workers 2` and `junctionrl resume --workers 2` run two independent CPU learners from the same study in separate processes (default `1`). Each learner keeps its own simulator and files, and the worker count does not change how many environments contribute to a learner's updates. Controlled five-pair Windows serial benchmarks on `five_leg` showed comparable serial throughput to 0.3.0 (median wall-time ratio 0.993, range 0.903–1.048); see [resource planning and benchmarking](performance.md#benchmark-one-learner-before-choosing-a-worker-count).

### Six-view Workbench, local queue, storage reserves and Batch safeguards

- **Workbench views & shared preview:** The [graphical workbench](gui.md) organises workflows across **Dashboard**, **Experiment Designer**, **Execution**, **Results**, **Inspector**, and **Settings**, sharing `GET /presets` and `POST /study/preview` with the CLI/Python study interface.
- **Persistent local queue & truthful progress:** Approved local jobs run in queue order, and **Execution** / `junctionrl study status` keep live attempt-scoped learner progress separate from committed checkpoints.
- **Volume reserves & optional recording caps:** New research recordings omitting `training.recording.byte_limit` have no implicit 1 MB ceiling and rely on per-volume free-space checks (`JUNCTIONRL_LOCAL_RESERVE_BYTES`, default 512 MiB on output and temporary volumes, active even with recording off). Existing explicit caps stay intact, and `junctionrl study copy-without-cap` creates a linked copy for fresh review when a saved cap blocks recovery.
- **Reviewed timing & reference overrides:** Protected-junction studies accept opt-in `environment.signal_timing` and `environment.fixed_green_s` under study review (`docs/study.md`).
- **Experimental Batch safeguards:** Batch imports validate versioned report summaries, and local reconciliation is offered only when the current receipt permits (`budget.can_reconcile_locally`), requiring fresh review and approval. Live Batch remains experimental with **Allow cloud spending** off by default.

## JunctionRL 0.3.0

### Working with an external agent

You can give an AI client with terminal or Python access a research question and ask it to prepare a study. The [study interface](study.md) returns the available methods, normalised configurations, workload and an identifier for review. If you change a parameter, ask for a fresh preview. Approve the identifier for the version you intend to run. Your client can follow the job and explain its verified measurements. You choose whether to start another study.

The agent runs in your own client. Give it access only to the files you are willing to share. Keep control of command permissions there, particularly when a client can run arbitrary programs.

### Cloud settings on upgrade

New workspaces and workspaces without a valid setting start with **Allow cloud spending** off. This includes accounts with credits. You can still review a job, check its history or stop a running job. Read [the budget guide](cloud-budget.md) before enabling spending. The experimental Batch operator checks the current setting and the remaining allowance when you submit an approved attempt.

### From a decision to a study

The [workbench notebook](research.md) lets you save a question beside the recorded intervals that prompted it. You can return to the original observations after appending a correction. Its offline comparison helper uses fixed rules to compare decision intervals. It works without an AI client.

**Propose only** is the default. Accepting a proposal saves a new draft and leaves the original intact. **Run and report** authorises a single local CPU investigation. It takes the reviewed settings through training, validation, evaluation and reporting. A further study requires a new instruction. Google Batch and Slurm retain their separate [deployment procedures](deployment.md).

### Bringing earlier work forward

Finish or recover existing jobs with the environment that created them. Install 0.3.0 in a separate environment and open an earlier run in a new workspace. Keep the original folder intact. You need the relevant episode recordings to cite a training decision. An older summary may still be useful for inspection when that evidence is missing. Save the settings you intend to investigate in the new workspace and check the ordered seeds before preparing a proposal.

## JunctionRL 0.2.2

### Upgrading an existing workspace

Finish any local training job with the version that started it. If you need to resume it later, keep that Python environment and the original workspace together. Install 0.2.2 in a separate environment and use a fresh workspace for new studies. You can still [inspect a completed run](gui.md#4-inspect-the-result) from its original directory.

Local workflows keep the same commands. Start the workbench with `--batch-preview` to [review a Google Batch job offline](gui.md#6-preview-one-google-batch-job-offline). Choose one CPU variant, then check the traffic draws, worker resources and storage destination. Reopening the same workspace lets you return to that review. The experimental `--batch-live` option enables provider operations, which can incur charges.

### Recovering a submission or download

The [Python Batch operator](deployment.md) records when it last heard from the scheduler. If the connection drops during submission, keep the original journal and check the recorded attempt before starting another. A lost response can leave a running job behind.

Before downloading, the operator checks the size of the stored archive and identifies the exact version of the object it inspected. The workbench verifies the local archive before making its report and recordings available. Keep the original run if you need to resume training. The inspection copy omits model weights and replay buffers.

### What was verified

The Python `BatchOperator` submitted one collection job to Google Cloud Batch in London (`europe-west2`). The worker collected one episode at `protected_cross`, covering 12 seconds of simulated traffic. The operator retrieved the archive and verified it against the reviewed inputs. This exercise used synthetic traffic and did not train a policy.

The [live browser controls](gui.md#7-use-google-batch-with-explicit-approval) remain experimental. Browser submission was tested with simulated provider responses. See the [deployment guide](deployment.md) for the checks required in your own environment.

## JunctionRL 0.2.1

A comparison can now check whether the controllers received the same scheduled SUMO journeys. Matching traffic seeds alone can hide changes in route generation. Older runs remain readable with less evidence about the traffic they received.

Checkpoint validation now follows the list of checkpoints that training committed. If training stopped between saving a model and publishing its checkpoint, a later validation excludes the abandoned model. Where an older run contains two plausible copies for the same episode, check the original run before removing either copy.

The experimental [Batch operator](deployment.md) introduced a local journal for the reviewed plan and attempt history. Verification in 0.2.1 covered cancellation, uncertain submission and checking returned results through a simulated scheduler.

The [report guide](reports.md) explains how to check a relocated report. New local jobs record the package version used to start them. To resume one after an upgrade, open the workspace with its original package version.

## JunctionRL 0.2.0

The [graphical interface](gui.md) opens in a browser on your own machine. Use it to prepare a study, check the exact training settings, run the variants locally and inspect the recorded results. An existing command-line workflow can continue to use the same YAML files and run directories.

The [deployment guide](deployment.md) explains how to prepare jobs for Google Cloud Batch and Slurm. You can generate the files offline. Submitting them uses your own infrastructure and may incur charges. The 0.2.0 release checks covered plan generation and local execution.

The local execution changes were tested as a 0.1.1 candidate and first published in 0.2.0.

Use [two matched local runs](experiments-runner.md#compare-two-decision-intervals-locally) to check explicit seeds from training through evaluation. The new `junctionrl check-config` command reads training YAML and prints the normalized settings and installed package version before you start a simulator. Count-based sweeps are unchanged.

## JunctionRL 0.1.0

JunctionRL brings the Python tools developed for traffic signal control into a single installable package. The earlier research project was called MLforFlowOptimisation. Its Vissim experiments established the original use case. SUMO now supplies the road models for the worked examples, so you can follow the main route through the manual without a commercial simulator licence.

The release includes thirteen SUMO layouts, pedestrian and vehicle demand, conventional controllers and an experiment runner for discrete signal requests. The runner stores the experiment settings, training histories, checkpoints and evaluation records together. You can also collect decisions under a conventional rule and [inspect them without SUMO](offline.md).

## If you have used the earlier Python package

The distribution was called `rl-tsc` and Python code used `rl_tsc`. The new distribution, import and main command are all `junctionrl`. The public repository starts a new history at version 0.1.0. If you have a checkout of the earlier project, keep it for your existing work and clone the release into a separate directory. Merging the two histories can bring old simulation files back into your working tree.

```sh
git clone https://github.com/ACabrejas/JunctionRL.git JunctionRL-0.2
```

Keep the working environment for your earlier experiments until you have verified the new installation. Installing both distributions into one environment can leave two packages claiming the same import paths and console scripts. Instead, create a fresh virtual environment in the new source directory and follow [the installation steps](first-run.md). If you need to reuse an environment, remove the previous distribution with `python -m pip uninstall rl-tsc` before installing JunctionRL. Check the environment with `python -m pip check`.

| Earlier usage | Use for new work |
| --- | --- |
| `from rl_tsc.dataset import Dataset` | `from junctionrl.dataset import Dataset` |
| `rl-tsc train` | `junctionrl train` |
| `rl-tsc-compare` | `junctionrl-compare` |
| `rl-tsc-corridor` | `junctionrl-corridor` |

Compatibility imports and the three original command names remain available. The earlier two-stage comparison and corridor commands still have their own input formats. A file accepted by one command may describe a different type of experiment from the YAML accepted by `junctionrl train`.

## Check the scale of downstream occupancy

Earlier development builds divided the value returned by SUMO's lane occupancy call by 100. SUMO 1.29 already supplies a fraction. A five-metre car wholly inside a 200-metre lane occupies 0.025 of it. An affected record would show 0.00025. This affects the `downstream_occupancy` reward and downstream measurements saved with the diagnostic profile. Queue lengths and vehicle waiting times use separate measurements.

New collection and training manifests identify the unit with `runtime.lane_occupancy_unit` set to `fraction`. For an earlier local SUMO record without this entry, check the producer version before using occupancy. Keep the original dataset and recompute affected values in a separate analysis. When the old recorder applied the extra division, multiply its stored fractions by 100 and cap them at one before rescoring. A policy trained with the old reward has already learnt at that scale. Start a fresh run to use the corrected measurements. Existing HTML reports and saved records remain readable.

## Reopen a result before repeating it

Start by opening the saved HTML report. Compare the scenario, demand, units and policy identifier with your run manifest. Use `junctionrl inspect --run PATH` on the experience directory to check a dataset. Neither operation requires loading the neural network.

Work on a copy of the run if you need to resume it. Model and replay files can contain executable Python objects, so load only checkpoints from a source you trust. Retain the simulator and learning-library versions from the original run when checking that the same traffic seed gives the same decisions. An import alias can locate a saved Python class but cannot resolve a change in simulator behaviour.

New online configurations default to `algorithm.inputs: traffic_v1`. A new training job started from an old YAML file without this field will pick up that default. To repeat the old input convention set `algorithm.inputs: raw`. Existing policies retain their saved feature extractor. See [the input mapping](inputs.md) for the difference and [checkpoint recovery](runner-reference.md) for the limits of continuation.

## How much support does each workflow have?

A **supported** workflow has a documented route through the release and regression checks. An **experimental** workflow has a narrower evidence base. Recheck its assumptions on your intended layout and simulator version. **Compatibility** means selected components are available to existing users of a different simulator.

| Level | Workflow | Boundary |
| --- | --- | --- |
| Supported | SUMO headless simulation and conventional controllers | Use the declared movement groups, timing rules and vehicle classes. The supplied layouts are synthetic. |
| Supported | PPO, A2C and DQN, training records, evaluation and reports | Check action-space support before moving a policy to a corridor. |
| Supported | Reward calculation, episode recording and offline inspection | Each reward requires its stated measurements. Some records cannot be relabelled. |
| Experimental | Additional online algorithms, batch learners and fitted policy evaluation | Small checks cover training and model storage. Users must establish performance and data coverage for their problem. |
| Experimental | Reconstructing and branching decisions | Use the [verified Windows configuration](reconstruction.md). Check the prefix for every branch. |
| Experimental | Interactive SUMO-GUI playback and cloud recipes | The headless path has broader test coverage. A remote deployment needs its own resource and environment checks. |
| Compatibility | [Vissim](vissim.md) and [UXsim](uxsim.md) | Vissim has mock COM checks. UXsim supplies selected demonstrations of shared interfaces. |

### Platforms and simulator connections

The reference installation uses Python 3.11 with SUMO 1.29.0. On Windows, headless simulation uses libsumo inside the Python process. On Linux the default is TraCI, which communicates with a separate simulator process. The [Windows and Linux test runs](https://github.com/ACabrejas/JunctionRL/actions/workflows/tests.yml?query=branch%3Amain) show which revisions have passed on both platforms. Check the revision you plan to install. The package also has separate Python 3.10 checks for installation and a brief simulation. macOS has no release verification. Interactive SUMO-GUI playback requires its own desktop check.

See [coverage and dependencies](coverage.md) to find the corresponding tests. A successful software test does not establish that a particular controller will perform well under a new traffic pattern.
