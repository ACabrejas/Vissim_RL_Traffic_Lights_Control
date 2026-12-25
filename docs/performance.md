# Plan time, storage and compute for a collection

Before launching a large data collection, decide how much time and disk space the run will consume and whether your local computer can carry it comfortably. Layout, traffic demand, recording profile, episode length and worker count all shape the final bill. Consider 10,000 episodes lasting 900 simulated seconds each. Together they span 2,500 hours of simulated traffic, and at three-second decisions they produce three million transitions.

## Check a budget before launching SUMO

The repository includes a [calibration report](results/collection-costs.json) recorded on a Windows laptop with Python 3.11.5 and libsumo 1.29.0. That historical file records the pre-rename distribution key `rl-tsc` 0.1.0 in its `runtime.packages` block because it was captured before the package became `junctionrl`. From a source checkout you can project a proposed job without starting SUMO.

```sh
python -m junctionrl.estimate --report docs/results/collection-costs.json --scenario protected_cross --profile research --episodes 10000 --workers 2 --existing-gb 32 --temporary-gb 2
```

In this command, `--existing-gb 32` reserves 32 decimal GB for files already on disk and `--temporary-gb 2` keeps 2 decimal GB free for working files. Substitute the real footprint and safety margin of your own machine. The estimator in `src/junctionrl/estimate.py` defines one GB as 1,000,000,000 bytes and enforces a configurable total limit up to 100 decimal GB.

Walk through the arithmetic printed by the command. The largest observed `research` episode block on `protected_cross` occupies 41,499 bytes, and each active worker adds 1,392 bytes of fixed dataset metadata. Across 10,000 episodes and two workers, the projected dataset size is `10,000 × 41,499 + 2 × 1,392`, which equals 414,992,784 bytes or about 415.0 MB. Adding the 34 GB reserved for existing files and temporary space gives 34,414,992,784 bytes, or roughly 34.415 GB, well inside the 100 GB ceiling. Under the same reservations the command reports `maximum_episodes_under_limit` as 1,590,399 and `fits` as `true`.

For runtime, the median four-episode `research` batch took 2.5424 seconds, or 0.6356 seconds per episode. Dividing 10,000 episodes at that rate by the measured two-worker speedup of 1.655 produces 3,840.6 seconds, close to 64.0 minutes. Because the estimator assumes each future episode reaches the largest observed compressed block, a heavily congested episode outside the calibration sample can still exceed that figure. The estimate also models data collection under a queue controller alone. Neural-network updates, saved model checkpoints, off-policy replay buffers, report exports and compressed archives need their own allowances on disk and in wall time.

## Interpret the calibration measurements

Each row in the calibration report ran four 900-second episodes of `near_saturation` demand with traffic seeds 1021 to 1024, repeated three times for a total of 1,200 decisions per batch. The baseline row runs the same queue rule with recording disabled. Every timed batch includes simulator startup, data writing and shard validation. The table reports median elapsed seconds, with the full minimum-to-maximum range in parentheses.

| Layout | Profile | Seconds per four episodes | Decisions/s | Bytes/decision | Compression factor |
| --- | --- | ---: | ---: | ---: | ---: |
| Protected cross | Disabled | 1.29 (1.28–2.26) | 933 | — | — |
| Protected cross | Minimal | 1.57 (1.45–1.73) | 765 | 28.7 | 8.5 |
| Protected cross | Research | 2.54 (2.52–7.69) | 472 | 139.0 | 4.0 |
| Protected cross | Diagnostic | 3.21 (2.59–7.14) | 374 | 171.3 | 4.5 |
| Two-signal corridor | Disabled | 1.30 (1.28–1.41) | 920 | — | — |
| Two-signal corridor | Minimal | 1.45 (1.44–1.54) | 827 | 34.5 | 10.1 |
| Two-signal corridor | Research | 2.58 (2.53–2.75) | 464 | 127.5 | 4.8 |
| Two-signal corridor | Diagnostic | 2.73 (2.69–2.76) | 439 | 164.3 | 5.0 |

Because every repeat replayed the exact same traffic seeds, the spread between minimum and maximum seconds reflects background load on the shared laptop. Notice the upper spikes of 7.69 s and 7.14 s on `protected_cross`. Using the median prevents one slow repeat from dominating the planning figure, while keeping the range visible warns you that real wall times can stretch when other programmes contend for the CPU or disk.

