# Command and Python reference

Run the examples from the project checkout after completing [installation](install.md). A wheel installation exposes the same commands and Python APIs. The files under `examples` come with the source archive. Give each new configuration a fresh output directory so that its checkpoints, manifests and measurements stay together.

Use this JunctionRL 0.6.0 reference to compare the Workbench and CLI, inspect a saved experiment and connect a Python controller.

## Command index

Every command accepts `--help` to display its exact option names, defaults and permitted values. `junctionrl algorithms` runs without importing optional learning libraries, so you can check registered methods and parameter names even in a minimal environment.

| Command | Inputs | Result |
| --- | --- | --- |
| `junctionrl study` | [Study request and workspace](study.md) | JSON for discovery, review, approved execution, recovery and verified results. The [Batch operator](cloud-budget.md) has separate approval and spending controls. |
| `junctionrl-gui` | See [the workbench](gui.md) | Opens the local workbench. Use `--workspace PATH` to return to [notes, investigations](research.md) and jobs. Use `--batch-preview` for offline review or `--batch-live` for experimental Google Batch operations. |
| `junctionrl-deploy` | See [the deployment guide](deployment.md) | Prepares files for a scheduler without submitting a job |
| `junctionrl preset` | Optional `NAME`, then optional `--overrides JSON_FILE` and `--output NEW_FILE` | Lists preset descriptions as JSON or exports one normalised YAML definition. Use `-` for overrides on standard input. |
| `junctionrl check-config` | `--config FILE`, optional `--preview` | JSON with package version and normalised configuration. Preview adds `exposure` without starting SUMO. Requires PyYAML. |
| `junctionrl storage` | `--run RUN`, optional `--select PATH ...` | Inspects storage or previews cleanup of selected relative paths. Deletion additionally requires the reviewed digest via `--approve` and `--confirm-delete`. |
| `junctionrl algorithms` | No arguments | JSON listing registered online providers, defaults, parameter names and supported environments |
| `junctionrl train` | `--config FILE`, optional `--run RUN` and `--workers N` | Resolved `manifest.json`, per-policy directories and `validation.json` |
| `junctionrl resume` | `--run RUN`, optional `--workers N` | Continues training from the last committed checkpoint in each policy directory |
| `junctionrl validate-checkpoints` | `--run RUN`, optional `--refresh-final-validation` | Per-checkpoint validation scores written to `checkpoint-validation.json` |
| `junctionrl evaluate` | `--run RUN` | Matched final-policy and reference baseline observations in `evaluation.json` |
| `junctionrl report` | `--run RUN` | `summary.md`, `report.json`, `report.csv`, offline `report.html` and optional SVG figures |
| `junctionrl collect` | `--config FILE --run DATA`, optional `--checkpoint-run RUN`, `--policy-seed` and `--checkpoint` | Recorded complete episode blocks and integrity summary |
| `junctionrl inspect` | `--run DATA` | Offline checksum verification, counts and dataset metadata |
| `junctionrl branch` | `--source`, `--episode-id`, `--decision`, `--horizon`, `--run`, optional `--byte-limit`, plus `--all-distinct` or `--requests` | Verified counterfactual trajectories and `source.json` in the supported configuration |
| `junctionrl-compare` | Optional `--scenario`, `--demand`, `--eval-seeds`, `--eval-seconds` and `--output` | Matched `fixed_time` and `longest_queue` comparison JSON |
| `junctionrl-corridor` | Optional `--scenario`, `--demand`, `--seeds`, `--seconds`, `--spacing`, `--policies`, `--offsets`, `--model`, `--trace` and `--output` | Corridor measurements and optional one-second plot traces |
| `python -m junctionrl.watch` | Optional `--policy`, `--run`, `--policy-seed`, `--checkpoint`, `--scenario`, `--demand`, `--pedestrians`, `--composition`, `--duration`, `--seed`, `--speed`, plus `--gui` or `--headless` | Headless replay JSON or live SUMO GUI playback |
| `python -m junctionrl.sweep` | Positional JSON `config` and optional `--workers` | Independent spawned tasks, `sweep.json` and `summary.json` |
| `python -m junctionrl.estimate` | `--report`, `--scenario`, `--existing-gb`, optional `--profile`, `--episodes`, `--workers`, `--worker-efficiency`, `--temporary-gb` and `--limit-gb` | Runtime and decimal-GB storage projection |
| `python -m junctionrl.experiments.dashboard` | `--runs` with one or more completed run directories and `--output` | Standalone HTML dashboard and paired CSV summary |

