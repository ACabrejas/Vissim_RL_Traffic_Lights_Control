# Run and save a training experiment

Suppose you want to compare a learned signal controller against two rule-based baselines across three independent learner initialisations. Running a Python script in memory would lose progress if the process stopped after two hours, and ad-hoc command arguments would make it easy to reuse a traffic schedule by mistake. The JunctionRL experiment runner stores the resolved configuration, traffic seeds, model checkpoints, optimiser diagnostics and evaluation results in a single directory so the entire study can be audited, resumed and summarised with the `junctionrl` command.

This chapter walks through one saved training run from configuration through validation and held-out evaluation. When you are ready to record decision-by-decision experience, inspect recovery mechanics in detail or collect data from a frozen checkpoint, move to the [runner reference](runner-reference.md). When you need to run several independent jobs side by side, continue to [local sweeps](sweeps.md).

## Prepare the environment and choose a workload

Install the experiment extra inside an active virtual environment in the repository root.

```sh
python -m pip install -e ".[experiment]"
```

The three sample configurations in the table below each request 1,500 completed training episodes per policy seed. On three learners that equals 4,500 full episodes of simulated traffic, which is a substantial workload meant for a real study. If you only want to verify that training, saving, recording and reporting work on your machine, start with the four-episode, 72-second exercise in the [runner reference](runner-reference.md) using [recorded-junction.yaml](../examples/configs/recorded-junction.yaml).

| Configuration | Environment | Algorithms |
| --- | --- | --- |
| [Single Cross](../examples/configs/single-cross.yaml) | `single_cross` and the other registered two-stage layouts (`short_blocks`, `right_turns`, `arterial_lanes`) | [13 online methods](methods.md) |
| [Protected Cross](../examples/configs/protected-cross.yaml) | `junction` (`urban_t`, `arterial_cross`, `protected_cross`, `skewed_arterial`, `five_leg`) with a discrete choice among permitted green stages | [13 online methods](methods.md) |
| [Corridor](../examples/configs/corridor.yaml) | `corridor` (`tee`, `pair`, `arterial3`, `short_pair`) with one stage request per junction | `ppo`, `a2c`, `recurrent_ppo`, `maskable_ppo` and `trpo` |

### Check a long five-leg PPO run before starting

For JunctionRL 0.6.0, save the reviewed variant YAML and run `junctionrl check-config --config five-leg.yaml --preview`. Compare its `config` with the reviewed variant, including ordered seed lists, demand, signal timing, observation inputs, reward, discount, recording and PPO parameters. The Workbench checks the saved YAML digest and compares its resolved configuration with `manifest.json` when continuing a job. Use the same package version throughout.

For example, assume one learner, `junction` / `five_leg`, 1,500 episodes of 3,600 seconds, a nine-second decision interval and PPO with `n_steps: 128` and `batch_size: 32`. These are example settings. Read the actual values from your preview.

| Preview field under `exposure` | Expected value for this example |
| --- | --- |
| `episode.decisions` | 400 requests per episode |
| `training.requested_simulated_s_per_learner` | 5,400,000 simulated seconds |
| `training.requested_decisions_per_learner` | 600,000 decisions |
| `learning.training_calls_per_learner` | 4,688 complete rollouts followed by updates |
| `training.overshoot_decisions_per_learner` | 64 additional decisions, or 576 simulated seconds in the next episode |

The estimate assumes uninterrupted training. Check the last entry of `exposure.checkpoints.boundaries` against the published state after training. Budget separately for final validation, validation of **every** retained checkpoint including the final one, and held-out evaluation. With 15 checkpoints and four validation seeds, the four-command sequence below runs 4 + 60 validation episodes per learner.

