# Reading a learner's diagnostics

Open `report.html` inside a completed experiment directory and find **Optimisation diagnostics** alongside the episode curves and the [paired traffic results](reports.md). A falling value or temporal-difference loss can reflect a closer fit to the targets used in those updates. Policy and entropy losses describe different parts of the learning objective. Check queue length, completed arrivals and vehicle time loss on the same held-out traffic draws before concluding that the controller drives the junction better.

The runner records learner updates, live progress and durable checkpoints separately. The examples below use the JunctionRL 0.6.0 fields in `experiments/diagnostics.py`, `experiments/progress.py` and `experiments/runner.py`.

## Follow the committed rows in `diagnostics.jsonl`

Each learner seed writes its own `diagnostics.jsonl` file inside `policies/<seed>/`. During training, the runner invokes `Diagnostics.capture` before saving checks at the start of each rollout and at training end. It appends one JSON line whenever the underlying provider's update counter (`model._n_updates`) advances past the previously recorded value. That counter carries different meanings across algorithms. In PPO it increments across optimisation epochs, while in replay-based agents it tracks gradient updates performed since the previous capture. A single row can therefore summarise several minibatches or several epochs of work.

Because the update counter varies by algorithm, use `decisions` when comparing progress at the same number of controller requests. When two experiments use different decision intervals, compare complete episodes of equal simulated duration instead, since 100 requests at three seconds cover 300 simulated seconds while 100 requests at nine seconds cover 900 seconds. Off-policy learners such as DQN and QR-DQN spend an initial warm-up period filling the replay buffer before their first gradient step, so completed episodes can appear before the first row is written to `diagnostics.jsonl`. Experiments produced before this logger existed contain no optimisation history, and saved weights alone cannot reconstruct how losses evolved.

Every JSON line stores six standard fields.

| Field | Meaning |
| --- | --- |
| `decisions` | Cumulative controller requests taken across attempts at capture time |
| `updates` | Native provider counter `model._n_updates` at capture time |
| `completed_episodes` | Full simulated episodes finished so far |
| `attempt` | Zero-based restart count (`resume_count`), distinguishing resumed attempts |
| `elapsed_s` | Wall seconds elapsed since the start of the current attempt |
| `metrics` | Finite scalar measurements collected from the learner, probes and system |

The logger omits nonfinite learner and replay probe scalars from `metrics` and lists their keys in the optional `nonfinite` array. Inspect the affected update, inputs and reward scale before interpreting later checkpoints. A missing optional resource counter can simply mean that the platform did not supply it.

A crash partway through training can leave extra lines appended after the last committed checkpoint. Suppose a run saved a checkpoint whose `state.json` records `diagnostic_bytes` equal to 2,400, and the process later wrote two more lines bringing `diagnostics.jsonl` to 2,850 bytes before losing power. Those trailing 450 bytes belong to uncommitted work. When `junctionrl resume` restarts the run, the logger truncates `diagnostics.jsonl` back to 2,400 bytes so replayed updates never get counted twice. To inspect only the committed history of the current checkpoint in Python, slice the file at `diagnostic_bytes`.

```python
from pathlib import Path
import json

policy = Path("runs/example/policies/15")
name = json.loads((policy / "latest.json").read_text())["checkpoint"]
state = json.loads((policy / "checkpoints" / name / "state.json").read_text())
with (policy / "diagnostics.jsonl").open("rb") as stream:
    for line in stream.read(state["diagnostic_bytes"]).splitlines():
        row = json.loads(line)
        print(row["decisions"], row["updates"], row["metrics"].get("train/loss"))
```

If `diagnostics.jsonl` is ever shorter than the stored `diagnostic_bytes` offset, the logger raises a `ValueError` during resume because committed history has gone missing. Keep checkpoints, `latest.json` and `diagnostics.jsonl` together whenever copying a run directory.

## Interpret replay probes and distributional bounds

Only `dqn` and `qrdqn` log recent-replay probes. On the first recorded update and when the update counter crosses a multiple of 100, the probe reads up to 32 observations directly from the buffer and evaluates all requests. It does not draw a replay minibatch. The built-in networks run deterministically in evaluation mode. A custom feature extractor must also be deterministic in evaluation mode for that guarantee to apply.

