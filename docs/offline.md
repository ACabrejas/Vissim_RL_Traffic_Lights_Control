# Analyse and relabel recorded transitions offline

Once trajectories are saved by [collection](collection.md) or online training, you can audit, relabel, project and split them using only the Python standard library. No simulator process starts and the raw compressed blocks stay unchanged on disk. This chapter shows how to stream complete episodes safely, test whether an alternative reward can be computed from saved measurements, keep related trajectories together across data splits and estimate observed returns from the logged policy.

## Read complete episodes safely

Use the three episodes saved by the [collection exercise](collection.md). From the same working directory, check that `junctionrl inspect --run runs/collection` reports 180 decisions. If you have moved the dataset, replace the directory name throughout this chapter.

Create an `OfflineData` view over one or more dataset directories or already open `Dataset` objects. Optional exact metadata filters passed in `where` select matching sources, and the reader deduplicates sources by resolved path before visiting them in sorted path order.

```python
from junctionrl.offline import OfflineData

data = OfflineData(["runs/collection"], where={"scenario": "protected_cross"})
for episode in data.episodes():
    print(episode.source, episode.header["episode_id"], len(episode.rows))
```

Expect three rows of output, with 60 decisions in each. To combine collections, pass both directories in the list. For instance, if you repeat collection under a fixed plan in `runs/fixed`, use `OfflineData(["runs/collection", "runs/fixed"])` and check that the recorded controller names differ.

Each recorded trajectory can be a full run, a truncated segment or a counterfactual branch. Every call to `episodes()` opens one compressed block at a time, validates its SHA-256 digest and confirms decision ordering and observation continuity before yielding an `OfflineEpisode`. Each `OfflineEpisode` exposes `source`, `metadata`, `header` (holding `episode_id`, `seed`, `family`, `parent`, `branch` and `count`) and an immutable tuple of sequential decision dictionaries in `rows`. Always use `episodes()` whenever a calculation needs trajectory boundaries, such as discounted returns, recurrent state resets or per-episode averages.

Check the metadata keys you pass to `where` carefully. Any dataset lacking a requested key or holding a different value is excluded silently, so verify that `data.datasets` contains the expected directories before trusting downstream counts.

## Check availability and relabel rewards

Relabelling lets you score the exact same physical decision history under a different objective from the [reward catalogue](rewards.md). Before asking for a new reward, inspect which fields actually exist across your selected transitions. `reward_availability()` returns a dictionary keyed by catalogue reward name reporting `available`, `missing` counts and `invalid` counts (such as zero values on fields that must be strictly positive). `available_rewards()` lists rewards whose measurement requirements are met on every selected row. A reward can still need a parameter. For example, the recorder supplies pedestrian waiting time, but you choose the scale that caps its contribution to `modal_average_speed_wait`. Look for `required_parameters` in the status of any reward with parameters that have no default.

```python
from junctionrl.offline import OfflineData

data = OfflineData(["runs/collection"], where={"scenario": "protected_cross"})
status = data.reward_availability()
print(status["wait_time_ad"])
name = "modal_average_speed_wait"
print(status[name].get("required_parameters", []))
if status[name]["available"]:
    rows = data.transitions(reward=name, parameters={"max_wait_seconds": 40})
    print(next(rows)["reward"])
if "queue_mean" in data.available_rewards():
    for batch in data.batches(64, reward="queue_mean", projection="queues_stage"):
        print(len(batch))
```

When you pass `reward="queue_mean"` to `transitions()`, `batches()` or `sample()`, each returned dictionary is a fresh copy with `reward` replaced by the recomputed score. The recorded `action`, `executed` signal intervals, `time_s`, `duration_s`, `constraints` and boundary flags remain unchanged. If a row lacks a required measurement record or field, or if scoring fails (for example, dividing by a zero `demand` estimate or omitting a required parameter like `max_wait_seconds` for `modal_average_speed_wait`), `OfflineData` raises a `ValueError` naming the dataset path, episode identifier and timestamp in seconds.

One historical reward gets special treatment offline. The archived `total_delay` callable treats a missing native reading as zero, whereas `OfflineData` explicitly requires the `delay` field to be present so an unrecorded measurement can never be confused with an observed zero delay.

Observation projections reshape both `observation` and `next_observation` without touching the stored files. Use `recorded` for the original vector, `queues` for incoming queue counts alone, `queue_presence` for binary indicators showing whether each queue is above zero and `queues_stage` for incoming queues followed by current stage indices. Projections recognise single crossroads (six entries), generated junctions (incoming lane queues plus five clock and time fields) and corridors (twelve entries per signal plus remaining episode fraction). Unrecognised vector lengths or unknown scenario names raise a `ValueError`, and you should verify that all combined sources share compatible lane and stage layouts before stacking arrays or comparing actions.

