# Diagnose setup, training, evaluation and replay errors

When a simulation or training run stops unexpectedly, begin with the first error message and confirm which Python interpreter and checkout are active. Guessing at a fix often hides the original cause or risks overwriting evidence you still need. Keep the existing run directory intact, avoid bypassing integrity checks and work through the section below that matches what you saw.

## Command missing or pointing at the wrong checkout

A shell can have more than one Python installation on its search path, so running `junctionrl` may invoke an older environment or fail to locate the command altogether. From the directory containing `pyproject.toml`, print both the interpreter path and the imported package location.

```sh
python -c "import sys, junctionrl; print(sys.executable, junctionrl.__file__)"
python -m pip show junctionrl
```

Both outputs should point inside the virtual environment and checkout you intend to use. Whenever the shell selects another Python, call the environment's executable directly (for example `.\.venv\Scripts\python.exe` on Windows or `.venv/bin/python` on Linux). After switching to a newer checkout or editing extras, reinstall the matching extra in that same environment before re-running your command.

## SUMO opens a window or asks for network access

JunctionRL selects `libsumo` on Windows and `traci` on Linux by default. The `RL_TSC_BACKEND` environment variable controls this choice. Other operating systems also default to `traci`. We have no release checks for macOS. Because `traci` launches SUMO as a separate process communicating over a local socket, firewall software sometimes raises a network prompt. Keep firewall protections enabled. On Windows, headless runs avoid that separate socket process by using in-process `libsumo`. In PowerShell, set the backend explicitly before invoking Python.

```powershell
$env:RL_TSC_BACKEND = 'libsumo'
```

If a visual window opens when you expected headless execution, verify that the command omits `--gui`, because `junctionrl.watch --gui` explicitly switches to `sumo-gui` over `traci` regardless of `RL_TSC_BACKEND`. When running multiple headless simulations in parallel under `libsumo`, give each simulation its own Python process. `src/junctionrl/sumo.py` checks `libsumo.isLoaded()` and raises a `RuntimeError` if a second simulation attempts to open inside the same process.

## Import error for an optional learning library

Core dataset inspection works with the base `junctionrl` package, while simulator and learning features live in optional extras declared in `pyproject.toml`. Missing `gymnasium`, `numpy`, `stable_baselines3`, `torch`, `yaml` or `tensorboard` usually means the environment lacks `.[experiment]`. The four SB3-Contrib providers (`trpo`, `recurrent_ppo`, `maskable_ppo` and `qrdqn`) require `.[advanced]`. PyTorch offline training methods require `.[batch]`, and the default repository `Dockerfile` omits all three of those extras beyond `.[experiment]`.

Running `junctionrl algorithms` reads registry metadata from `src/junctionrl/experiments/algorithms.py` and `src/junctionrl/online_registry.py` without importing PyTorch or SB3-Contrib. Seeing a method listed there therefore confirms that the name is registered, while loading or training it still requires the matching optional extra. Run `python -m pip check` to catch broken dependency versions, and restart any running Jupyter kernel after installing or upgrading packages so Python loads the fresh modules.

## Simulator rejects a stage, mask or loaded model

Before loading a saved model into an environment, compare `manifest.json` against the target environment's action space, stage order, observation length and signal timing. Two layouts can assign different physical movements to the same numeric stage index, so running a checkpoint trained on one layout inside another produces nonsensical switching even when the vector lengths happen to match.

Action spaces also restrict which learners can train on a given layout. Two-stage crossroads and generated junctions accept a single discrete stage request. Corridors expose a joint discrete vector with one integer per traffic light. Single-signal learners such as `dqn`, `qrdqn`, `double_dqn`, `dueling_dqn`, `double_dueling_dqn`, `c51`, `rainbow` and `discrete_sac` raise a validation error during configuration normalisation if paired with a `corridor` environment. Request masks carry their own boundary. Selecting `maskable_ppo` alongside a positive `pedestrians` rate fails validation because pedestrian calls can pause the vehicle clock during a hold. For recurrent or masked checkpoint playback, always use the runner's inference path documented in [watching a SUMO controller](watch.md).

## Reward calculation fails or misses inputs

When rescoring recorded data with `junctionrl.reward_catalog`, check every field name and parameter against the [reward reference](reward-reference.md). Catalogue equations can require pedestrian counts, downstream lane readings or values from the preceding interval, along with strictly positive denominators and explicit reward parameters. Missing sensor columns cannot be reconstructed afterwards from a scalar reward value. Keeping the original compressed experience dataset lets you test alternative definitions whenever the required measurements were captured during collection.