Double Dueling DQN and the other custom agents supply their existing training scalars without an additional network evaluation. In particular, `double_dqn`, `dueling_dqn` and `double_dueling_dqn` log `train/mean_q` and `train/loss`. A missing `probe/q_*` series is expected for those agents. Compare `train/mean_q` only with the same training-batch statistic from another run. It averages the estimates for the actions in the optimiser's minibatches.

Read probe trends with the sampling mechanism firmly in mind. The probe visits whichever traffic conditions entered the replay buffer most recently, so a shift in `probe/q_mean` can come from changing weights, from shifting congestion in recent episodes, or from both at once. Remember too that the units are discounted training rewards from the online algorithm, which depend on both the reward equation and the per-decision discount factor `gamma`.

| Field | Algorithms | Meaning |
| --- | --- | --- |
| `probe/sample_count` | `dqn`, `qrdqn` | Number of recent replay observations evaluated (up to 32) |
| `probe/q_min`, `probe/q_mean`, `probe/q_max` | `dqn`, `qrdqn` | Minimum, mean and maximum action value across sampled observations and all requests |
| `probe/q_p05`, `p25`, `p50`, `p75`, `p95` | `dqn`, `qrdqn` | Percentiles of those action values, summarising spread across observations and requests |
| `probe/quantile_000` onwards | `qrdqn` | Mean prediction of each quantile head across sampled observations and all requests |
| `probe/quantile_sd` | `qrdqn` | Mean across observations and requests of the population standard deviation across quantile heads |
| `train/mean_q` | `double_dqn`, `dueling_dqn`, `double_dueling_dqn` | Mean action-value estimate for actions in training minibatches |
| `train/clipped_mass` | `c51`, `rainbow` | Mean probability mass shifted beyond `[v_min, v_max]` before projection |
| `train/support_edge_mass` | `c51`, `rainbow` | Mean projected target mass resting on the lowest or highest support atom |

Work through a QR-DQN example to check the quantile indices. Suppose a model uses 50 quantile heads (`N = 50`). Head `i` estimates quantile fraction `(i + 0.5) / N`, so `probe/quantile_000` tracks `0.5 / 50 = 0.01`, `probe/quantile_024` tracks `0.49` and `probe/quantile_049` tracks `0.99`. The logger intentionally preserves the raw head order without sorting. If `probe/quantile_010` rises above `probe/quantile_011`, the two heads have crossed, which reveals approximation error directly. Similarly, `probe/quantile_sd` summarises the spread predicted across heads for individual requests in discounted reward units. It does not measure uncertainty or confidence intervals across independent training seeds.

Categorical agents (`c51` and `rainbow`) project each shifted Bellman target onto a fixed grid of `atoms` linearly spaced between `v_min` and `v_max`. The default configuration in `src/junctionrl/online_registry.py` sets `v_min = -10000.0`, `v_max = 0.0` and `atoms = 51`, giving a bin spacing of 200 reward units. Suppose a queue penalty accumulates `-12000.0` discounted return inside a heavily congested episode. Before projection, `shifted = rewards + continuation * support` drops below `v_min`, and `train/clipped_mass` records the fraction of probability mass sitting outside `[v_min, v_max]` before clamping.

`train/support_edge_mass` measures the fraction of projected target mass placed on the two boundary atoms (index `0` at `v_min` and index `50` at `v_max`). Notice why those two fields must be read together. With negative queue rewards and `v_max = 0.0`, a terminal transition with zero remaining queue legitimately places target mass at `0.0`, contributing to `train/support_edge_mass` while leaving `train/clipped_mass` at zero. Repeated nonzero `train/clipped_mass`, on the other hand, tells you that the return distribution spills outside the configured bounds and calls for adjusting reward units or widening `v_min` and `v_max`.

## Check padding inside recurrent minibatches

For `recurrent_ppo`, the logger wraps `model.rollout_buffer.get` during training so it inspects the exact validity masks passed to the optimiser without triggering a second shuffle. Because recurrent networks process rectangular tensors, shorter sequences inside a batch are padded to match the longest sequence in that batch.

Work through a small batch containing two sequences, one with three valid decisions and one with one valid decision. The tensor occupies `2 × 3 = 6` slots, holding four valid decisions and two padded slots. Across that batch the logger records `sequence/count = 2`, `sequence/min = 1`, `sequence/max = 3`, `sequence/mean = 2.0` and `sequence/padding_fraction = 2 / 6` (approximately `0.333`). Each written JSON row pools all batches yielded since the previous capture and then resets its accumulators.

