# Choose a learning method

A driver arriving at a red light on `protected_cross` can be seconds from the stop line or far upstream. Both approaches can report a halting queue of zero. To test whether memory helps a controller exploit arrival history, keep observations and demand fixed and compare `ppo` with `recurrent_ppo`. To test whether separating action selection from valuation reduces overestimation, keep the 33-value `traffic_v1` input vector fixed and compare `dqn` with `double_dqn`. To test whether hiding redundant requests during minimum green and clearance improves exploration, compare `ppo` with `maskable_ppo`. Start from a concrete research question before selecting an algorithm.

## Compatibility and support levels

JunctionRL distinguishes three levels of software integration. At **environment** level, any compatible Gymnasium policy can select a legal action and receive transitions from a loop you write. At **experiment** level, a registered method supports training, saving, resumption and evaluation through `junctionrl`. At **research workflow** level, the method also participates in trajectory recording, update diagnostics, HTML reports and policy playback.

All 13 built-in online providers carry research workflow support on the tested vehicle-only junction fixture. Any newly registered third-party provider starts at experiment level until you verify recording, diagnostics, reporting and playback on every target layout. Software support establishes that a provider runs through the pipeline cleanly. It implies no claim of validated scientific performance on held-out traffic. Always run matched experiments across multiple learner seeds and disjoint traffic seeds before drawing performance conclusions.

The table lists every online provider currently registered in `src/junctionrl/experiments/algorithms.py` and `src/junctionrl/online_registry.py`. Every entry supports isolated junctions (`single_cross` and `junction`, including `protected_cross`) with a flat observation vector and a discrete stage request. Corridor control uses a `MultiDiscrete` vector of requests and is supported only by the five on-policy methods. All 13 have been exercised in short isolated-junction software fixtures. The table reports supported action spaces and dependency extras without ranking control quality. Run `junctionrl algorithms` to print the live registry, defaults and allowed parameter names without importing PyTorch or Stable-Baselines3.

| Configuration name | Family | Corridor | Additional package |
| --- | --- | --- | --- |
| `ppo` | On-policy | Yes | experiment |
| `a2c` | On-policy | Yes | experiment |
| `trpo` | On-policy | Yes | advanced |
| `maskable_ppo` | On-policy | Yes | advanced |
| `recurrent_ppo` | On-policy | Yes | advanced |
| `dqn` | Value based | No | experiment |
| `double_dqn` | Value based | No | experiment |
| `dueling_dqn` | Value based | No | experiment |
| `double_dueling_dqn` | Value based | No | experiment |
| `qrdqn` | Distributional | No | advanced |
| `c51` | Distributional | No | experiment |
| `rainbow` | Distributional | No | experiment |
| `discrete_sac` | Actor–critic with replay | No | experiment |

Install the complete online selection with `python -m pip install -e ".[advanced]"`. The separate [batch learning methods](batch-learning.md) operate on stored datasets through a CPU fitting interface (`junctionrl.batch_learning`) containing five offline learners and one evaluation method (`fqe`). Online replay buffers are internal learner state saved as `replay.pkl.gz` inside checkpoints, using a different format from portable recorded datasets. None of the 13 online entries loads an external dataset automatically.

## Configure a `protected_cross` comparison

Start from `examples/configs/recorded-junction.yaml` and replace the entire `algorithm` block when switching families so stale parameters from another family fail validation cleanly. Keep demand, duration, decision interval, training traffic seeds, validation seeds and held-out evaluation seeds explicit.

```yaml
algorithm:
  name: double_dqn
  device: cpu
  parameters:
    learning_starts: 128
    buffer_size: 20000
    batch_size: 32
    gamma: 0.97
```

These values illustrate valid configuration syntax. You still need to tune hyperparameters for any real study. Pay attention to two clocks when adapting `recorded-junction.yaml` for replay-based methods. First, `recorded-junction.yaml` runs `duration_s: 72` with `decision_s: 9`, producing only eight decisions per episode. With `learning_starts: 128`, a four-episode smoke check collects just 32 decisions and finishes before the very first gradient update. To exercise updates on `protected_cross`, raise `training.episodes` or lengthen `duration_s` so total decisions comfortably exceed `learning_starts`.

