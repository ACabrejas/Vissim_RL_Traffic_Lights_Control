# Record, recover and inspect an online experiment

Every online experiment separates what the controller asks for from what drivers actually see. A **request** is the discrete stage choice returned by the policy. The signal clock checks minimum green, maximum green and clearance timers before deciding which indications appear on the road. A **transition** spans one request together with every second of green, amber and all-red it triggers. An **episode** runs to its configured traffic horizon `duration_s`. A learner gathers transitions into a **rollout** before updating its parameters, and a single rollout can cross more than one episode boundary.

This reference guides you through one short four-episode run with recording enabled, explains how learner choices, request masks and physical-time rewards behave, details what happens during interruption and recovery, and finishes with frozen-policy collection, counterfactual branching and custom provider registration. Four episodes serve purely to verify installation, storage, checkpoints, inference and dataset schemas. They provide far too little evidence to evaluate control quality.

## Start from an editable preset and preview the run

Use the [Tempe i744 benchmark](benchmark-tempe.md) for a pinned SUMO case with conventional references and a matched detector-dropout check.

If you are setting up your first experiment—or scaling up from a smoke test—start from one of the named configurations instead of assembling YAML by hand. Inspect the built-in presets and their stated assumptions first:

```sh
junctionrl preset
```

JunctionRL provides two presets:

- **`demo`** — One CPU PPO learner (`policy_seeds: [11]`), six 108-second episodes on `protected_cross` (`decision_s: 9`, `n_steps: 6`, `batch_size: 6`), one validation draw, two held-out draws, and a 1 MB recording cap. Use it to check the workflow and inspect decisions, not to judge policy quality.
- **`research`** — Three CPU PPO learners (`policy_seeds: [41, 42, 43]`), 64 episodes of 900 seconds (`decision_s: 9`, `n_steps: 128`, `batch_size: 32`), a physical-time `interval_reward` (`objective: queue`, `discount_s: 300`, giving `gamma ≈ 0.9704` and a ~207.9 s half-life), 64 distinct training draws, four validation draws, and eight held-out draws.

Export a preset to a new YAML file (`--output` refuses to overwrite an existing file), edit the settings you want to test, and preview the effective exposure before starting SUMO:

```sh
junctionrl preset demo --output trial.yaml
junctionrl check-config --config trial.yaml --preview
```

Read four parts of the JSON preview before launching:

1. **`exposure.learning`** — Check `rollout_decisions`, `configured_batch_size`, `effective_batch_size`, `first_eligible_training_boundary_decisions`, and `training_calls_per_learner`. With `demo`, one learner runs 72 decisions across 12 training calls (`effective_batch_size: 6`). If you configure PPO with `n_steps: 6` and `batch_size: 32` on this single-environment runner, the preview reports `effective_batch_size: 6` and warns that the rollout produces a smaller minibatch than configured. For off-policy methods, check `zero_training_calls_possible` so a short run does not finish before warm-up ends.
2. **`exposure.training` and `exposure.checkpoints`** — Compare `requested_episodes_per_learner` against `completed_episodes_per_learner` and `overshoot_decisions_per_learner`, and check `checkpoints.boundaries` for partial episodes (for example, `research` saves at rollouts 13 and 38 with `partial_episode_decisions: 64`). When decision count depends on actions (such as `single_cross`), unknown counts stay `null`.
3. **`exposure.discount` and `exposure.reward`** — Confirm whether discounting is `per_decision` (`demo`: `gamma = 0.99`, half-life ~620.7 s at 9 s holds) or `physical_time_linked` (`research`: `discount_s = 300`, half-life ~207.9 s), and confirm the reward's units and aggregation.
4. **`exposure.validation` and `exposure.evaluation`** — Check how many extra episodes validation (including retained checkpoints) and held-out baselines (`fixed` and `queue`) add beyond training. On `research`, 172,800 simulated training seconds are followed by 54,000 validation seconds (with retained checkpoints) and 36,000 evaluation seconds.

Once the preview matches the experiment you intend to run, execute the full local pipeline in a fresh directory:

```sh
junctionrl train --config trial.yaml --run runs/preset-demo
junctionrl validate-checkpoints --run runs/preset-demo
junctionrl evaluate --run runs/preset-demo
junctionrl report --run runs/preset-demo
junctionrl verify-report --run runs/preset-demo
```