Training reads YAML configuration files, while collection and sweeps read JSON. If you omit `--run` on `junctionrl train`, the runner writes under `runs/<config name>`, where `<config name>` is the stem of the YAML file. Passing `--checkpoint-run` on `junctionrl collect` records episodes using a trusted local policy checkpoint, and `--policy-seed` is required whenever that training run contains more than one learner seed. Supplying `--policy-seed` or a non-default `--checkpoint` without `--checkpoint-run` raises an error immediately so a baseline collection can never silently ignore a policy flag.

Two command-line workflows enforce strict safety checks before launching SUMO. `junctionrl branch` accepts either `--all-distinct`, which picks one request per distinct signal-clock trajectory over the decision hold, or explicit `--requests` identifiers. Choosing both fails argument parsing, and the source request must reproduce the recorded trajectory exactly before any branch dataset is written. `python -m junctionrl.sweep` validates task identifiers, rejects overlapping seed definitions inside individual training configs and checks that combined per-task byte limits remain within 100 GB (100,000,000,000 bytes).

Leave `manifest.json` unchanged once a training run has started. Every subsequent `resume`, `validate-checkpoints`, `evaluate` and `report` call validates the run directory against that manifest and acquires an exclusive file lock (`.lock`) so concurrent commands cannot corrupt checkpoints. Only load checkpoints and replay buffers from trusted local sources because those archives can contain serialised Python objects. If a command reports a missing optional library such as `gymnasium`, `stable_baselines3`, `torch`, `yaml` or `tensorboard`, install `junctionrl[experiment]` for the training stack or `junctionrl[advanced]` for `sb3-contrib` algorithms.

## Compare a Workbench review with the CLI

Save the reviewed YAML for one variant as `variant-1.yaml`. The following commands inspect settings without submitting a job.

```sh
junctionrl preset
junctionrl check-config --config variant-1.yaml --preview
```

Compare the CLI's `config` and `exposure` with the same Workbench variant in order. Workbench review returns arrays of YAML and exposure per variant, plus separate observation and reward details. The CLI preview models a fresh uninterrupted run. It does not check local job readiness or authorise execution. Preserve the exact YAML bytes in an existing job. Re-exporting the same configuration with different formatting can change its digest.

Workbench applies additional learner checks. For example, with PPO advantage normalisation enabled, it rejects `n_steps: 1` or `batch_size: 1`. The YAML normaliser can accept these values. Use at least two for both settings in this mode. If the batch exceeds the rollout, inspect `exposure.learning.effective_batch_size` and `exposure.warnings` before proceeding.

For preset overrides, nested mappings merge and lists replace the entire list. Switching algorithms clears the old algorithm parameters first. Changing episode count alone preserves the preset's traffic seeds, recording limit and checkpoint interval. Review [the long-run example](experiments-runner.md#check-a-long-five-leg-ppo-run-before-starting) before scaling a demo.

Local Workbench jobs use CPU and process variants in sequence. The runner defaults to one worker. `--workers N` on `train` or `resume` schedules independent policy seeds concurrently, up to the learner count. The request must fit the logical CPUs available to the process. More than one effective worker requires `algorithm.device: cpu`. A single learner still has one simulator. Worker count is a separate execution option, so specify it again for CLI recovery.

If checkpoint validation disagrees with cached final scores, investigate the mismatch before requesting `--refresh-final-validation`. The flag saves existing validation files under `validation-history/<id>/` and rebuilds final validation from the newly scored final checkpoints. Workbench execution runs ordinary checkpoint validation without this override.

## Inspecting options from the terminal

Before committing to a long run, verify the registered algorithms and inspect the exact flags accepted by `junctionrl train`. These commands return immediately without starting SUMO or allocating simulator files.

```sh
junctionrl algorithms
junctionrl train --help
```

The first command prints a JSON object keyed by algorithm name. Every built-in and optional provider registered during import (`ppo`, `recurrent_ppo`, `maskable_ppo`, `a2c`, `trpo`, `dqn`, `qrdqn`, `double_dqn`, `dueling_dqn`, `double_dueling_dqn`, `c51`, `rainbow` and `discrete_sac`) carries `"level": "research"`, whereas any custom provider you register afterwards through `experiments.algorithms.register` carries `"level": "experiment"`. Reading `kinds` tells you whether a method supports `single_cross`, `junction` or `corridor` layouts, and reading `parameters` prevents typos in your YAML file before training begins.

## Python entry points

When you build a custom controller, write an analysis script or integrate an external learner, import the public modules under `junctionrl` directly. The table summarises each module's core symbols and runtime contract as implemented in `src/junctionrl`.

