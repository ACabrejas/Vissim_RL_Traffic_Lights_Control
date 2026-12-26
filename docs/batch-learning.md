# Learning from recorded requests

**Batch learning** here means fitting a model locally from saved decisions. The `batch` extra supplies PyTorch. You can follow this chapter with cloud spending off, without a Workbench session or a cloud account. For Google Cloud Batch jobs or Slurm exports, see [deployment](deployment.md).

Every recorded episode captures what a controller observed, which stage it requested and how traffic evolved afterwards. A second controller can learn from those saved transitions without launching SUMO. Whether the dataset actually supports a better choice depends on which requests the original controller tried and which traffic conditions it visited. If a stage was never requested inside a busy state, no offline learner can observe its effect directly from that record.

This chapter covers five CPU training methods and one policy evaluation method implemented in `src/junctionrl/batch_learning.py`. They read flat collections through the [offline reader](offline.md) using PyTorch. Every observation must be a flat vector of finite numbers, and every action must be a single integer stage request starting at zero. Those assumptions fit isolated junctions with a discrete action space. Corridor action vectors, continuous control, action masks and recurrent policies require separate implementations.

## Run the fixture example without SUMO

Start from a source checkout inside your virtual environment and install the batch extra. Running `examples/batch_learning.py` with no dataset arguments builds a synthetic 40-visit classification problem inside a temporary directory and deletes it on exit.

```sh
python -m pip install -e ".[batch]"
python examples/batch_learning.py
```

Each synthetic visit contains one decision with two counts, and a request earns `1.0` when it picks the larger count. The demonstrator intentionally picks the smaller count on every fifth visit. With `validation=0.2` and `held_out=0.2`, the family split assigns 24 visits to training, eight to validation and eight to evaluation. On Windows with Python 3.11 and CPU PyTorch, running ten epochs with seed `7` produced the following epoch-10 summaries.

| Method | Training loss terms | Validation metrics | First held-out prediction |
| --- | --- | --- | --- |
| `bc` | `policy_loss` 0.665, `cloning_accuracy` 0.708 | `policy_loss` 0.598, `cloning_accuracy` 1.000 | Request `0` |
| `fqi` | `q_loss` 0.499 | `q_loss` 0.507 | Request `0` |
| `cql` | `q_loss` 0.502, `conservative_penalty` 0.690 | `q_loss` 0.524, `conservative_penalty` 0.533 | Request `0` |
| `bcq` | `q_loss` 0.499, `behaviour_loss` 0.667, `support_size` 2.0 | `q_loss` 0.507, `behaviour_loss` 0.742, `cloning_accuracy` 0.375 | Request `0` |
| `iql` | `q_loss` 0.499, `value_loss` 0.043, `policy_loss` 1.223, `weight_cap_fraction` 0.0 | `q_loss` 0.507, `value_loss` 0.041, `policy_loss` 1.422 | Request `1` |
| `fqe` | `q_loss` 0.499 | `q_loss` 0.507 | Estimated Q `0.432` |

Every method reported `validation/unseen_request_fraction` of `0.0`, confirming that both discrete requests appeared in training. Look closely at what the numbers reveal about the objectives even on this tiny fixture. For `bcq`, `support_size` reached `2.0` on a two-action task (`supported_fraction` of `1.0`), so the `0.3` threshold kept both actions on every row and left the Q backup unconstrained. For `cql`, the weighted `conservative_penalty` (`0.690`) exceeded `q_loss` (`0.502`), showing why penalty scale deserves inspection before trusting a conservative fit. For `fqe`, the predicted return (`0.432`) reflects ten epochs of regression against noisy binary rewards on 24 rows, well short of a converged estimate. Treat this script strictly as an interface check that provides no evidence of traffic control performance.

## Fit a controller on your own collection

To train on recorded traffic, collect several independent traffic seeds using the [collection workflow](collection.md) or copy an existing dataset to a machine with the batch extra installed. A `minimal` recording profile suffices when fitting against the original recorded rewards. Pause any active writer before starting and leave source directories untouched while fitting proceeds.

```sh
python examples/batch_learning.py runs/queue --method cql --actions 8 --epochs 10 --output runs/cql.pt
```

The command above expects all eight stages of `protected_cross`. Always supply the full number of possible requests for the task, even when some stage never occurred in the recorded sample. Passing a smaller count changes the action space and fails `_compatibility` checks against known junctions or alters the normalisation over actions. Because the CLI script enables `validation=0.2` and `held_out=0.2`, it requires at least three independently splittable groups of episodes and refuses to overwrite an existing output file. To pool multiple source directories, list their paths before the options.