Open `runs/preset-demo/summary.md` and `runs/preset-demo/report.html` to read **reported service alongside congestion** (`scheduled`, `inserted`, `arrived`, `not_inserted`, `inserted_without_arrival`, `admission_fraction`, and `completion_fraction`) before interpreting queue or time-loss differences. See [reading the report](reports.md#final-policy-on-held-out-traffic) for the interpretation checks and [benchmarking one learner](performance.md#benchmark-one-learner-before-choosing-a-worker-count) for measured serial timings before scaling up.

Use `--workers` on `train` and `resume` (for example `junctionrl train --config research.yaml --run runs/study --workers 2`) when you have more than one independent CPU learner and headroom to run them in separate processes. The default is `1`. Each worker runs its own simulator and files and does not change how many environments feed a learner's updates. Start with `--workers 1` when checking a new setup or timing one learner.

## Inspect a run's storage

`junctionrl storage --run runs/trial` reports the files and bytes used by models, replay, experience, diagnostics, logs and reports. It can also list TensorBoard event files eligible for removal. Removing those files discards the event history shown in TensorBoard.

To review a cleanup, pass `--select` with exact relative paths from the inspection. The preview shows the affected files and provides a digest. To remove the selected logs, repeat the command with `--approve DIGEST --confirm-delete`. A changed selection or file requires a fresh preview. Wait for the run to stop writing before attempting cleanup.

## Run the four-episode recording exercise

If you completed the [first lesson](first-run.md), keep its `runs/lesson` directory. Skip the installation, training and evaluation block below and substitute `runs/lesson` for `runs/trial` throughout this chapter. You can test recovery on that completed run without repeating training.

For a new exercise, use a separate directory called `runs/trial`. From a source checkout inside a fresh virtual environment, install both the experiment tools and the optional SB3-Contrib provider. On Windows, SUMO runs in-process via `libsumo` by default, so keep one simulation per process. If you plan to run PPO alone, you can omit `advanced`.

```sh
python -m pip install -e ".[experiment,advanced]"
junctionrl algorithms
junctionrl train --config examples/configs/recorded-junction.yaml --run runs/trial
junctionrl validate-checkpoints --run runs/trial
junctionrl evaluate --run runs/trial
junctionrl report --run runs/trial
junctionrl inspect --run runs/trial/policies/15/experience
```

The sample configuration schedules 72 s of arterial traffic on `protected_cross`, which has eight stages and a 9 s decision interval (`decision_s: 9`). Eight decisions complete one episode, and `n_steps: 8` aligns one rollout with each episode so PPO updates once per episode. Policy seed 15 controls learner initialisation and exploration. Training uses traffic seeds 30 to 33, validation uses seed 40, and held-out evaluation uses seeds 50 and 51. No traffic seed switches roles.

Check the JSON printed by `inspect`. It validates every compressed shard, verifies trajectory continuity and metadata digests, and should report **four episodes, 32 transitions and 288 simulated seconds**. Confirm that the printed `profile` (`diagnostic` in `recorded-junction.yaml`) and `scenario` (`protected_cross`) match the configuration you intended to run. A mismatch usually means you pointed `inspect` at an older directory.

## Choose an online learner and input scaling

Set `algorithm.inputs` to `traffic_v1` for fixed, bounded neural-network inputs or to `raw` to keep legacy unscaled observations. Under `traffic_v1`, queue counts `x` are mapped via `x / (5 + x)` so long queues retain their ordering without unbounded magnitudes, junction stage IDs are one-hot encoded and clocks are scaled to fixed bounds. Read [neural network inputs](inputs.md) before comparing new runs with historical results that used `raw`.

Running `junctionrl algorithms` reads the registry in `junctionrl.experiments.algorithms` without importing PyTorch or Stable-Baselines3. It displays each method's action-space support, default parameters and allowed override keys. Remember that a registered optional method still requires installing `junctionrl[advanced]`, otherwise resolving its provider fails with a value error naming that extra.

| Names | Action spaces | Details |
| --- | --- | --- |
| `ppo`, `a2c` | Discrete or joint discrete | Feed-forward actor and value function |
| `trpo` | Discrete or joint discrete | Trust-region policy step and critic fitting |
| `recurrent_ppo` | Discrete or joint discrete | Separate LSTM episode memory during prediction |
| `maskable_ppo` | Discrete or joint discrete | Masks redundant stage requests on the vehicle clock |
| `dqn`, `qrdqn` | Discrete | Scalar or quantile action values |
| `double_dqn`, `dueling_dqn`, `double_dueling_dqn` | Discrete | Separate selection and evaluation, value and advantage heads, or both |
| `c51`, `rainbow` | Discrete | Categorical returns on a configured support (`v_min`, `v_max`, `atoms`) |
| `discrete_sac` | Discrete | Entropy-regularised actor and critics |

Two-stage crossroads and generated junctions expose a single discrete request. Corridors expose a joint discrete request with one integer per traffic light. Passing a single-signal learner such as `dqn` with a `corridor` environment fails immediately during configuration normalisation. The `advanced` extra supplies `trpo`, `recurrent_ppo`, `maskable_ppo` and `qrdqn`. Categorical learners (`c51` and `rainbow`) also validate their return support bounds during normalisation, rejecting `v_max <= 0` for rewards that can be positive and `v_min >= 0` for rewards that can be negative. For the full experiment lifecycle, consult the [training guide](experiments-runner.md).

### Understand what a request mask guarantees

Request masks require vehicle-only timing. If you configure `maskable_ppo` alongside a positive `pedestrians` rate, configuration validation stops with an error because pedestrian calls can pause the vehicle clock during a hold and invalidate the forecast.

For every learner, the stage list defines which requests exist and the signal clock enforces minimum green, maximum green and intergreen clearance. On generated junctions and corridors, `maskable_ppo` evaluates each candidate request on a copy of the vehicle clock over the next hold (shortened when the episode ends within the hold). Whenever two requests produce identical signal indications and committed target stages over that entire hold, the mask keeps one representative. During mandatory green it prefers the current target. At a hard maximum green it prefers an explicit transition over staying on the current stage and triggering the cyclic fallback.

Work through an example with a 6 s minimum green at the instant a new green begins. Under a 3 s hold, every request keeps that green running for all three seconds, so the mask enables only the current stage. Under a 9 s hold, requesting a competing stage starts amber after 6 s, so the mask preserves that competing choice along with its target identity. Repeatedly selecting feasible actions never bypasses the clock.

Every recorded row stores `constraints` at the start of the decision, including `feasible_stages` (stages that can be acted upon immediately), and `executed` showing the real signal intervals emitted. Only masked policies write `action_mask`. On corridors, consecutive slices of that flat boolean list correspond to successive junctions.

### Keep physical time comparable across hold lengths

Generated junctions accept a positive integer `environment.decision_s` (default 3). When you compare two different hold durations, raw per-decision rewards change scale because each step sums over a different number of simulated seconds. The optional `environment.interval_reward` block replaces the native `queue_sum` reward with a physically discounted score sampled once per second inside the hold.

```yaml
environment:
  kind: junction
  scenario: protected_cross
  demand: arterial
  duration_s: 900
  decision_s: 6
  interval_reward:
    objective: squared
    scale: 130
    discount_s: 90
```

Five objectives are supported. `queue` computes the negative sum of lane queues, `squared` computes the negative sum of squared lane queues and `total_squared` computes the negative square of their total. `speed` averages vehicle speed divided by allowed speed across monitored incoming lanes (zero when empty), while `loss` sums the negative fractional speed deficits `max(0, 1 - ratio)`. Treat `loss` as a training proxy because SUMO's full-trip time loss also captures travel beyond the monitored incoming lanes.

For a discount time `T` in seconds and a hold length `d`, sample `k` (counting from zero inside the hold) receives weight `exp(−k/T)`. The wrapper sums those weighted samples and divides by `scale * T`. The runner sets `algorithm.parameters.gamma` to `exp(−d/T)` automatically and rejects an explicit `gamma` that disagrees beyond a relative tolerance of `1e-7`. The hold `d` must also divide `duration_s` evenly so every step matches the weighting horizon. Set GAE, minibatch and rollout lengths separately if your study requires matching them in physical time as well. Recorded rows include `second_scores` and episode histories record `raw_sum`, preserving the unweighted per-second sum. Those aggregates cannot reconstruct every individual vehicle's speed after the run finishes.

## Record training experience

Add a `recording` block under `training` to capture compressed episode trajectories during online learning. Leaving the block out disables trajectory files while keeping `state.json` episode summaries and `diagnostics.jsonl`.

```yaml
training:
  episodes: 4
  policy_seeds: [15]
  traffic_seeds: [30, 31, 32, 33]
  checkpoint_every_episodes: 1
  recording:
    every_episodes: 2
    profile: research
    byte_limit: 1000000
```

Set `every_episodes: 1` to record every completed episode, or `2` to record episodes 2, 4 and so on. Between recorded episodes the runner can use a lighter environment. Some catalogue rewards still need detailed measurements to calculate the reward.

The example uses an explicit recording limit. You can omit `byte_limit` in a new training configuration and rely on volume free-space checks. If you set a limit, it applies to each learner's dataset, including pending and retained discarded files. The allowed range is 65,536 through 100,000,000,000 bytes. The sum of explicit allowances in a single training configuration must stay within 100 decimal GB. The writer also reserves 32,768 bytes within an explicit allowance so it can publish metadata. An existing run keeps its recorded cap on resume.

Allow further space on the run and temporary volumes for model weights, replay, diagnostics and reports. The default local reserve is 512 MiB. Set `JUNCTIONRL_LOCAL_RESERVE_BYTES` before starting the runner to choose a different reserve in bytes. If storage blocks a write, preserve the run directory and review the interruption before resuming. See [resource planning](performance.md) for estimates and the [collection guide](collection.md) for recording profiles.

Files inside `policies/15/experience/` follow the standard compressed [offline dataset format](offline.md). Metadata records the environment, algorithm, training seed, timing dataclass, runtime and a SHA-256 digest of the resolved configuration (`config_sha256`). Episode identifiers follow `<algorithm>:<policy_seed>:<episode_number>`, such as `ppo:15:2`. Each row records `policy_updates` and `policy_decisions` immediately before selecting the action. Epsilon-greedy policies also write `warmup_random` and `epsilon` (reporting `1.0` during initial random warm-up before `learning_starts`). Because a learner can update its weights during an episode, a checkpoint saved afterwards may select different actions from the transitions recorded earlier in that same episode.

### Read optimiser diagnostics

Each learner appends one JSON line per native update block to `policies/<policy seed>/diagnostics.jsonl`. A single update block can span multiple optimisation epochs or gradient steps depending on the algorithm provider, so compare training workloads using `decisions` and simulated seconds alongside `updates`. During off-policy warm-up with zero gradient steps, the file remains empty.

```python
import json
from pathlib import Path

folder = Path("runs/trial/policies/15")
with (folder / "diagnostics.jsonl").open(encoding="utf-8") as stream:
    for line in stream:
        event = json.loads(line)
        print(event["decisions"], event["metrics"].get("train/value_loss"))
```

Every line carries `decisions`, `updates`, `completed_episodes`, `attempt`, `elapsed_s` (within the current attempt) and `metrics`. Resource readings track `resource/training_s`, `resource/decisions_per_s`, `resource/peak_process_bytes` (when available via `resource` on Linux/macOS or `psutil` on Windows) and `resource/peak_cuda_allocated_bytes` on CUDA devices. PPO logs policy loss, value loss, entropy loss, clipping fraction and approximate KL divergence. Recurrent PPO adds sequence-length statistics (`sequence/count`, `sequence/min`, `sequence/max`, `sequence/mean`, `sequence/episode_starts`, `sequence/padding_fraction`). On native `dqn` and `qrdqn`, the first update and every crossing of a multiple of 100 updates also probes up to 32 recent replay observations without disturbing the replay sampler's random state, recording summary percentiles and `probe/quantile_sd` for QR-DQN. That probe reflects only recent traffic and cannot prove value calibration by itself.

Missing keys mean the provider did not supply that scalar for the update. Non-finite values are withheld from `metrics` and listed under `nonfinite` so every JSON line remains strictly finite. Read diagnostics alongside `checkpoint-validation.json` because value-loss error can fall while actual junction queues grow.

## Recover an interrupted run

Continue a stopped run with the same trusted checkout and dependency versions.

```sh
junctionrl resume --run runs/trial
```

You can also run `resume` on a finished directory. If recording is disabled it returns immediately, and if recording is enabled it opens the dataset to commit any episode blocks staged before the process exited, without collecting finished episodes again.

When resuming an incomplete learner, the runner reads `latest.json`, restores the saved weights, optimiser state and replay buffer (for off-policy learners), and resets SUMO to the original traffic seed of the first unfinished episode. If `partial_episode_decisions` is positive, the runner adds it to `discarded_decisions_on_resume` and sets `dones` and `timeouts` to 1 on the last replay-buffer position so n-step replay cannot bridge across the reset. Because the saved policy may already have trained on that interrupted prefix and loading reseeds the learner's random generators, a resumed run can follow a different trajectory from an uninterrupted run.

Recording maintains durability through a `.pending` staging directory inside `experience/`. Episode blocks stay in `experience/.pending/` until the corresponding checkpoint commits. On recovery, the runner compares committed IDs, pending IDs and the expected episode prefix from `state.json`. If a crash occurred after saving the checkpoint and before moving the blocks, `resume` finishes publishing them from `.pending/`. If a crash occurred before saving the checkpoint, uncommitted blocks beyond the committed episode count are renamed inside `.pending/` with a `.discarded` extension. Those `.discarded` files are excluded from ordinary dataset reads, yet they remain on disk and count towards the dataset directory's byte limit. If committed and pending blocks disagree with `state.json` (for example after copying only part of a folder), recovery stops with a value error asking you to restore the matching dataset.

For diagnostics, `resume` truncates `diagnostics.jsonl` to the committed `diagnostic_bytes` offset saved in `state.json` before appending new updates, preventing duplicated update entries from an uncommitted tail. If the file on disk is shorter than `diagnostic_bytes`, recovery refuses to continue. When transferring a run between machines, copy the entire run directory and load checkpoints only from trusted sources because they contain serialised Python objects.

## Collect fresh trajectories from a saved policy

After training finishes, use `collect --checkpoint-run` to record deterministic episodes without updating the policy. Save the sampling settings below as `record.json`.

```json
{"seed": 70, "episodes": 2, "profile": "research", "byte_limit": 1000000}
```

```sh
junctionrl collect --config record.json --checkpoint-run runs/trial --policy-seed 15 --run runs/frozen
junctionrl inspect --run runs/frozen
```

The command loads the environment definition from the training manifest and runs the policy on CPU with deterministic actions, creating fresh recurrent memory and recomputing request masks at every decision. The metadata records `exploration: "deterministic"`, the exact checkpoint name and `checkpoint_sha256` of `model.zip`. If the training run holds more than one learner seed, `--policy-seed` is mandatory. Pass `--checkpoint` followed by an exact directory name from `policies/15/checkpoints/` to sample an earlier snapshot instead of `latest`. Always write to a fresh output directory when switching checkpoints because an existing dataset manifest rejects conflicting metadata.

## Branch from a recorded episode

Counterfactual branching lets you rewind a verified junction episode to a chosen decision boundary and compare alternative stage requests from the exact same microscopic traffic state. This command requires Windows with in-process `libsumo` 1.29.0 and a vehicle-only generated junction using the default timing (`all_red_s=3`, `maximum_green_s=45`) and `queue_sum` reward, such as the four-episode run produced above.

```sh
junctionrl branch --source runs/trial/policies/15/experience --episode-id ppo:15:1 --decision 0 --horizon 14 --all-distinct --run runs/branches
```

Decision indices are zero-based. With `decision_s: 9` and `--horizon 14`, the first decision spans seconds 0 to 9 and the second spans seconds 9 to 14, so the second row lasts 5 s and is flagged as truncated. Passing `--all-distinct` selects one representative request per distinct clock and signal trace over the first hold. To test a specific subset instead, replace `--all-distinct` with `--requests 0 1`.

The command always replays and checks the original recorded request against the reference before exporting branches, failing if they disagree. After the first hold, every continuation follows the remaining requests from the source episode even when altered traffic might have triggered a different feedback choice. The output directory receives the verified source episode, one lineage-linked continuation per selected request and a `source.json` replay recipe. The dataset archive contains the manifest and episode blocks only. Copy `source.json` alongside the archive and check that you can open it before removing the working directory. Without the recipe you can still inspect the rows, but you lose the instructions for reconstructing the trajectory. Positive reward differences mean fewer queued vehicle-seconds than the reference over those matched seconds. Read the [replay checks](reconstruction.md) to understand the boundary between recorded sensor evidence and repeatable microscopic simulation states.

## Extend the runner in Python

To experiment with a custom Stable-Baselines3-compatible learner, register a trusted name in Python before calling `normalize`, `load_config` or reopening a run. Configuration files select registered names only and never import arbitrary module paths from YAML.

```python
from stable_baselines3 import PPO
from junctionrl.experiments.algorithms import register

register("small_ppo", PPO, defaults={"n_steps": 8, "batch_size": 8},
         parameters={"n_epochs", "gae_lambda"})
```

A registered provider must implement the Stable-Baselines3 constructor, callback lifecycle, logger, prediction, `save` and `load` contracts. Off-policy providers must set `off_policy=True` and implement `save_replay_buffer` and `load_replay_buffer`. Restrict `kinds` to the supported action spaces, for example `("single_cross", "junction")` for a single discrete action, and supply the matching policy name through `policy`. The inference adapter recognises SB3-Contrib's `action_masks` argument and `lstm_actor` layout automatically, so other recurrent architectures need a matching adapter.

Process-local calls to `register` live only in the current Python interpreter. For reusable extensions that must also exist inside spawned sweep workers, register the provider from a trusted installed module imported at startup. The shipped example is `junctionrl.online_registry`.

When you need to execute multiple training, evaluation and collection jobs across independent worker processes, continue to [local sweeps](sweeps.md).