| Import from `junctionrl` | Object | Contract |
| --- | --- | --- |
| `simulators.sumo` | `make_env` | Select `SingleCrossEnv`, `JunctionEnv` or `CorridorEnv` by scenario name and return a context-managed environment |
| `junction_env` | `JunctionEnv` | Request one discrete stage every `decision_s` seconds (default `3`), observe per-lane queues and five clock features, defaults to `protected_cross`, `duration=900` and `StageTiming(all_red_s=3, maximum_green_s=45)` |
| `stages` | `StageClock`, `StageTiming` | Advance one signal second with minimum green (`6` s default), amber (`3` s default), all-red (`2` s default) and optional `maximum_green_s` (`None` default) |
| `demand` | `PROFILES`, `DemandProfile` | Hourly integer arrival rates (`0` to `3600`) across equal time bins in north, east, south, west order |
| `reward_catalog` | `REWARD_CATALOG`, `validate_reward`, `score_reward`, `score_composite` | Validate and evaluate named reward definitions against available measurement fields |
| `collection` | `collect`, `collect_checkpoint` | Record complete episodes atomically for `fixed`, `queue`, `random`, a callable controller or a trusted local checkpoint |
| `dataset` | `Dataset`, `DatasetWriter` | Stream, checksum-verify, archive or write compressed episode blocks. Direct writer construction defaults to 1,000,000,000 bytes. Pass `None` for no explicit cap or an integer from 65,536 to 100,000,000,000 bytes. |
| `offline` | `OfflineData` | Combine directories filtered by exact metadata, select families, inspect reward availability, split families and project observations (`recorded`, `queues`, `queue_presence`, `queues_stage`) |
| `batch_learning` | `fit`, `load` | Fit CPU discrete offline models (`bc`, `fqi`, `cql`, `bcq`, `iql`, `fqe`) and restore saved weights with `weights_only=True` |
| `experiments.algorithms` | `REGISTRY`, `register` | Register a trusted SB3-compatible provider before normalising a config or loading a run |
| `experiments.presets` | `list_presets`, `get_preset`, `dump_config` | Inspect preset descriptions, resolve nested overrides and export YAML |
| `experiments.config` | `load_config` | Parse a YAML file and return a normalised, JSON-compatible configuration dictionary |
| `experiments.exposure` | `exposure(config)` | Calculate the CLI preview from a normalised configuration |
| `experiments.runner` | `train`, `resume`, `validate_checkpoints`, `evaluate` | Create, continue, score checkpoints on validation traffic and evaluate a run directory |
| `experiments.reporting` | `report` | Check that `evaluation.json` matches the latest checkpoints before writing paired reports and figures |

Notice the subtle default difference between `StageTiming()` and `JunctionEnv()`. Constructing `StageTiming()` directly uses `all_red_s=2` and `maximum_green_s=None`, whereas `JunctionEnv` constructs `StageTiming(all_red_s=3, maximum_green_s=45)` by default. When comparing a standalone `StageClock` calculation with a recorded junction run, read the timing dictionary from `manifest.json` or the dataset metadata to confirm every clearance and maximum-green duration matches.

For a callable controller passed to `collect`, keep your learning library outside the signal clock. Your callable receives a copy of the observation array and returns one valid discrete request at each decision boundary. On a corridor environment it returns one request per signal. `collect` requires a `provenance` dictionary containing at least a non-empty `name` whenever you pass a callable, so recorded datasets always identify which code generated the traffic decisions. Stateful or recurrent policies must initialise their memory at the start of every new episode in a separate invocation.

If you extend the online runner with a custom algorithm, call `experiments.algorithms.register` before calling `load_config` or opening a run. Configuration files store algorithm names as strings and never import arbitrary Python paths directly, which keeps manifests auditable across machines. The runner also reserves `env`, `policy`, `seed`, `device` and `tensorboard_log`, so `register` raises `ValueError` if your allowed parameter set attempts to claim any of those names. Follow the [controller example](first-contribution.md) and the [runner reference](runner-reference.md) before registering a new provider.

### A two-stage controller without Gymnasium

Use `from junctionrl.sumo import Observation, SingleCross` for a controller operating directly on four approach counts. Enter `with SingleCross(seed=1001, duration=120) as env` and call `env.observe()` for the initial `Observation`. Choose a stage from `obs.queues` and `obs.stage`. After `outcome = env.step(stage)`, read `outcome.observation` and `outcome.reward`. Stop when `outcome.done` is true. The [custom reward example](rewards.md) runs the entire loop and checks the calculation against a queue that actually formed.