Use the Python interface directly whenever you need to inspect epoch histories, adjust hyperparameters or hold back a custom split.

```python
from junctionrl.batch_learning import fit, load
from junctionrl.offline import OfflineData

data = OfflineData(["runs/queue"], where={"scenario": "protected_cross"})
model = fit(data, "cql", n_actions=8, seed=7, epochs=10,
            validation=0.2, held_out=0.2, alpha=1.0)
print(model.config["action_counts"])
for epoch in model.history:
    print(epoch)
model.save("runs/controller.pt")

policy = load("runs/controller.pt")
example = next(data.transitions(families=policy.split.validation))
print(policy(example["observation"]))
```

Calling `model(observation)` returns one deterministic stage request. The signal clock still decides when that stage receives green. Remember that `action` in a recorded row stores the requested stage. The green displayed during the interval belongs in `executed`. Substituting executed green would teach a completely different control task, because a request issued during minimum green can begin clearance later inside the same decision interval.

To test a fitted policy on fresh traffic, move to a machine with the simulator and Gymnasium extras installed and choose traffic seeds disjoint from every fitting and validation dataset. The example below assumes that the target environment matches the recorded junction, timing, duration, demand profile and vehicle composition.

```python
from hashlib import sha256
from pathlib import Path
from junctionrl.collection import collect

path = Path("runs/controller.pt")
collect("runs/cql-evaluation", controller=policy, scenario="protected_cross",
        demand="arterial", duration=900, episodes=2, seed=700001,
        provenance={"name": "cql", "checkpoint_sha256": sha256(path.read_bytes()).hexdigest()})
```

Before running that rollout, compare `policy.config["task"]` with the live environment. Check the scenario, stage indices, timing, decision length and reward settings. The learner checks these fields across datasets, including `reward_parameters`, the top-level `scale` and `discount_horizon_s` fields and the full `interval_reward` mapping. Two datasets can both report `interval/queue` yet use different values of `interval_reward.scale` or `interval_reward.discount_s`. Fitting them together raises a `ValueError` because the recorded scores use different units or discount weights. Check lane ordering and sensor placement separately even when observation lengths agree.

## Choose a method

Each method answers a distinct offline question from the same stream of transitions.

| Method | Main question | What the model returns |
| --- | --- | --- |
| `bc` | Can a policy imitate the recorded controller? | Most likely recorded request |
| `fqi` | What would repeated greedy improvement predict? | Request with highest fitted value |
| `cql` | Does penalising high estimates of poorly sampled actions change the choice? | Request with highest penalised estimate |
| `bcq` | What happens when choices stay inside likely behaviour actions? | Highest-value request among retained actions |
| `iql` | Can we favour better recorded actions without maximising over every next action? | Most likely request under an advantage-weighted policy |
| `fqe` | What discounted return does an existing policy appear to achieve? | Estimated action values for that policy's continuation |

Every method except `bc` exposes `model.action_values(observation)` returning one estimated value per request in index order. For `bcq` and `iql`, the stage selected by `model(observation)` can differ from the highest entry in `action_values`, because `bcq` masks unsupported requests and `iql` queries a separate policy head. `fqe` evaluates an external policy and raises a `ValueError` if called directly to pick actions.

## Understand the losses and objectives

Write a recorded transition as `(s, a, r, s', d)`, where `d` is `duration_s` in seconds. Each value method reads the recorded scalar reward `r` and sets the continuation weight `b` to `0.0` when `terminated` is true, or `gamma_per_second ** d` otherwise. A truncated record still bootstraps from its successor observation `s'`, assuming that `s'` captures the true state before any reset. Whenever a study defines a genuine finite horizon, mark those final rows as terminated so bootstrapping stops cleanly.

Consider the timing effect of `gamma_per_second`. With a per-second discount of `0.99`, a six-second decision receives a continuation weight of `0.99 ** 6`, which equals `0.9415`. Because the collector aggregates rewards into one scalar per decision, the offline learner cannot reconstruct discounting inside the interval itself. Pick a discount consistent with how decisions were recorded.

All five value methods freeze a copy of the heads (`deepcopy(heads)`) at the start of every epoch to build targets during that epoch's minibatch passes. One epoch executes a single pass over training decisions and need not solve the regression problem exactly. These small reference networks illustrate the objectives from the cited papers, though architectures, update schedules and regularisation differ from the original authors' code.

### Behavioural cloning

