# Record SUMO decisions as offline data

In the [first practical exercise](first-run.md), training wrote four episodes into `runs/lesson/policies/15/experience` automatically. Once you start comparing controllers, inspecting rare congestion or testing new reward equations, you will often want to record traffic directly without running a learner. This chapter walks through a starter collection, traces one recorded decision from the raw observation to the executed signal intervals, explains how to pick a recording profile and estimate the cost before scaling up, and finishes by packing a verified local archive ready for [offline analysis](offline.md).

## Run the starter collection

Install the simulation extras in your project environment and run the packaged collection configuration. The configuration schedules `protected_cross` with mixed urban traffic, 180 pedestrians per hour and the queue rule over three 180-second episodes.

```sh
python -m pip install -e ".[gymnasium]"
junctionrl collect --config examples/configs/collection.json --run runs/collection
junctionrl inspect --run runs/collection
```

Open `examples/configs/collection.json` to see what the command requested. The file sets `scenario` to `protected_cross`, `duration` to 180 simulated seconds, `episodes` to 3, `seed` to 1801, `controller` to `queue`, `profile` to `research`, `composition` to `mixed_urban`, `pedestrians` to 180, `reward` to `queue_integral` and `byte_limit` to 50,000,000 decimal bytes. Because the collector assigns consecutive seeds starting at 1801, the three episode identifiers become `protected_cross:1801`, `protected_cross:1802` and `protected_cross:1803`.

If a run stops partway through, repeating the exact same command resumes safely. The writer verifies every completed episode block, skips seeds that are already committed and reruns any missing seed from scratch. Keep the same software environment and configuration when resuming. Changing the policy, demand, timing, reward or recording profile inside an existing directory raises a `ValueError` reporting that the dataset metadata changed, so start a fresh directory whenever you alter an experiment setting.

When you want to record decisions during training or sample fresh trajectories from a saved checkpoint, follow the [online recording exercise](runner-reference.md). That guide covers `--checkpoint-run`, `--policy-seed` and `--checkpoint`, where a frozen policy inherits the observation layout, timing and environment settings from its training manifest and runs on new traffic seeds from your JSON file.

## Follow one recorded transition

Every dataset stores a top-level `manifest.json` alongside one compressed block per episode. Open the starter dataset with `Dataset`, verify its checksums and inspect the first decision of the first episode.

```python
from junctionrl.dataset import Dataset

data = Dataset("runs/collection")
print(data.validate())
header, rows = next(data.episodes())
first = rows[0]
print(header["episode_id"], header["seed"], header["family"])
print(first["time_s"], first["duration_s"], first["action"], first["reward"])
print(first["constraints"])
print(first["executed"])
```

The `manifest.json` file records the schema version, scenario, duration, demand name and hourly rates, vehicle composition, pedestrian rate, signal timing dictionary, controller name, policy provenance, reward name, reward parameters, recording profile, optional intervention notes, runtime versions (Python, platform, SUMO backend and installed packages) and the local source revision when git metadata is available. The episode header adds the `episode_id`, integer traffic `seed`, trajectory `family`, optional `parent` and `branch` fields and transition `count`. Within a dataset, `episode_id` and `time_s` uniquely identify a single decision row.

Trace `first` from start to finish. At `time_s`, the environment hands the controller `observation`, a list of numbers representing the visible queues, signal state and time remaining. Simultaneously, `constraints` captures the stage clock at that decision boundary, including the active stage, committed target, green age, remaining clearance seconds and immediately feasible stages. The controller returns `action`, which is an integer stage request on isolated junctions or a flat list of integers on corridors.

The simulator then advances second by second for `duration_s` simulated seconds, recording the actual traffic light strings in `executed`. Each entry in `executed` pairs a positive integer duration with a list of SUMO state strings in sorted traffic light ID order, and the durations sum to `duration_s`. Remember the 9-second decision at second 45 in the [first exercise](first-run.md), where stage 0 had already run for 21 seconds and the controller requested stage 3. In a recorded trace, that single row shows `action` equal to `3` alongside three executed intervals of 3 seconds each, representing amber for stage 0, all-red clearance and green for stage 3. On pedestrian-enabled networks, a crossing phase can suspend the vehicle clock partway through a hold, so `executed` remains the authoritative record of what drivers and pedestrians actually saw.

At the end of the hold, the row stores `reward`, `next_observation` and the episode boundary flags `terminated` and `truncated`. Under the `research` and `diagnostic` profiles, the row also retains `measurements`, a dictionary of physical readings accumulated across the decision interval, and `traffic_metrics` on completed runs when provided by the environment. Keeping `observation` and `measurements` in separate fields lets later analysts score new reward definitions without leaking privileged simulator quantities into the policy input.

## Choose a recording profile and controller

Selecting the right profile trades recording overhead and disk space against what you can ask of the data later.