Second, `gamma` discounts once per decision interval. A `gamma` of `0.97` at `decision_s: 3` assigns `0.97 ** 30 = 0.401` (about 40% weight) to rewards 90 seconds away. Switching `decision_s` to `9` on `protected_cross` with the same `gamma: 0.97` assigns `0.97 ** 10 = 0.737` (about 74% weight) to rewards 90 seconds away. To preserve the same 90-second horizon at `decision_s: 9`, use `0.97 ** 3 = 0.913` or configure `interval_reward` with `discount_s: 98.5`, which enforces `gamma = exp(-decision_s / discount_s)` automatically during configuration validation. See [decision timing](timing.md) before changing request intervals.

## Read the diagnostics alongside traffic

Evaluate policies on traffic seeds held out from both training and checkpoint selection. Policy losses track update behaviour, while critic or value losses measure return prediction error in reward units. A flat value loss can mean an accurate predictor or a policy trapped visiting a narrow subset of states. Always read stage occupancy, arrivals, inserted counts, time loss and mean queue beside the learning curves. The [diagnostics guide](diagnostics.md) defines each logged scalar.

## On-policy methods

### Clipped policy updates (`ppo`)

Select `algorithm.name: ppo` (`stable_baselines3:PPO`, `MlpPolicy`). PPO proposes stages from a categorical actor while a value network estimates remaining return, clipping the probability ratio when reusing each rollout across epochs. On `protected_cross`, it provides a natural baseline across both `decision_s: 3` and `decision_s: 9`. Choose `batch_size` to divide `n_steps` evenly to avoid a truncated final minibatch. Monitor approximate KL, clip fraction, entropy loss, value loss and explained variance. Persistent high clipping often points to an excessive learning rate.

