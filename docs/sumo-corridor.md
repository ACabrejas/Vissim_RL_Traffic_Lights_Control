# Follow a platoon through two signals

A southbound car crosses the first stop line of a main road. The next signal stands 180 m ahead. Travelling at a steady 12 m/s, the car reaches that second stop line 15 seconds later. What changes for that driver, and for vehicles waiting on the cross streets, if the second signal starts its green 15 seconds later as well?

This chapter answers that question with a controlled change to a single timetable setting. The coordinated plan follows a fixed clock with no search and no optimisation step. We start with two signals so you can see one offset clearly, then step through the rest of the corridor family as a sequence of exercises that build from one junction to three junctions and constrained link storage.

## Run a matched pair

Open a terminal in the project root containing `pyproject.toml`, `src` and `examples`, and activate a Python 3.11 environment as shown in the [quick start](../README.md#quick-start). If your environment was installed before the corridor command existed, reinstall the package with the SUMO extras first.

```sh
python -m pip install -e ".[sumo]"
junctionrl-corridor --scenario pair --demand arterial --seconds 180 --seeds 1001 --policies fixed coordinated
```

Both runs start with empty roads and share identical departure schedules drawn from seed 1001. Each signal alternates 25 seconds of green, 3 seconds of amber and 2 seconds of all-red for each axis, completing one cycle every 60 seconds. Under `fixed`, both signals change together. Under `coordinated`, junction 2 runs the same 60-second timetable shifted by 15 seconds. Because the timetable wraps around the cycle, junction 2 starts at second zero inside the east–west green. That wrapping convention prevents an artificial start-up red while keeping the nominal southbound green wave aligned.

| Check on SUMO 1.29.0, seed 1001 | Simultaneous | Shifted |
| --- | ---: | ---: |
| Scheduled / inserted / arrived | 90 / 90 / 58 | 90 / 90 / 59 |
| Mean halted vehicles, network | 9.39 | 7.47 |
| Mean halted vehicles, side roads | 0.51 | 0.88 |
| Stops | 84 | 81 |
| Mean travel time of arrivals (s) | 60.2 | 59.2 |

Read the network total alongside the side roads. On this draw the 15-second shift lowers the mean halted count across the whole network from 9.39 to 7.47 vehicles and trims total stops from 84 to 81. Side-road waiting moves in the opposite direction, rising from 0.51 to 0.88 halted vehicles. Both runs also end before every vehicle clears the network. Fifty-nine of the 90 scheduled cars finish in the shifted run, leaving 31 trips incomplete. Because the mean travel time of arrivals averages only those 59 completed trips, it leaves out the slowest or latest vehicles still inside the corridor. Treat this single-seed table as a check that your installation reproduces the expected physics. Evaluating a policy requires multiple seeds and longer horizons, because startup transients, the cutoff time, demand shape and travel direction all shift the result.

![Southbound vehicle paths on a time–space diagram with stop-line indications and a heatmap of incoming queues at both junctions](results/progression.svg)

In the figure, each thin blue line tracks one southbound car moving downwards along the road as time moves to the right. Read the vertical axis as distance south from the north entry boundary. A sloping line means the vehicle is moving, and a flat horizontal segment means it has stopped. The coloured bands placed at the two stop lines show the southbound indication applied during each second. Green allows southbound traffic through, amber warns of clearance and red stops the approach. Below the trajectories, the heatmap sums halted vehicles across every incoming approach at each junction, including east, west and northbound lanes. A smooth southbound trajectory can therefore sit directly above a dark band in the heatmap if the cross street or the northbound queue builds up behind a red indication.

## Build up the corridor in four exercises

Every multi-signal exercise in this manual uses the same generated arterial family. Starting with one junction removes coordination so you can verify turning movements and split rules in isolation. Adding a second signal introduces downstream observations and a travel-time offset. Adding a third signal chains two offsets together and tests how upstream platoons reshape arrivals downstream. Shortening the spacing between two signals keeps the vehicle counts comparable while testing whether a queue reaches back toward the upstream junction.

| Scenario | Signals | Default spacing | Exercise |
| --- | ---: | ---: | --- |
| `tee` | 1 | None | Serve east–west traffic and the south-to-east turn. |
| `pair` | 2 | 180 m | Compare simultaneous greens with a southbound offset. |
| `arterial3` | 3 | 180 m | Follow successive offsets down a longer road. |
| `short_pair` | 2 | 45 m | Check whether queues reach the upstream end of a link. |

Run each step from the terminal to move along that sequence. The first command examines the single T-junction under balanced demand with fixed timing, queue actuation and Webster-inspired splits. The second tightens a three-signal arterial to 120 m spacing and supplies explicit offsets of 0, 10 and 20 seconds so the nominal 12 m/s wave stays aligned. The third loads a 45 m connecting block near saturation and writes paired results for two seeds to `short.json` so you can inspect spillback behaviour and plot the differences.

```sh
junctionrl-corridor --scenario tee --demand balanced --policies fixed actuated webster
junctionrl-corridor --scenario arterial3 --spacing 120 --policies fixed coordinated --offsets 0 10 20
junctionrl-corridor --scenario short_pair --demand near_saturation --policies fixed pressure --seeds 1001 1002 --output short.json
```

The command line enforces a few guardrails that prevent mismatched runs. Passing `--offsets` requires `coordinated` in `--policies`, because the other plans ignore offsets. Passing each seed or policy name once prevents duplicate rows from sneaking into a batch. Leaving out `--policies` runs all five plans described in the [signal plan guide](signal-plans.md), covering simultaneous fixed timing, coordinated offsets, queue-actuated control, two-stage max-pressure and Webster-inspired splits. When you omit `--offsets` with `coordinated`, JunctionRL sets each junction's offset to its distance south of the first junction divided by 12 m/s and rounded to the nearest whole second. A single junction has no downstream partner to coordinate with, and passing `--spacing` for `tee` raises an error. Once you are ready to compare learned control against those five rules on the same roads, the [PPO training guide](corridor-training.md) adds a sixth policy through `--model`.

The [network guide](corridor-network.md) details how `netconvert` generates the lanes, how non-conflicting movements are verified and where each measurement starts and stops. Read it before attributing a difference in queues to your signal plan.

## Inspect the records

Supplying `--output` writes a single JSON document containing a `schema` integer and a `runs` list. Each entry records the scenario, spacing in metres, demand profile, seed, duration in seconds, policy name, offsets, green lengths, simulator measurements and controller wall time. The five demand names reuse the [existing profiles](experiments.md). Within any comparison pair, keep the demand profile, duration, layout and seed identical. Before reading queue averages, verify that scheduled counts agree across streams, check how many scheduled vehicles never entered the network, and confirm the teleport count.

Three fields carry important measurement boundaries that separate raw simulator output from physical claims. The `blocked_internal_link_seconds` counter sums the number of seconds during which a directed lane connecting two signals contains a halted vehicle whose front lies within 12 m of the upstream lane start. It works as a storage proxy for spillback, though it stops short of proving that an upstream car was physically prevented from entering that link. The `controller_wall_s` timer measures only the Python decision loop, covering signal rule evaluation or model inference. It excludes network loading, SUMO simulation steps and trace capture, and it fluctuates across runs and machines. Finally, adding `--trace` appends one `samples` entry per simulated second. Entry zero records the indications applied across the first second, from time 0 to just before time 1, together with the halted counts and southbound positions measured at second 1. Traces grow quickly, so leave `--trace` off for large batches.

## Plot the same traffic seeds

Before grouping saved JSON records into a chart, verify that every run shares the same SUMO version, spacing, demand profile and horizon. Keep offsets and green lengths constant across all seeds within each policy. When evaluating a trained PPO checkpoint, keep the checkpoint archive and training JSON alongside the replay output and verify that every `ppo` row came from the same model.

Install the plotting and notebook tools with `python -m pip install -e ".[notebook]"`, then open [the corridor notebook](../examples/corridor.ipynb) using `jupyter lab examples/corridor.ipynb`. The notebook draws paired time–space diagrams and compares queue differences by seed. You can also render a paired difference figure directly from `short.json` using Matplotlib and the core package without rerunning SUMO.

```python
import json
from pathlib import Path
from junctionrl.corridor_plots import queue_differences

runs = json.loads(Path("short.json").read_text(encoding="utf-8"))["runs"]
queue_differences(runs).savefig("paired.svg")
```

In the resulting chart, each dot marks one matched traffic seed, each horizontal line spans the observed range across seeds and each diamond marks the mean difference relative to `fixed`. Those ranges describe only the recorded sample. Call `progression(run)` on any traced multi-signal record to inspect vehicle paths over the signal bands, and call `training_curve(report)` on the JSON produced by the corridor training script to inspect completed episode returns. The separate [UXsim exercise](corridor.md) remains available for lightweight macroscopic comparisons. Next, read the [network and measurement guide](corridor-network.md) to examine the exact geometry and boundaries that produced your numbers.