Turning on `research` recording roughly doubles the median time on both layouts because SUMO has to extract extra per-vehicle and approach measurements at every second. The bytes-per-decision column counts manifests and block headers alongside the compressed payloads. The compression factor divides `raw_column_bytes` by `compressed_column_bytes`, so a factor of 4.0 indicates a compressed block roughly one quarter of the uncompressed column text. Whenever a study needs only signal histories and observed states without additional reward rescoring inputs, choosing `minimal` saves both time and storage. Read the [collection guide](collection.md) to confirm which fields each profile retains.

## Benchmark one learner before choosing a worker count

To time a learner, keep the traffic demand, simulator version, reward, policy seed, recording settings and CPU thread limits fixed. Start with a warm-up. Then alternate which version runs first and retain the results from each pair. Time training, checkpoint validation, evaluation and reporting separately. Once you have checked the measurements and recordings for parity, test several independent learners in a separate run to measure aggregate throughput.

During 0.4.0 development we ran five alternating pairs comparing source revisions `e88bfbb` and `fb14bf7` on the same Windows laptop with libsumo 1.29.0. Each learner trained PPO on the five-leg arterial network for two one-hour episodes with six-second requests and research recording enabled. All five pairs matched on fixed-action replay, decoded experience, checkpoint weights, counters and legacy traffic outcomes. The additional traffic accounting fields were reviewed separately.

| Measurement, median across five runs | 0.3.0 baseline | 0.4.0 development snapshot |
| --- | ---: | ---: |
| Wall time from training command through report (seconds) | 56.82 | 58.43 |
| Committed training time (seconds) | 11.47 | 11.97 |
| Committed training decisions per second | 104.66 | 100.26 |
| Peak training process memory (decimal MB) | 349.87 | 352.17 |
| Run files (decimal MB) | 1.08 | 1.11 |