| Profile | Per decision | Use |
| --- | --- | --- |
| `minimal` | Controller input and successor, action request, active constraints, signal intervals, original reward, times and episode boundaries | Learning from the original reward |
| `research` | Adds compact queue, delay, waiting, speed and flow measurements. Includes pedestrian readings on enabled networks | Reward reconstruction |
| `diagnostic` | Adds one-second queue traces and downstream measurements | Investigating individual decisions |

The `minimal` profile skips per-vehicle measurement work inside the wrapper when the environment uses its native reward, keeping only signal intervals and core transition fields. Requesting a catalogue reward with `minimal` disables that shortcut because the wrapper must compute the required measurements online to score each decision. Keep the learner's `observation` separate from privileged `measurements` whenever you study partial observability.

You can launch collections directly from Python with `junctionrl.collection.collect`. The example below collects three episodes of mixed traffic on the three-arm `urban_t` layout with a random controller and scores each decision with `modal_queue_length`.

```python
from pathlib import Path
from junctionrl.collection import collect

stats = collect(Path("runs/mixed"), scenario="urban_t", duration=240, seed=2201,
                episodes=3, controller="random", profile="research",
                pedestrians=300, composition="mixed_urban", reward="modal_queue_length")
print(stats)
```

Three built-in controllers are available by name. The `queue` controller requests a stage serving the largest waiting count, `random` samples from the environment's action space seeded with the episode's traffic seed and `fixed` follows the junction's repeating order (or requests stage changes periodically on two-stage networks while the clock still enforces clearance). Passing any other string raises a `ValueError`.

To record a custom rule or a trusted trained checkpoint, pass a Python callable that accepts a copy of the observation array and returns an integer stage or a corridor action vector. Supply a `provenance` dictionary containing a nonempty `name` key, because omitting `name` raises a `ValueError`.

```python
from pathlib import Path
from stable_baselines3 import PPO
from junctionrl.collection import collect

model = PPO.load("path/to/model.zip", device="cpu")

def policy(observation):
    return model.predict(observation, deterministic=True)[0].item()

collect(Path("runs/policy"), scenario="protected_cross", controller=policy,
        provenance={"name": "ppo-41", "checkpoint": "step-90000",
                    "exploration": "deterministic"}, duration=900)
```

Record the real checkpoint identity inside `provenance` so later readers can trace every trajectory back to exact weights. Recurrent policies carry hidden state from one decision to the next and need a fresh initial state for every episode, so invoke a fresh callable per episode while keeping the policy version fixed. The optional `interventions` parameter stores descriptive metadata for an external controller's event schedule and does not trigger traffic disruptions inside SUMO.

## Interpret the stored measurements

Queue definitions follow the layout geometry. Single-crossroad scenarios (`single_cross`, `short_blocks`, `right_turns` and `arterial_lanes`) group incoming lanes into four approach queues. Generated junctions (`urban_t`, `arterial_cross`, `protected_cross`, `skewed_arterial` and `five_leg`) report one reading per incoming lane. Corridors (`tee`, `pair`, `arterial3` and `short_pair`) report four approaches per signal in north, east, south and west order, emitting zero for an absent arm such as the missing north leg of a T-junction.

Every queue reading counts vehicles moving below 0.1 m/s on the monitored lanes at the end of a simulated second. Across a decision, `queue_seconds` sums those per-second totals, while `queue_squared_seconds` accumulates the sum of squared lane or approach counts and `queue_total_squared_seconds` accumulates the square of the combined total. Keeping those two squared sums separate preserves the difference between uneven queues and overall congestion. Each empty lane or approach reading adds one to `empty_seconds`.

Waiting and speed metrics come from vehicles currently on the monitored incoming lanes. `wait_seconds` accumulates one stopped vehicle-second per vehicle below 0.1 m/s, while `max_wait_seconds` and `wait_variance_seconds_squared` capture the longest and spread of individual waiting times at the decision boundary. `stops` increments when a vehicle previously observed moving falls below 0.1 m/s. Speed normalisation divides each vehicle's speed by its own allowed speed. The `time_loss_seconds` proxy sums the positive part of one minus that ratio each second, while `entry_time_loss_seconds` tracks cumulative loss only across vehicles still present in the monitored area, starting from an empty prior window at reset.

The `demand` field stores the exogenous hourly arrival rate configured for the final second of the decision. On `urban_t` and `tee` the missing north arm is excluded, on corridors each extra junction contributes the east and west rates, and on `five_leg` the northeast branch adds 0.225 times the combined east and west rate. Treat `demand` as privileged information that a field controller would normally have to estimate. Demand-normalised rewards in the catalogue require a strictly positive reading and fail if `demand` is zero.