Changing only the scenario, duration and episode count in the demo leaves six training traffic seeds cycling in order, a save threshold every two episodes and a 1,000,000-byte recording cap per learner. Review `training.repeated_requested_episodes_per_learner` under `exposure`. To disable experience recording, omit `training.recording`. To keep recording without an explicit cap, omit only its `byte_limit`. An exhausted cap requires a fresh reviewed definition to change it. Preserve the original run. See [disk and progress diagnostics](diagnostics.md#budget-time-memory-and-disk-space).

### Run the protected-cross example

Run a saved experiment with these four commands. If you omit `--run` on `train`, the runner defaults to `runs/<configuration filename stem>`, so passing `examples/configs/protected-cross.yaml` would write to `runs/protected-cross`.

```sh
junctionrl train --config examples/configs/protected-cross.yaml --run runs/protected-cross
junctionrl validate-checkpoints --run runs/protected-cross
junctionrl evaluate --run runs/protected-cross
junctionrl report --run runs/protected-cross
```

If training stops part-way through, continue the same directory with `junctionrl resume --run runs/protected-cross`. A resumed command ignores external YAML files and reads the resolved configuration stored inside `manifest.json`. Attempting to call `train` on a directory that already holds any file other than `.lock` raises a value error to prevent accidentally overwriting prior evidence. Likewise, calling any writer command while another process holds the operating-system lock on `.lock` fails immediately with a runtime error stating that another command is writing to that directory.

## Configure the road, baselines and algorithm

Every experiment YAML file requires five top-level sections. These are `environment`, `algorithm`, `training`, `validation` and `evaluation`. Setting `environment.kind` selects the simulator wrapper and `environment.scenario` chooses a matching layout. The `duration_s` field sets the episode horizon in simulated seconds as a positive integer.

For `demand`, pass a built-in profile name (`balanced`, `arterial`, `tidal`, `near_saturation` or `overnight`) or a mapping with equal-length lists of hourly integer arrival rates from 0 to 3,600 for `N`, `E`, `S` and `W`. The environment turns each hourly rate into per-second departure draws using the episode's traffic seed. Single Cross and Junction keep their native `queue_sum` and `queue_squared` rewards, while Corridor keeps `network` and `local`. All three environments also accept [catalogue rewards](rewards.md) when the environment supplies the required physical measurements. Use `reward_parameters` for thresholds and weights on parameterised catalogue rewards. Passing `reward_parameters` alongside a native reward raises a configuration error. On Corridor layouts, `focus_junction` selects the zero-based junction index for `local` rewards and `spacing_m` sets the distance between signals, which must be at least 25 metres.

On generated junctions, `stage_indices` optionally names an ordered subset of at least two distinct stage indices. The runner checks that the chosen stages collectively serve every controlled vehicle movement, so you cannot accidentally drop a turn movement and trap vehicles permanently. Both the learned policy and the two baselines inherit the exact same stage subset and signal timing. With all stages enabled, the fixed baseline follows the layout's predefined service cycle and the queue baseline requests the stage serving the largest total incoming lane queue. On Single Cross and Corridor, the fixed baselines follow the existing signal plans and the queue baselines request the busier axis at each controlled signal.

Select `algorithm.name` from [the method reference](methods.md). Running `junctionrl algorithms` prints every registered name, its supported environment kinds, its default settings and its permitted parameter names without importing PyTorch or Stable-Baselines3. Set `algorithm.device` to a PyTorch device such as `cpu` or `cuda:0`, or pass `auto` to delegate selection to Stable-Baselines3. Requesting a CUDA device on a machine without CUDA raises a value error before training starts. Under `algorithm.parameters`, supply YAML mappings for accepted settings such as `learning_rate`, `gamma`, `policy_kwargs`, `n_steps` for PPO and A2C, or `buffer_size` and `train_freq` for DQN.

Stable-Baselines3 tracks training schedules in decision counts, which differ from simulated seconds when decision intervals change. On `single_cross`, where stage holds vary dynamically, the runner computes an upper bound on decisions per episode from the shorter of `minimum_green_s` and `extension_s` in `TwoStageTiming` so that decision-based schedules remain consistent across checkpoints and resumes. On generated junctions it uses `decision_s` (default 3 s) and on corridors it uses the fixed three-second interval.

## Separate training, validation and held-out test traffic

Traffic variation between random arrival schedules can dwarf small controller differences. A fair comparison separates randomisation into two roles. `training.policy_seeds` lists the independent learner initialisations, for example `[41, 42, 43]`. Every learner sees the exact same ordered sequence of training traffic seeds and cycles back to the start of the list when `training.episodes` exceeds the list length.

The three `traffic_seeds` fields under `training`, `validation` and `evaluation` must be strictly disjoint sets of integers from 0 to 2,147,483,647. You can supply an explicit list such as `[501, 502, 503, 504]` or a consecutive range such as `{start: 10000, count: 1600}`. The runner expands every range before saving `manifest.json` so the exact seeds remain auditable. If any seed appears in two phases, configuration validation rejects the file before launching SUMO.

Keeping validation separate from held-out test traffic prevents optimistic reporting. Training automatically evaluates each learner's final checkpoint on `validation.traffic_seeds` and writes `validation.json` with empty baseline dictionaries. Running `junctionrl validate-checkpoints --run runs/protected-cross` goes further by loading every retained checkpoint along each learner's active history and scoring it on the same validation seeds, writing `checkpoint-validation.json`. It skips checkpoints from superseded episode histories and duplicate final snapshots so every row belongs to the published run. The checkpoint check evaluates only the validation traffic and omits baselines, so you can track learning curves on fixed traffic while keeping the held-out test set untouched.

The separate `evaluate` command uses `evaluation.traffic_seeds`. For each held-out seed it runs every final policy checkpoint alongside both the fixed and queue baselines. Two traffic streams can contain the same number of vehicles yet differ in arrival times or turning movements. JunctionRL therefore compares the scheduled count and the SHA-256 digest of the route file supplied to SUMO after vehicle types and pedestrians have been assigned. A mismatch stops evaluation. Freeze your configuration, choose your checkpoint selection rule and define your comparison protocol before inspecting `evaluation.json`. For reporting conventions on full studies, see [reporting requirements](agents.md#report-learned-controller-performance).

When you specify a range with `start` and `count`, the training loader expands it before writing the manifest. Each range is limited to one million entries to avoid allocating an unbounded list during validation. Explicit lists retain the order you supply.

## Compare two decision intervals locally

The two files below use the same traffic and policy seeds. One controller requests a stage every nine seconds, the other every six. Over 108 seconds they make 12 and 18 decisions respectively. The six-step PPO rollout ends exactly at the episode boundary in both cases. Six episodes are enough to check the files and seed assignments. They tell you little about policy quality.

From the source directory, check both files before you start. With JunctionRL and PyYAML installed, this step works without SUMO. Each command writes a JSON object to standard output. Its `version` is the installed JunctionRL version and `config` contains the settings returned by the training loader, including defaults. This checks the configuration only. It creates no run and cannot establish that the selected device or training libraries are available.

```sh
junctionrl check-config --config examples/configs/matched-9s.yaml
junctionrl check-config --config examples/configs/matched-6s.yaml
```

Use the experiment extra for the remaining commands. Give each variant a new or empty directory. Stop at the first failure.

```sh
junctionrl train --config examples/configs/matched-9s.yaml --run runs/matched-9s
junctionrl validate-checkpoints --run runs/matched-9s
junctionrl evaluate --run runs/matched-9s
junctionrl report --run runs/matched-9s

junctionrl train --config examples/configs/matched-6s.yaml --run runs/matched-6s
junctionrl validate-checkpoints --run runs/matched-6s
junctionrl evaluate --run runs/matched-6s
junctionrl report --run runs/matched-6s
```

In each directory, compare `manifest.json` with the configuration you checked. Policies 11, 12 and 13 each see traffic seeds 101 through 106 in order. Training scores the final policies on seed 23. The checkpoint command uses that same seed at episodes 2, 4 and 6, giving nine rows in `checkpoint-validation.json`. Only evaluation uses seeds 24 and 25. Each entry in `evaluation.json` should contain all three policies and the fixed and queue controllers. Open `summary.md` to read the report.

If training stops after it writes the manifest, wait for the process to exit and run `junctionrl resume --run runs/matched-9s` (or use the six-second directory). Resume reads the saved settings and each policy's latest committed checkpoint. A policy without a checkpoint starts from the beginning. Then run the three remaining commands. If a later command failed, repeat that command directly. Exit code 0 means success. The CLI returns 2 for usage and handled input or runtime errors. Treat any other nonzero code as a failure too and retain standard error for diagnosis.

### Why do the reference controllers change?

Compare the `routes_sha256` values for traffic seed 24 in both `evaluation.json` files. For these examples they should agree across both runs and all five controllers. Repeat the check for seed 25. Matching files establish which journeys SUMO was asked to insert. Congestion can still delay insertion or prevent a vehicle from entering before the episode ends.

The fixed controller decides whether to extend green at each decision boundary. It switches when another full interval would exceed its 24-second target. Starting at time zero, a nine-second interval leads to the first change request at 18 seconds, whereas a six-second interval leads to a request at 24 seconds. The queue controller also sees the junction at different times. Each learner therefore needs the reference result from its own interval. Pooling the two fixed results would hide a change in signal operation.

## Read the saved files and check storage

The four commands above produce the following files. Paths under `policies/<policy seed>/` repeat once per learner seed in `training.policy_seeds`.

| Path inside the run directory | Purpose |
| --- | --- |
| `manifest.json` | Stores schema version 1, UTC start time, resolved configuration, simulator backend, installed package versions and Git revision when available. |
| `policies/<policy seed>/latest.json` | Points to the active published checkpoint directory under `checkpoints/`. |
| `policies/<policy seed>/checkpoints/episode-*/` | Holds `model.zip`, `state.json` and, for off-policy methods, a gzip-compressed `replay.pkl.gz`. |
| `policies/<policy seed>/diagnostics.jsonl` | Records a row when the sampled optimiser counter advances. One row can cover several epochs. See [diagnostics](diagnostics.md). |
| `policies/<policy seed>/experience/` | Optional directory of compressed training episodes written when `training.recording` is enabled. See [recording options](runner-reference.md#record-training-experience). |
| `validation.json` | Raw traffic metrics for each learner's final checkpoint on `validation.traffic_seeds`. |
| `checkpoint-validation.json` | Traffic metrics for every retained coherent checkpoint on `validation.traffic_seeds`, written by `validate-checkpoints`. |
| `evaluation.json` | Paired held-out measurements by traffic seed for each final policy and the configured references, along with the exact checkpoint directory names used. |
| `report.html`, `report.csv` and `summary.md` | Self-contained interactive report, tabular paired differences and Markdown summary generated by `report`. |
| `report.json` | Machine-readable policy-minus-baseline summaries (`mean_delta`, `min_delta`, `max_delta` and `pairs`) per learner seed and metric, plus `all_policies_at_least_1500_episodes`. |

When reading `report.json` or `report.html`, inspect `pairs` alongside `mean_delta`. Missing measurements such as `mean_arrival_time_loss_s` when no vehicle completed a trip are excluded from pair counts. Always read differences in `arrived` vehicles beside queue and delay summaries because a controller that holds vehicles outside the network can appear to shorten internal queues. If `checkpoint-validation.json` exists when you run `report`, the dashboard builder checks that its `checkpoints` map matches `evaluation.json` and raises a value error if the files are stale. Re-run `validate-checkpoints` and `evaluate` whenever checkpoints change.

Off-policy replay checkpoints write the entire allocated buffer to `replay.pkl.gz` using gzip level 1. Every retained snapshot includes that full buffer even before it fills, so multiply policy count, checkpoint frequency, buffer capacity and observation size when budgeting disk space. Use `state.json`'s `checkpoint_payload_bytes` after a short trial to measure actual disk usage per snapshot.

## Understand episode thresholds and resume limits

In `training`, `episodes` and `checkpoint_every_episodes` define episode thresholds. The runner counts episodes that terminate at the configured SUMO horizon `duration_s`. An episode that truncates or terminates early raises a runtime error because the configured traffic horizon was not reached. Stable-Baselines3 finishes its current rollout and optimiser update before checking the callback in `_on_rollout_start()`, so a single rollout can cross a checkpoint threshold or the final episode budget. Each checkpoint's `state.json` therefore records actual `completed_episodes`, `decisions`, `overshoot_episodes` beyond the requested budget and `partial_episode_decisions` already taken inside the next unfinished episode.

When you call `junctionrl resume --run runs/protected-cross`, the runner loads `latest.json`, restores the saved weights, optimiser state, counters and any off-policy replay buffer, and restarts the first unfinished SUMO episode from that episode's original traffic seed. It adds `partial_episode_decisions` to `discarded_decisions_on_resume` so you can audit how many transitions were replayed. For off-policy algorithms, when `partial_episode_decisions` is non-zero, the runner marks the last stored replay slot with `dones = 1` and `timeouts = 1` so n-step replay does not concatenate rewards from the interrupted prefix with the newly reset episode.

Recovery uses published progress. It cannot replay the exact random trajectory of an uninterrupted job. The saved learner may already have updated its weights using transitions from the interrupted prefix, and loading reinitialises the learner's random generators so subsequent choices can diverge even after a clean completed-episode boundary. Treat checkpoints as trusted local files only, because Stable-Baselines3 models and replay buffers contain serialised Python objects.

Setting `training.tensorboard: true` writes TensorBoard event files under `policies/<policy seed>/tensorboard/attempt-*`, one new directory per training attempt. A resumed attempt can emit decision steps that also appeared in the interrupted attempt, so rely on `state.json` episode records for exact completed progress. Start TensorBoard on the run with `tensorboard --logdir runs/protected-cross/policies`.

## Change the fleet composition and reward

The environment block below adds 240 pedestrians per hour and a mixed urban vehicle fleet. It scores decisions with `modal_wait_time`, weighting pedestrian stopped time at 0.8 relative to vehicles. Keep the `algorithm`, `training`, `validation` and `evaluation` sections from your experiment configuration when trying this block.

```yaml
environment:
  kind: junction
  scenario: protected_cross
  duration_s: 900
  demand: arterial
  composition: mixed_urban
  pedestrians: 240
  reward: modal_wait_time
  reward_parameters:
    pedestrian_weight: 0.8
```

Changing a reward changes what the learner optimises, yet it does not change what the learner sees. A vehicle-only observation hides pedestrian demand even when `modal_wait_time` penalises waiting pedestrians. Check the [observation definition](observations.md) before drawing conclusions from a mixed-mode run. Also note that masked algorithms such as `maskable_ppo` reject configurations with positive pedestrian rates because pedestrian service can pause the vehicle clock during a hold.

Next, work through the short four-episode exercise in the [runner reference](runner-reference.md) to record training transitions, inspect optimiser diagnostics, check how recovery handles a completed run, collect deterministic data from a saved checkpoint and branch a recorded decision.