The median paired wall-time ratio, baseline divided by candidate, was 0.993, with a range of 0.903 to 1.048; the matched fixed-action replay ratio had a median of 0.975 (range 0.943 to 1.070). This test established comparable serial throughput on the measured workload rather than a serial speedup. Notice how much of the ~57–58 s end-to-end wall time sits outside the ~11.5–12.0 s of committed training: process startup, checkpoint validation, held-out evaluation and figure generation all contribute. Treat these numbers as a concrete local reference (~100–105 committed training decisions/s and ~1.1 MB of run files for two one-hour `five_leg` episodes with `research` recording) rather than a cross-machine forecast. Use [the benchmark script](https://github.com/ACabrejas/JunctionRL/blob/main/examples/profile_study.py) to repeat the comparison with two local checkouts. Supply `--duration 3600 --episodes 2 --pairs 5` and keep the Python and simulator dependencies matched. When you scale to multiple independent learners with `--workers`, measure one worker against two on your own host before committing to a long run.

## Project 10,000 episodes and choose worker counts

Scaling the largest block and median serial rate to 10,000 episodes produces the planning figures below.

| Layout | Profile | Largest block (bytes) | Projected data (MB) | Serial time (hours) |
| --- | --- | ---: | ---: | ---: |
| Protected cross | Minimal | 8,368 | 83.7 | 1.09 |
| Protected cross | Research | 41,499 | 415.0 | 1.77 |
| Protected cross | Diagnostic | 51,256 | 512.6 | 2.23 |
| Two-signal corridor | Minimal | 10,150 | 101.5 | 1.01 |
| Two-signal corridor | Research | 38,319 | 383.2 | 1.79 |
| Two-signal corridor | Diagnostic | 49,682 | 496.8 | 1.90 |

To measure multi-process scaling, two spawned processes each collected four `protected_cross` episodes under the `research` profile. The benchmark compared one worker against two workers and included process startup in both timings. Every episode block matched byte for byte across the serial and parallel schedules. Across three trials, the ratio of serial to parallel wall time ranged from 1.23 to 1.67, with a median of 1.65.

When you omit `--worker-efficiency` and request more than one worker, `junctionrl.estimate` reads that `parallel` block and checks that scenario, profile, worker count and `active_worker_processes` all match the report. Requesting a different combination without `--worker-efficiency` exits with a validation error so the estimator never extrapolates silently from an unmeasured setup. If you supply `--worker-efficiency`, compute it as measured speedup divided by active workers. A value of 1.0 represents ideal linear scaling and serves as an upper bound rejected above 1.0.

These numbers help you choose between local and remote compute. A 10,000-episode `research` collection needing roughly 415 MB of dataset space and just over an hour on two local cores fits comfortably on a modern laptop or workstation. Remote machines become worth considering only when a multi-seed training sweep or long-horizon campaign outgrows local cores, local memory or the time you can leave one computer running. See [local sweeps](sweeps.md) before turning to [cloud runtimes](cloud.md).

## Calibrate on your own machine

Numbers measured on one laptop transfer poorly across different CPU generations, operating systems or SUMO backends. Linux installs run headless SUMO through `traci` by default, while Windows uses in-process `libsumo`. Before scaling a new study, measure your actual host with the bounded calibration script.

```sh
python examples/profile_collection.py --duration 900 --episodes 4 --output collection-benchmark.json
python -m junctionrl.estimate --report collection-benchmark.json --scenario pair --profile diagnostic --episodes 10000 --existing-gb 32 --temporary-gb 2
```

The script writes to temporary datasets and keeps only the JSON file named by `--output`. It accepts durations from 1 to 900 seconds and 1 to 12 episodes per fixture, covering `protected_cross` and `pair` in a single calibration repeat. Internally it imports the compatibility package `rl_tsc` so the same script can benchmark checkouts on either side of the package rename. For a custom demand profile, vehicle composition, pedestrian rate, signal plan or junction layout, gather a matching local timing sample before trusting any multi-hour forecast. Note that on Windows this script enforces in-process `libsumo` and rejects runs configured for `traci`.

## Compare two code versions fairly

When evaluating whether a refactor speeds up collection without changing recorded data, run both trusted source trees in fresh processes inside the same Python environment. The comparison script alternates their execution order across repeats to avoid favouring whichever version runs second on a warm cache.

```sh
python examples/compare_collection_costs.py --before-src ../earlier-checkout/src --after-src src --output comparison.json
```

The default fixture runs four 180-second `near_saturation` episodes on each layout with traffic seeds 1021 to 1024 across three repeats, producing 240 decisions per batch. On every process, `protected_cross` runs first and the `first_reset` measurement spans environment construction through the initial observation, including network generation. Subsequent batches reuse the warm network. Each trial runs inside a subprocess with a 120-second timeout, records SHA-256 fingerprints of both source trees and aborts if the trees change mid-run or if simulated seconds, decision counts or episode block digests disagree.

The [matched collection comparison](results/collection-comparison.json) compares the codebase before and after moving signal constraints and baseline requests into the environments and sharing the collection loop. Medians across three repeats on Windows with libsumo 1.29.0 appear below.

| Layout | Workload | Before (s) | After (s) |
| --- | --- | ---: | ---: |
| Protected cross | First reset | 0.288 | 0.276 |
| Protected cross | Recording disabled | 0.342 | 0.327 |
| Protected cross | Minimal | 0.403 | 0.416 |
| Protected cross | Research | 0.488 | 0.487 |
| Protected cross | Diagnostic | 0.522 | 0.523 |
| Two-signal corridor | First reset | 0.132 | 0.124 |
| Two-signal corridor | Recording disabled | 0.346 | 0.328 |
| Two-signal corridor | Minimal | 0.389 | 0.380 |
| Two-signal corridor | Research | 0.584 | 0.538 |
| Two-signal corridor | Diagnostic | 0.608 | 0.564 |

Unrecorded batches finished roughly 5% faster on both layouts. Research throughput moved from 492 to 493 decisions per second on `protected_cross` and from 411 to 446 decisions per second on `pair`. Every one of the 72 recorded episode blocks stayed byte-identical across both versions. Treat these figures as evidence about a 180-second fixture on one Windows machine, and re-run the script whenever you measure a larger change.

## Budget trajectory reconstruction and branching

Testing counterfactual signal requests costs more than recording a forward run because verified replay starts from second zero and checks every prefix frame up to the fork. In a separate 91-second fixed-control fixture on Windows with libsumo 1.29.0, recorded alongside the calibration data in [docs/results/collection-costs.json](results/collection-costs.json), capturing the full microscopic reference in memory took a median 0.134 s. Replaying the 54-second prefix and testing a single 29-second alternative took a median 0.161 s. Writing the resulting 10 transitions took a median 0.095 s and occupied 1,506 bytes including the manifest.

As the fork moves later into an episode, prefix replay dominates the budget. Suppose you compare eight distinct requests at second 600 with a 30-second continuation. Each branch simulates 630 seconds, so the eight alternatives alone consume 5,040 simulated seconds before counting the initial reference recording and dataset writes. Keep in mind that a learner checkpoint preserves weights and optimiser state for further training. A replay reference or recipe preserves the microscopic traffic history. Continue to [replay and branching](reconstruction.md) to verify a reference before launching counterfactual branches, or move to [local sweeps](sweeps.md) to schedule independent jobs across CPU cores.