The field `sequence/episode_starts` counts active episode-start flags multiplied by the validity mask across those pooled batches. Repeated PPO epochs iterate over the same rollout buffer more than once, so one real episode start can be counted multiple times inside a single diagnostic row. In addition, a minibatch boundary can slice inside a long episode, beginning a recurrent sequence away from an episode start. Treat a persistently high `sequence/padding_fraction` as wasted computation spent carrying padded slots through the LSTM layers.

## Separate live progress from recovery evidence

For a local Workbench attempt, inspect `policies/<seed>/progress-<attemptId>.json` alongside the job status. Match both the attempt and the learner. The runner throttles ordinary writes to once every two seconds and attempts an immediate update on checkpoint publication and learner completion. A delayed timestamp or missing progress file alone cannot establish failure. A standalone CLI run normally has no attempt file.

| Question | Evidence |
| --- | --- |
| How much traffic has the learner seen? | Live `completedEpisodes`, `currentEpisodeDecisions` and cumulative `decisions` |
| How fast is this attempt running? | `attemptDecisionsPerSecond` excludes decisions inherited from the prior checkpoint. It can be null during startup. |
| What will recovery restore? | Check `committedEpisodes` and `committedDecisions` against the `state.json` selected by `latest.json`. The pointer is authoritative. |
| Has the study finished? | Check job stage and status. Learner completion still leaves validation, evaluation and reporting. |

For example, a live count of 11 with 10 committed means episode 11 may have to run again. A compressed block under `experience/.pending/` does not advance the checkpoint. On recovery the recorder publishes pending blocks covered by the checkpoint and renames excess blocks with a `.discarded` suffix. Keep the directory intact.

## Budget time, memory and disk space

Every diagnostic row adds process measurements, and `state.json` preserves cumulative time and checkpoint size just before publishing a checkpoint. Check the scope column carefully before comparing numbers across machines or adding storage budgets together.

| Measurement | Scope |
| --- | --- |
| `resource/training_s` | Wall seconds elapsed since training instrumentation began, plus saved time from completed attempts. Excludes idle time between attempts and uncommitted work lost after the last checkpoint. |
| `resource/decisions_per_s` | Controller decisions executed since the current attempt began, divided by elapsed wall seconds in that attempt. |
| `resource/peak_process_bytes` | High-water mark of learner process resident memory on Linux (`ru_maxrss` converted from KiB), macOS (`ru_maxrss` in bytes) and Windows (`psutil` `peak_wset` when installed). Includes earlier work performed in the same process and excludes separate SUMO processes. |
| `resource/peak_cuda_allocated_bytes` | PyTorch's peak allocated tensor memory on the training CUDA device, when running on CUDA. Excludes reserved allocator cache and other GPU processes. |
| `training_elapsed_s` in `state.json` | Cumulative recorded training seconds immediately before writing that checkpoint. Earlier checkpoints without a timer cannot supply prior elapsed time. |
| `checkpoint_payload_bytes` in `state.json` | Combined byte length of `model.zip` and, for off-policy agents, compressed `replay.pkl.gz`. Budget separately for `state.json`, retained earlier checkpoints, logs and recorded datasets. |

Use `junctionrl storage --run runs/example` to inspect actual files. Each retained `state.json` repeats the episode history up to that checkpoint. Frequent saves can make this a substantial expense even for PPO. The report builder also reads committed diagnostics into memory. A short rollout increases the number of captures for the same decision budget.

The local runner checks space at the output and simulator temporary paths even with recording off. The default reserve is 512 MiB. `JUNCTIONRL_LOCAL_RESERVE_BYTES` sets a nonnegative byte count for the process. These checks cannot reserve space against concurrent writers or predict final size. An explicit recording cap applies separately per learner. Freeing disk space alone leaves that cap unchanged. For a blocked Workbench attempt, `recording-blocked.json` in the policy directory, when present, gives the attempt ID and minimum bytes needed at the failing write. The remaining episodes can require more.

When you want to trace whether a smooth diagnostic curve actually improved the junction, continue to [reading an experiment report](reports.md). For validation splits across recorded episode families, action support and regularisation penalties in offline algorithms, see [batch learning](batch-learning.md).