## Worked example using `make_env`

The snippet below creates a `protected_cross` environment through `make_env`, overrides the episode duration and decision interval to match the exercise in [first-run.md](first-run.md), inspects the clock constraints before acting and executes one decision step.

```python
from junctionrl.demand import PROFILES
from junctionrl.simulators.sumo import make_env
from junctionrl.stages import StageTiming

timing = StageTiming(minimum_green_s=6, amber_s=3, all_red_s=3, maximum_green_s=45)
with make_env(
    "protected_cross",
    duration=72,
    decision_s=9,
    demand=PROFILES["arterial"],
    timing=timing,
) as env:
    obs, info = env.reset(options={"sumo_seed": 40})
    constraints = env.decision_constraints()
    mask = env.request_mask()
    action = env.baseline("fixed", obs)
    next_obs, reward, ended, cutoff, step_info = env.step(action)
    print("Start (s):", info["sim_time_s"], "End (s):", step_info["sim_time_s"])
    print("Duration (s):", step_info["step_duration_s"], "Constraints:", constraints)
    print("Mask length:", len(mask), "Request:", action, "Reward:", reward)
```

Running that snippet in the project virtual environment printed the following output.

```text
Start (s): 0 End (s): 9
Duration (s): 9 Constraints: [{'stage': 2, 'target': 2, 'green': 0, 'clearance': 0, 'feasible_stages': [2]}]
Mask length: 8 Request: 2 Reward: 0.0
```

At time zero stage 2 has just begun its green period (`green` equals `0`), so `feasible_stages` contains only `[2]` until the six-second minimum green completes.

Using a `with` statement ensures `close()` runs even if an exception interrupts the episode. Inside `JunctionEnv`, `close()` tears down the temporary directory and disconnects SUMO cleanly, and at the final second of an episode `step` disconnects SUMO first so `trips.xml` finishes flushing before trip metrics are parsed. Calling `decision_constraints()`, `request_mask()`, `baseline()` or `step()` prior to `reset()` raises `gymnasium.error.ResetNeeded`. Passing a boolean or an out-of-range integer to `step()` raises `ValueError`, and calling `request_mask()` with pedestrian traffic enabled (`pedestrians > 0`) raises `ValueError` because request masks currently cover vehicle-only timing.

When reading `step_info["step_duration_s"]`, remember that the final step of an episode may be shorter than `decision_s` if `duration` is not an exact multiple of `decision_s`. Reward values accumulated across that step reflect the actual `step_duration_s` simulated seconds, so always check `step_duration_s` alongside `reward` when comparing individual transitions.

## Trace the data

A training directory passed to `junctionrl train` stores `manifest.json` at its root, recording the schema version, normalised configuration, runtime package versions and optional source revision. Each policy seed writes under `policies/<policy_seed>/`, where `latest.json` points to the newest committed folder inside `checkpoints/`. Each checkpoint directory (`episode-XXXXXX-<id>`) holds `model.zip`, `state.json` and, for off-policy learners, a gzip-compressed replay buffer named `replay.pkl.gz`. When `training.recording` is enabled, each policy directory also writes an `experience/` dataset folder. Subsequent commands add `validation.json`, `checkpoint-validation.json`, `evaluation.json`, `report.html`, `report.csv`, `report.json`, `summary.md` and optional SVG figures (when `matplotlib` is installed) at the run root.

A recorded experience directory is an independent, portable dataset. `DatasetWriter` commits each episode atomically as a `<sha256>.episode` file compressed with zlib level 6 alongside a digest-verified `manifest.json` (version 2). You can copy or share that directory, or bundle it with `Dataset.archive` into a ZIP containing a `SHA256SUMS` inventory, and inspect it with the core standard-library reader without importing PyTorch or loading any learner archive. `batch_learning.load` restores offline model checkpoints on CPU with `weights_only=True`, keeping offline inference separated from pickled SB3 state.

If `junctionrl report` rejects a run directory with a message stating that checkpoints changed, re-run `junctionrl evaluate` on that directory so `evaluation.json` reflects the current `latest.json` pointers. Likewise, `junctionrl.experiments.dashboard` checks `checkpoint-validation.json` against `evaluation.json` and refuses stale checkpoint scores.

To move deeper into specific interfaces, consult the [reward reference](reward-reference.md) for measurement fields and equations, [offline learning](batch-learning.md) for terminal handling and dataset splits, and the [runner reference](runner-reference.md) for every YAML setting. For unsupported simulator operations and backend boundaries, see [Vissim](vissim.md) and [UXsim](uxsim.md).