Toolkit overrides set `n_steps = 128` and `batch_size = 32`. [Method reference](https://arxiv.org/abs/1707.06347).

### Advantage actor–critic (`a2c`)

Select `algorithm.name: a2c` (`stable_baselines3:A2C`, `MlpPolicy`). A2C is the synchronous counterpart to A3C, converting short sampled rollouts into advantages and increasing the log-probability of actions with positive advantage. Match `n_steps` to the local traffic timescale, since very short rollouts raise gradient variance on junctions with six-second clearance intervals. Inspect policy loss, value loss and entropy.

Toolkit overrides set `n_steps = 16`. [Method reference](https://arxiv.org/abs/1602.01783).

### Trust region policy optimisation (`trpo`)

Select `algorithm.name: trpo` (`sb3_contrib:TRPO`, `MlpPolicy`). TRPO constrains the KL step between consecutive policies using conjugate gradients and a backtracking line search. On `protected_cross` it lets you test whether tighter policy steps stabilise stage switching compared with clipped PPO updates. Monitor `target_kl`, `cg_damping` and line-search acceptance. Repeated line-search failures can freeze the actor while the critic continues moving.

Toolkit overrides set `n_steps = 128` and `batch_size = 32`. [Method reference](https://arxiv.org/abs/1502.05477).

### PPO with request masks (`maskable_ppo`)

Select `algorithm.name: maskable_ppo` (`sb3_contrib:MaskablePPO`, `MlpPolicy`). On a staged junction, `stage_mask` in `src/junctionrl/stages.py` inspects the exact signal-clock trace over the next hold and keeps one representative request per distinct indication and `target_stage` outcome. The action space still holds all eight `protected_cross` stages, while the runner wraps the environment with `MaskedRequests` during training and passes masks through `episode_policy` during evaluation.

The decision interval shapes what the mask hides on `protected_cross`. At `green_age_s = 0` with `decision_s = 3`, every request produces the exact same three seconds of minimum green, so the mask leaves only `target_stage` selectable. With `decision_s = 9`, minimum green expires at second 6, so all eight stage requests yield distinct traces and remain unmasked. At `green_age_s = 45` (hard maximum green), requesting the active stage triggers cyclic fallback to `(stage + 1) % 8`, so the mask prefers the explicit transition request and hides the redundant hold. Always use identical masks in training and evaluation. Configuration validation rejects `maskable_ppo` when `pedestrians` is nonzero because pedestrian service can pause the vehicle clock and invalidate a vehicle-only mask. Inspect requested versus executed actions alongside entropy and KL.

Toolkit overrides set `n_steps = 128` and `batch_size = 32`. [Method reference](https://arxiv.org/abs/2006.14171).

### PPO with recurrent memory (`recurrent_ppo`)

Select `algorithm.name: recurrent_ppo` (`sb3_contrib:RecurrentPPO`, `MlpLstmPolicy`). Recurrent PPO adds an LSTM layer that carries hidden state across consecutive decisions, allowing the controller to infer queue build-up rates or hidden arrival bursts that vanish inside a single queue snapshot. Each new episode starts with fresh LSTM memory via `episode_policy` in `src/junctionrl/experiments/policies.py`. Use rollouts long enough to span multiple signal cycles, preserve episode boundaries during playback, and inspect `sequence/padding_fraction` and `sequence/episode_starts` alongside value loss and entropy.

Toolkit overrides set `n_steps = 128` and `batch_size = 32`. [Method reference](https://sb3-contrib.readthedocs.io/en/master/modules/ppo_recurrent.html).

## Value-based methods

### Deep Q-learning (`dqn`)

Select `algorithm.name: dqn` (`stable_baselines3:DQN`, `MlpPolicy`). DQN estimates a scalar return for each discrete stage request, learns from an experience replay buffer and acts greedily outside epsilon-greedy exploration. Set `learning_starts` and `buffer_size` so replay spans multiple cycles of `protected_cross`. Note that the registry omits `n_steps` for `dqn` and `qrdqn`. Check TD loss, `probe/q_mean`, exploration rate and `target_update_interval`. A falling TD loss inside a narrow buffer can conceal poor control on unseen demand.

Toolkit overrides set `learning_starts = 128` and `buffer_size = 20000`. [Method reference](https://arxiv.org/abs/1312.5602).

### Double DQN (`double_dqn`)

Select `algorithm.name: double_dqn` (`junctionrl.online:DoubleDQN`). Implemented as a `ValueAgent` subclass of SB3 `DQN`, Double DQN selects the greedy next stage with the online network `self.q_net` and evaluates that stage with `self.q_net_target`. Comparing `dqn` and `double_dqn` under identical replay sizes, exploration schedules and target refresh intervals isolates whether action-selection bias inflates Q estimates on `protected_cross`. Inspect `train/mean_q` beside realised discounted returns. A slow target refresh can lag shifting demand bins.

Toolkit overrides set `buffer_size = 20000` and `learning_starts = 128`. [Method reference](https://arxiv.org/abs/1509.06461).

### Dueling DQN (`dueling_dqn`)

Select `algorithm.name: dueling_dqn` (`junctionrl.online:DuelingDQN`). Through `Heads` in `src/junctionrl/online.py`, this variant splits the final layers into a scalar state-value stream and a per-action advantage stream, computing value plus advantage minus the mean advantage across the eight stages. On `protected_cross`, that decomposition helps separate the background congestion cost of a busy junction from the relative gain of choosing one stage over another. Match hidden-layer capacity when comparing with `dqn`. During minimum green or clearance, distinct requests that force the same indication can still carry different learned advantages.

Toolkit overrides set `buffer_size = 20000` and `learning_starts = 128`. [Method reference](https://arxiv.org/abs/1511.06581).

### Double DQN with dueling heads (`double_dueling_dqn`)

Select `algorithm.name: double_dueling_dqn` (`junctionrl.online:DoubleDuelingDQN`). This variant combines centred dueling heads with decoupled target selection. Run `double_dqn` and `dueling_dqn` individually before attributing any gain to their combination, because simultaneous architectural and estimator changes confound ablation results.

Toolkit overrides set `buffer_size = 20000` and `learning_starts = 128`. [Method reference](https://arxiv.org/abs/1511.06581).

## Distributional and entropy-regularised methods

### Quantile regression DQN (`qrdqn`)

Select `algorithm.name: qrdqn` (`sb3_contrib:QRDQN`, `MlpPolicy`). QR-DQN predicts a vector of return quantiles per stage and picks the request with the highest mean quantile. Configure `n_quantiles` inside `policy_kwargs`. Inspect quantile loss, `probe/quantile_sd` and the unsorted `probe/quantile_*` diagnostics logged by `src/junctionrl/experiments/diagnostics.py`, because sorting would conceal quantile crossings. Spread measures variability of the modelled return distribution. Epistemic uncertainty from scarce data requires separate evidence.

Toolkit overrides set `learning_starts = 128` and `buffer_size = 20000`. [Method reference](https://arxiv.org/abs/1710.10044).

### Categorical DQN (`c51`)

Select `algorithm.name: c51` (`junctionrl.online:C51`). C51 represents each action's return as a probability distribution over `atoms` evenly spaced grid points between `v_min` and `v_max`, shifting and linearly projecting target probabilities onto neighbouring atoms via `project` in `src/junctionrl/online.py`. On the default grid (`v_min = -10000.0`, `v_max = 0.0`, `atoms = 51`), adjacent atoms sit `200.0` reward units apart. That scale suits unscaled negative queue-integral returns. Scaled rewards near `-1` per step collapse onto one or two atoms on the same grid.

Check `train/clipped_mass` and `train/support_edge_mass`. Heavy mass at either boundary saturates differences between bad and worse stages. Configuration validation rejects `v_max <= 0` when a positive reward such as speed or throughput is chosen, and rejects `v_min >= 0` for negative rewards.

Toolkit overrides set `buffer_size = 20000`, `learning_starts = 128`, `v_min = -10000.0`, `v_max = 0.0` and `atoms = 51`. [Method reference](https://arxiv.org/abs/1707.06887).

### Rainbow DQN (`rainbow`)

Select `algorithm.name: rainbow` (`junctionrl.online:Rainbow`). This local variant combines double action selection, dueling heads, categorical projection, factorised `NoisyLinear` exploration layers, `PriorityBuffer` proportional replay and multi-step returns (`n_steps = 3`). It operates on one discrete environment per process and forces epsilon to zero because exploration comes from sampled parameter noise. Greedy evaluation disables noise and uses the mean weights.

Priorities use categorical KL divergence floored at `1e-6` with exponent `priority_alpha`. Importance-sampling weight correction starts at `priority_beta` and anneals linearly to `1.0` across training progress. Because `PriorityBuffer.sample` scans `priorities[:size()]` on every minibatch (`O(capacity)`), profile wall-clock time before raising `buffer_size` sharply. No equivalence to published Atari benchmarks is implied. Inspect `train/priority_beta`, `train/clipped_mass`, `train/support_edge_mass` and held-out traffic outcomes.

Toolkit overrides set `buffer_size = 20000`, `learning_starts = 128`, `n_steps = 3`, `priority_alpha = 0.5`, `priority_beta = 0.4`, `v_min = -10000.0`, `v_max = 0.0` and `atoms = 51`. [Method reference](https://arxiv.org/abs/1710.02298).

### Discrete soft actor–critic (`discrete_sac`)

Select `algorithm.name: discrete_sac` (`junctionrl.online:DiscreteSAC`). Discrete SAC pairs a categorical actor with two critic MLPs inside `Heads`, taking `amin(0)` across the twin target critics and computing the exact expectation over the discrete stage probabilities. A fixed temperature `ent_coef` weights the entropy bonus, so scale `ent_coef` against the reward units on `protected_cross`. One shared optimiser steps `actor + critic` with detached critic values inside the actor term. Watch `train/actor_loss`, `train/critic_loss` and `train/entropy` alongside greedy evaluation. A prematurely peaked actor stops exploring alternative stages.

Toolkit overrides set `buffer_size = 20000`, `learning_starts = 128`, `ent_coef = 0.2`, `tau = 0.005` and `target_update_interval = 1`. [Method reference](https://arxiv.org/abs/1910.07207).

## Implementation details and failure modes

All local value agents in `src/junctionrl/online.py` share SB3's rollout, replay and checkpoint lifecycle using `TrafficPolicy` and vector observations. Scalar value agents train with `smooth_l1_loss`, while `c51` and `rainbow` minimise categorical cross-entropy. For a bounded per-step reward inside `[a, b]` with `gamma < 1`, use `[a / (1 − gamma), b / (1 − gamma)]` as a conservative infinite-horizon starting grid for categorical agents, and include zero for finite episodes. Check implied atom spacing before launching a study.

A replay schedule can finish before its nominal endpoint. On `single_cross` a 90-second episode can contain at most 30 three-second decisions. A sequence of nine-second switches contains only ten. With that pattern throughout a run, a linear schedule from 0.4 to 1.0 would reach about 0.6 by the last decision. Check the decision count and the configured exploration fraction when comparing methods at the same simulated time.

Rainbow references [proportional replay](https://arxiv.org/abs/1511.05952) and [factorised Gaussian noise](https://arxiv.org/abs/1706.10295) in its value and advantage heads. Multi-step returns respect episode boundaries. On checkpoint resumption, `src/junctionrl/experiments/runner.py` loads `replay.pkl.gz` and marks `dones` and `timeouts` on the previous buffer slot whenever `partial_episode_decisions` is nonzero, preventing n-step replay from stitching rewards across a reset. Because replay buffers are pickled learner state, load checkpoints only from trusted local runs.

The registry is process-local and accepts only classes or `module:Class` strings registered by trusted Python code before parsing YAML. A YAML configuration can never import an arbitrary Python class. See [runner operations](runner-reference.md) for recording and recovery details, or continue to [a single junction agent](agents.md) to practise direct Gymnasium integration alongside the managed runner.