The policy head outputs logits over discrete requests and minimises mean cross-entropy against recorded requests, ignoring rewards entirely. Check held-out request agreement across traffic conditions before assuming faithfulness. Even high accuracy on logged observations cannot guarantee good traffic performance once a policy starts steering queues into unfamiliar states. See [Ross, Gordon and Bagnell on imitation learning under changing state distributions](https://proceedings.mlr.press/v15/ross11a.html).

### Fitted Q iteration

FQI minimises the mean squared error between `Q(s, a)` and the greedy target `r + b * max_j Q_old(s', j)`, then selects the highest-valued request at inference time. Rarely sampled requests can accidentally collect optimistic value estimates and inflate targets for earlier states. Inspect `action_counts` and state coverage before trusting large predicted gains. This neural adaptation follows the regression principle of [Ernst, Geurts and Wehenkel](https://www.jmlr.org/papers/v6/ernst05a.html).

### Conservative Q-learning

CQL adds `alpha * (logsumexp_j Q(s, j) - Q(s, a))` directly to the squared Bellman error, summing over every discrete request exactly. Increasing `alpha` pushes high value estimates down on poorly covered actions and concentrates mass on recorded actions. Because the penalty scales linearly with `Q` while the regression loss scales quadratically with reward error, inspect both terms separately whenever you change reward units. This reference uses a fixed penalty coefficient for the discrete objective in [Kumar and colleagues](https://arxiv.org/abs/2006.04779).

### Discrete batch-constrained Q-learning

BCQ trains a behaviour classifier by cross-entropy alongside its Q head. For any observation, it retains a request whenever its predicted probability is at least `threshold` times the probability of the most likely request. Suppose two actions receive predicted probabilities `0.9` and `0.1`. With `threshold = 0.3`, the cutoff is `0.27`, so only the first action survives. The current Q network picks the best retained successor request, and the frozen target network evaluates that request for the regression target. This likelihood filter constrains behaviour support, while the signal clock continues to enforce road safety timing. See [Fujimoto and colleagues](https://arxiv.org/abs/1910.01708).

### Discrete implicit Q-learning

IQL fits a state value head from the residual `u = Q_old(s, a) - V(s)`. Squared residuals receive weight `expectile` when `u >= 0` and `1 - expectile` otherwise. An expectile above `0.5` tilts `V(s)` toward better observed actions without maximising directly over unseen next actions. The Q head regresses against `r + b * V_old(s')`. A separate policy head imitates recorded requests weighted by `min(100, exp(beta * u))`. Large `beta` values or unscaled rewards can saturate many weights at `100`, so watch `weight_cap_fraction` closely. All three losses are logged separately in this single-critic discrete adaptation of [Kostrikov, Nair and Levine](https://arxiv.org/abs/2110.06169).

### Fitted Q evaluation

FQE estimates the discounted return expected under an existing deterministic policy `pi` using target `r + b * Q_old(s', pi(s'))`. Supply a frozen callable that returns the same request on repeated calls with the same raw observation, along with a nonempty `target_name`. The saved estimator excludes the target callable itself. See [Le, Voloshin and Yue, Algorithm 3](https://proceedings.mlr.press/v97/le19a.html).

```python
from statistics import mean

estimator = fit(data, "fqe", n_actions=8, seed=7, validation=0.2, held_out=0.2,
                target_policy=policy, target_name="cql-seed-7")
assert estimator.split == policy.split

def initial_values():
    for episode in data.episodes(families=estimator.split.evaluation):
        first = episode.rows[0]
        if episode.header["branch"] is None and first["time_s"] == 0:
            obs = first["observation"]
            yield estimator.action_values(obs)[policy(obs)]

values = list(initial_values())
if values:
    print("Estimated mean discounted return from recorded starts", mean(values))
```

The average above gives each retained episode equal weight. When pooled sources repeat demand seeds, aggregate by seed before measuring spread across traffic. If the logged controller seldom chose the actions preferred by `target_policy`, FQE must extrapolate across nearly every step. Always compare offline value estimates against fresh simulator rollouts before making performance claims.

## Settings, preprocessing and reproducibility

These defaults match `src/junctionrl/batch_learning.py` and keep the fixture fast. Choose reward scaling, discount factor and training epochs on separate calibration data before running a study.

| Setting | Default | Meaning |
| --- | --- | --- |
| `n_actions` | Required | Number of possible discrete requests, at least `2` |
| `seed` | `7` | Family split, weight initialisation and block shuffling |
| `held_out` | `0.2` | Fraction of linked family groups reserved for final evaluation |
| `validation` | `0.0` | Fraction of groups scored after each epoch, leaving a positive training remainder |
| `reward_scale` | `"recorded"` | Optional `"rms"` for the five value-based methods |
| `epochs` | `10` | Complete passes over training decisions |
| `batch_size` | `64` | Maximum decisions per optimiser step |
| `learning_rate` | `0.001` | Adam learning rate |
| `gamma_per_second` | `0.99` | Continuation discount factor raised to `duration_s` |
| `alpha` | `1.0` | Positive CQL penalty coefficient |
| `threshold` | `0.3` | BCQ relative probability cutoff in `(0, 1]` |
| `expectile` | `0.7` | IQL positive residual weight strictly inside `(0, 1)` |
| `beta` | `3.0` | Positive IQL advantage-weighting coefficient |

During `_prepare`, the learner computes feature means and standard deviations exclusively over training observations, applying a scale floor of `1.0` so constant lanes and rare flags avoid division by near-zero values. Each head uses a single hidden layer of 64 rectified linear units with Adam and a gradient norm clip of `10` (`error_if_nonfinite=True`). Training streams blocks of `batch_size * 8` transitions at a time, shuffles within each block and re-reads source files every epoch with no global shuffle. Keep source directory sets and ordering fixed across comparisons.

Because every recorded decision enters one update pass per epoch, long episodes and heavily branched episode families contribute proportionally more weight. The underlying `OfflineData.split` keeps linked episode families and repeated traffic seeds together across partitions, though it cannot detect unrecorded relationships.

### Scale rewards safely

Squared queue penalties can sit orders of magnitude above arrival counts. During a pilot fit, compare `q_loss` against `conservative_penalty` in CQL or check `weight_cap_fraction` in IQL. Setting `reward_scale="rms"` divides every training reward by the root mean square of training rewards (falling back to `1.0` when every reward is zero). Dividing by the RMS preserves zero and avoids shifting variable-duration rewards by a constant per decision. Behavioural cloning ignores rewards and rejects `"rms"`.

The saved file preserves `model.config["reward_divisor"]`. Suppose the divisor is `50.0`. An internal Q estimate of `-2.0` is multiplied back to `-100.0` by `model.action_values(observation)`, restoring the units stored in the dataset (including any scaling applied during recording). Training and validation losses inside `model.history` remain in internal scaled units, so recalibrate `alpha` in CQL and `beta` in IQL whenever changing `reward_scale`.

## Distinguish training metrics from validation families

Every entry in `model.history` stores row-weighted means accumulated across training minibatches. Passing `validation=0.2` adds one evaluation pass over `split.validation` at the end of every epoch while keeping `split.evaluation` untouched. Because rows are weighted equally, larger families contribute more heavily to each mean.

```python
clone = fit(data, "bc", n_actions=8, validation=0.2)
for row in clone.history:
    print(row["epoch"], row["cloning_accuracy"], row["validation/cloning_accuracy"],
          row["validation/policy_loss"])
```

Every metric computed on validation families carries the `validation/` prefix. Watch the subtle difference in `q_loss` between training and validation. During training, the target network is frozen at the start of the epoch. During `_validate`, the epoch's final weights sit on both sides of the Bellman equation, measuring the current fixed-point residual directly.

| Field | Interpretation |
| --- | --- |
| `validation/unseen_request_fraction` | Fraction of validation decisions whose request never occurred anywhere in training. Zero can still hide missing coverage inside specific states. |
| `cloning_accuracy` | Fraction of requests matching the modal prediction of the BC or BCQ imitation head. Cross-entropy appears in `policy_loss` for BC and `behaviour_loss` for BCQ. |
| `support_size`, `supported_fraction` | Mean number of requests BCQ retains per observation and fraction of recorded requests retained. |
| `conservative_penalty` | CQL penalty after multiplying by `alpha`. |
| `weight_cap_fraction` | Fraction of IQL importance weights clamped at `100`. |
| `validation/q_loss` | Mean squared one-step residual on validation families using the epoch's final weights on both sides of the Bellman equation. |

For FQE, use the exact same deterministic continuation policy across training and validation. A small residual on logged states can still coexist with poor return estimates for actions rarely tried in the dataset. Always verify candidate controllers in SUMO before concluding that one policy outperforms another.

## Save and audit a fitted model

`model.save(path)` atomically writes a version-2 PyTorch archive containing the task description, per-action training counts, SHA-256 digest of training transitions (`training_sha256`), split membership, preprocessing tensors, hyperparameters, PyTorch version, epoch history and weights. `load(path)` reads trusted local files on CPU with `weights_only=True`. Optimiser state and raw training data are excluded from the archive, so preserve the original dataset directories and exact code revision for refitting. CPU reproducibility was verified within a single software environment, and no cross-platform or cross-version numerical equivalence is assumed.

For how to gather clean datasets before fitting, see [collection](collection.md). To inspect relabelling and split diagnostics without PyTorch, review [offline analysis](offline.md). When moving to online training diagnostics and matched simulator reports, read [diagnostics](diagnostics.md) and [experiment reports](reports.md).