## Training stopped or left a locked directory

Start by inspecting `manifest.json` and `policies/<seed>/latest.json` inside the run directory. The commands `train`, `resume`, `evaluate`, `report` and `sweep` acquire an operating-system lock file named `.lock` using `msvcrt` on Windows or `fcntl` on POSIX (`src/junctionrl/experiments/storage.py`). If another command is still active on that directory, wait for it to finish and release the lock. An interrupted process releases its OS lock automatically.

For a stopped training run, continue with the exact matching checkout and dependency versions.

```sh
junctionrl resume --run RUN
```

Review [runner recovery details](runner-reference.md) before judging the resulting curve. An unfinished episode starts again with the same traffic seed. Its earlier decisions do not count towards a completed episode or a published trajectory. Their number appears in `discarded_decisions_on_resume`. An off-policy learner retains those transitions in replay and marks the interruption as a boundary. It can therefore sample the early part of that traffic sequence more often. Restoring the model also reseeds the learner, so keep the interruption record when comparing runs. Uncommitted episode blocks remain in `experience/.pending/` until the next checkpoint commits, and abandoned blocks are renamed with a `.discarded` suffix that still counts towards the dataset `byte_limit`. If `diagnostics.jsonl` is shorter than the committed `diagnostic_bytes` offset in `state.json`, or if committed and pending shards disagree with the saved episode prefix, recovery halts deliberately. Treat a failed SHA-256 checksum or metadata mismatch as evidence of a damaged or partial copy, and inspect the archive or original producer. Never bypass an integrity check.

For an interrupted standalone collection job, repeat the exact same `junctionrl collect` command so it skips committed episode IDs and fills missing sequential seeds. For an interrupted multi-task sweep, repeat `python -m junctionrl.sweep` with the identical plan and root as explained in [local sweeps](sweeps.md).

## Report is missing a curve or shows undefined metrics

Optimisation curves in `policies/<seed>/diagnostics.jsonl` begin only after the learner performs an actual optimiser update. During an off-policy warm-up period before `learning_starts` is reached, zero gradient steps occur and `diagnostics.jsonl` remains empty. Check the training budget against `n_steps` or `learning_starts`, then inspect the JSON lines and recorded keys in `diagnostics.jsonl`. If a provider emits NaN or infinity, `src/junctionrl/experiments/diagnostics.py` withholds that key from `metrics` and lists it under `nonfinite` so every line remains valid JSON. A policy with no retained optimiser history can still report episode metrics.

On the traffic side, `mean_arrival_time_loss_s` and `mean_arrival_wait_s` return `None` when zero vehicles complete their trips before the episode ends, which leaves arrival-based averages undefined. Finally, if `junctionrl report` reports that checkpoints changed, `latest.json` has moved ahead of `evaluation.json`, so run `junctionrl evaluate --run RUN` again before regenerating the report.

## Queues look shorter while fewer vehicles arrive

A falling queue count inside a junction can hide upstream blocking. Recall the fairness check from [foundations](foundations.md) and examine `scheduled`, `inserted` and `arrived` counts together before declaring an improvement. If a controller starves one approach while clearing another, queues can back up to the entry edge and prevent scheduled vehicles from entering the network at all. Inspect waiting time before entry, vehicles remaining at the horizon and per-approach statistics alongside a matched replay before attributing a lower mean queue to better control.

## Replay or counterfactual branch diverges

Verified replay and branching require Windows, in-process `libsumo` 1.29.0, cars only, zero pedestrians, default signal timing and unmodified stage sets. Calling replay functions on Linux `traci` raises a `RuntimeError`. When a qualified Windows replay diverges, compare the simulator version, platform, network and route SHA-256 hashes, demand sequence, controller state and signal timing against the source recipe. Start by inspecting the first divergent second, leaving the final episode score for later, because small insertion shifts propagate rapidly across downstream queues. Whenever the reference continuation fails to reproduce every recorded field, exclude alternative branches built from that fork and follow the verification procedure in [replay and branching](reconstruction.md).

## Report a problem cleanly

When opening an issue or asking another engineer to reproduce a failure, include a minimal configuration, installed package versions, operating system, Python version, `RL_TSC_BACKEND` value, expected outcome and the very first failing step. Attach the traffic seed and learner seed whenever the behaviour depends on a simulation or rollout. Remove access tokens, machine-specific account paths and private traffic data before sharing any file, following [contributing](../CONTRIBUTING.md). For sizing or platform boundaries behind a failure, revisit [resource planning](performance.md) or [cloud options](cloud.md).