Flow and signal counts complete the picture. `throughput` counts vehicles that leave the incoming lanes and clear internal junction links (including short connectors traversed inside one second), so a vehicle travelling through a corridor can contribute once at each signal it crosses. On pedestrian-enabled networks, waiting readings count stopped pedestrians before their first crossing and `pedestrian_throughput` counts completed crossings. A `switches` event fires when an amber character `y` appears in a signal state string where the previous second had none, while `clearance_seconds` counts signal-seconds containing `y` or lacking both `G` and `g`. Diagnostic runs also record `network_pressure` across distinct incoming and outgoing lanes per signal, `downstream_occupancy` as a fraction between zero and one and `spillback_seconds` against an illustrative storage capacity of one vehicle per 7.5 m of outgoing lane (floored at one). Calibrate that storage assumption before applying it to real roads.

Check the [reward catalogue](rewards.md) for exact equations. On single-crossroad environments the default reward is `queue_sum`, which samples only the final queue. On generated junctions and corridors the default is `queue_integral`, which integrates queue counts across every second in the hold. Request `queue_integral` explicitly in `collection.json` when you want consistent metadata across layouts, then check that the record contains the measurements needed for any later analysis. Selecting a supported downstream reward turns on its measurements automatically. Choose the diagnostic profile if you want these values for later relabelling under another reward. Pedestrian rewards require pedestrian demand. Rewards that need separate downstream queue arrays require a different source of measurements.

## Estimate time and storage before scaling up

A small collection finishes in seconds, whereas tens of thousands of episodes quickly occupy hundreds of megabytes or hours of wall time. Before launching a large campaign, project both cost and disk usage from the calibration measurements in [docs/results/collection-costs.json](results/collection-costs.json), which were collected on a Windows laptop using Python 3.11.5 and libsumo 1.29.0 with four 900-second near-saturation episodes per layout and profile.

```sh
python -m junctionrl.estimate --report docs/results/collection-costs.json --scenario protected_cross --profile research --episodes 10000 --workers 2 --existing-gb 32 --temporary-gb 2
```

In that example, reserving 32 decimal GB for existing files and 2 decimal GB for working space gives roughly 415 MB of compressed episode data, 34.415 GB overall and about 64 minutes of wall time across two worker processes. Always inspect `fits` in the JSON output before scheduling. The estimator multiplies the largest observed compressed episode block (`41,499` bytes for `protected_cross` `research`, `8,368` bytes for `minimal` and `51,256` bytes for `diagnostic`) by the episode count and adds one fixed metadata allowance per active worker. Actual episodes can exceed the benchmark maximum, so keep headroom for archives, logs, checkpoints and concurrent work.

The measured median throughput in [resource planning](performance.md) explains why the profile choice matters so much. On `protected_cross`, four 900-second episodes (1,200 decisions) took a median 1.57 s with `minimal` (28.7 bytes per decision, compression factor 8.5), 2.54 s with `research` (139.0 bytes per decision, factor 4.0) and 3.21 s with `diagnostic` (171.3 bytes per decision, factor 4.5). Turning on `research` measurements nearly doubled elapsed time compared with `minimal` and multiplied storage nearly fivefold. On your own hardware or with different demand, fleet composition or layout, run a local calibration first with `python examples/profile_collection.py --duration 900 --episodes 4 --output collection-benchmark.json`, then feed that file into `python -m junctionrl.estimate`.

## Version 2 storage and local archiving

Each episode lives in its own `<sha256(episode_id)>.episode` file. The writer stores each boundary observation once, arranges identical field types into columns, serialises the structure as canonical JSON without `NaN` values and compresses it with zlib at level 6. Keeping the format on standard-library JSON and zlib allows any Python environment to validate and read a dataset without SUMO or PyTorch. The reader still accepts version 1 files, while new writes always use version 2 in an empty directory.

To protect against crashes and concurrent writes, `DatasetWriter` acquires an OS file lock, writes each block to `.episode.partial`, flushes and calls `os.fsync`, and atomically replaces the target file. Both `manifest.json` and every episode block carry SHA-256 digests verified on read. Keep the entire directory intact when copying data to another machine.

The `byte_limit` argument caps total logical file size inside one dataset directory, accepting integers from 65,536 to 100,000,000,000 bytes (100 decimal GB) with a default of 1,000,000,000 bytes (1 decimal GB) and a 32,768-byte reserve for metadata overhead. If a new episode would cross that ceiling, writing aborts with a `ValueError` before modifying existing blocks. Leave raw datasets untouched and compute derived views during [offline analysis](offline.md).

When you are ready to bundle a closed dataset for local transfer, call `data.archive("runs/collection.zip", byte_limit=50000000)`. The helper locks the dataset, validates every episode, packs `manifest.json`, all `.episode` files and a `SHA256SUMS` inventory into a temporary ZIP inside the destination's parent directory, verifies `testzip()` and the size ceiling, and publishes the file with `os.link`. It refuses to overwrite an existing archive and requires a local filesystem supporting hard links with room for both the original directory and the archive. The command stays completely local.

With a verified collection on disk, move to [offline analysis](offline.md) to inspect reward availability, relabel transitions, separate episode families across splits and check coverage.