Keep the scientific meaning of relabelling clear. Changing the reward alters the number attached to each recorded decision. The actions, queues and arrivals inside the transition still arose from the original logging controller and its continuation policy.

## Separate families and traffic seeds

A reliable evaluation keeps correlated episodes apart. Suppose a dataset contains one source episode and seven counterfactual branches produced by [replay and branching](reconstruction.md), all sharing `family=source.id`. Or suppose both `runs/fixed` and `runs/queue` tested the same arrival schedule under traffic seed 40. Splitting at the individual transition level would leak closely related rows across training and evaluation, making scores look artificially optimistic.

```python
from junctionrl.offline import OfflineData

data = OfflineData(["runs/collection"])
split = data.split(seed=314, validation=0.2, held_out=0.25)
training = data.sample(32, seed=2718, families=split.train, balance_by=("demand",))
evaluation_coverage = data.coverage(families=split.evaluation, projection="queues_stage")
print(len(split.train), len(split.validation), len(split.evaluation))
for group in evaluation_coverage:
    print(group["condition"], group["transitions"], len(group["observed_state_actions"]))
```

`data.split()` solves both leakage routes at once. It links together every episode family and every repeated traffic `seed` across all supplied datasets into connected groups using a union-find pass, then assigns entire groups into `split.train`, `split.validation` (for model selection and hyperparameter tuning) and `split.evaluation` (also exposed as `split.held_out`, reserved for final scoring). Every branch generated from a source episode therefore lands in the same partition as its parent, and two controllers run on the same traffic seed land together as well.

By default, `split()` stratifies groups on `("scenario", "demand", "composition", "pedestrians")`. Pass `stratify_by` with another tuple of metadata keys to change the strata. Splitting requires at least two independent groups when `validation` is zero, and at least three groups when `validation` is positive, raising a `ValueError` if your dataset is too small.

Always inspect the resulting partitions with `coverage()` before training or scoring, especially when strata are small. `coverage()` reports `episodes`, `branches`, `transitions`, `simulated_seconds`, distinct `families` and `requested_actions` per stratum. Supplying a `projection` adds `observed_state_actions`, helping you spot actions or queue states that appear in evaluation yet never appeared in training.

With this three-episode example the training partition contains only 60 decisions. We request 32 so that a draw without replacement can succeed. If you ask for 64, the sampler tells you how many rows actually matched. Check the split and filters before reducing the sample size.

The two iteration helpers answer different needs. `batches(size, **selection)` yields consecutive tuples of up to `size` decisions, which means a single batch can span the end of one episode and the start of the next. Inspect `terminated` and `truncated` on each row whenever episode breaks matter. `sample(count, seed=..., **selection)` uses reservoir sampling to draw transitions uniformly without replacement. Supplying `balance_by=("demand",)` allocates draw slots one at a time in round-robin order across shuffled strata and redistributes slots whenever a stratum runs out of decisions. If your study weights every episode equally regardless of length, iterate over `episodes()` and sample inside your own loop.

## Estimate observed returns and reconstruct signals

From a source checkout with only the base package installed, you can estimate discounted returns directly under the logged controller with `examples/offline.py`.

```sh
python examples/offline.py runs/collection --max-episodes 100 --gamma-per-second 0.99
```

The script selects episodes that start at time zero, have no branch label and end with `terminated=True` and `truncated=False`. The limit applies after filtering. If all trajectories are branches or incomplete, the script returns an empty list.

For each qualifying episode the script works backwards, discounting the continuation by `gamma_per_second ** duration_s` at each decision boundary. SB3 applies a single `gamma` per decision. To match an interval reward with a discount horizon of `discount_s`, use `exp(-1 / discount_s)` as the per-second factor.

The report groups returns by scenario, controller, reward name and settings, initial observation and initial request. This keeps different interval reward scales and discount horizons separate. Read `samples` alongside `observed_mean_return` to see how often each pair occurred. If several checkpoints share the same controller name, select one dataset at a time to estimate each checkpoint's return.

With the SUMO and Gymnasium extras installed, you can also run the built-in self-contained demonstration.

```sh
python examples/offline.py --collect runs/offline-demo
```

That command collects two 30-second `protected_cross` episodes starting at seed 72 under the queue controller with the `research` profile, expands the first episode's saved signal intervals second by second, relabels its decisions with `queue_mean` and prints coverage and observed values. Under the hood it calls `signal_seconds(episode)` from `junctionrl.offline`, which yields `(time_s, tuple_of_indications)` without launching SUMO. Any gap, invalid duration, non-string state or changing signal count inside `executed` raises a `ValueError` naming the offending timestamp.

Offline relabelling answers what score an existing trajectory would have earned under a different equation. To ask what traffic would have done after choosing a different signal request, continue to [replay and branching](reconstruction.md).