# What can the controller see?

A controller chooses the next signal request using only the numbers passed to it at the decision boundary. Those numbers can conceal important traffic conditions. On `protected_cross`, a queue count of zero on the north approach can mean an empty road or a platoon of moving vehicles approaching the stop line at 11.1 m/s. A lane detector that reports halting vehicles counts only drivers who have stopped, so a slow-moving queue or a downstream blockage can escape notice until vehicles come to rest. Before selecting a learning method or reading a loss curve, check what the environment exposes and what it leaves out.

## Inspect the observation on `protected_cross`

In `JunctionEnv`, the helper `stage_observation` in `src/junctionrl/observations.py` builds a 19-value vector for `protected_cross`. The first 14 values report halted vehicles on each incoming lane, ordered clockwise starting on the north approach. There are four north lanes, three east lanes, four south lanes and three west lanes. Because turning lanes are counted separately, the controller can tell whether demand sits in the north left-turn lane (`iN_3`) or the north through lanes (`iN_1` and `iN_2`).

The remaining five entries encode the signal clock. Entry 14 is the active stage index (0 to 7), which remains on the outgoing stage throughout amber and all-red. Entry 15 is `green_age_s`, the elapsed seconds of the current green (reset to zero during clearance). Entry 16 is `clearance_left_s`, the seconds of amber and all-red still remaining after the last emitted second. Entry 17 is `target_stage`, the stage committed to receive green next. Entry 18 is the fraction of the episode remaining, `(duration_s - elapsed_s) / duration_s`.

Several physical quantities never enter this vector. Approaching vehicles that are still moving, vehicle speeds, upstream arrival patterns, downstream link occupancy and waiting pedestrian counts are all absent. Pedestrian demand changes both traffic behaviour and signal service because a pedestrian interval can pause the vehicle clock, yet it adds no pedestrian count to the observation. Under `SingleCrossEnv`, the vector is narrower still. It sums lanes into four approach totals, encodes a binary stage and omits `green_age_s` altogether. If a maximum green limit is configured on `SingleCrossEnv`, the simulator can override a hold request using a timer the policy cannot observe.

## Trace how censored counts change decisions

One way to study partial observability is to keep the traffic, the timing plan and the control rule fixed while censoring the reported queue counts. Suppose the four approaches of a two-stage crossing hold `(7, 3, 1, 1)` halted vehicles in north, east, south and west order. With full counts, the north–south total is eight vehicles and the east–west total is four, so the longest-queue rule requests north–south. Capping each approach report at three vehicles changes the vector to `(3, 3, 1, 1)`, turning both axis totals into four. Reducing each approach to a single presence bit changes the vector to `(1, 1, 1, 1)`, turning both totals into two. On either tie the rule holds the active green until a maximum green timer intervenes.

The same distortion occurs across lanes on `protected_cross`, where separate turning bays can carry very different volumes. Imagine a north through lane holding six halted vehicles alongside a north left-turn lane holding one vehicle. Binary presence gives both lanes equal weight, making stage 2 (north–south protected left) look as urgent as stage 0 (north–south through and right) when east–west is clear. In code, `with_queue_cap` in `junctionrl.observations` models this limit for the four-approach `Observation` dataclass used by `single_cross`. It validates that `queues` holds four nonnegative integers and that `cap` is a positive integer, then replaces each count with `min(count, cap)` while leaving `stage`, `green_age_s` and `time_s` intact. Passing a 14-lane `protected_cross` vector directly to `with_queue_cap` raises a `ValueError`, because that helper expects exactly four approach counts. To test lane censoring on `protected_cross`, apply the same `min(count, cap)` rule inside a custom wrapper around the first 14 entries of `JunctionEnv`'s observation before feeding it to the policy.

This adapter models an information limit at the controller interface. Physical loop detection in a real intersection would also require sensor placement, detection zone length and vehicle passage logic.

## Run a matched comparison

The script `examples/limited_observations.py` compares full counts, a cap of three vehicles per approach and binary queue presence on `single_cross` using one controller (`longest_queue`). Run it from the repository root with the [SUMO extra installed](../README.md#quick-start).

```sh
python examples/limited_observations.py --seed 1001 --duration 600 --demand near_saturation --cap 3
```

All three runs receive identical scheduled departures drawn from `near_saturation` demand with seed 1001. Heavy demand lets queues grow on multiple approaches simultaneously, which exposes the effect of losing count detail. Each run uses `TwoStageTiming(maximum_green_s=45)`, giving a six-second minimum green, three-second extensions, three seconds of amber, zero seconds of all-red and a 45-second maximum green. That maximum forces service to alternate even when censored counts produce repeated ties.

With SUMO 1.29.0 and `libsumo` on Windows, every run scheduled and inserted 516 vehicles. The simulator computed the metrics below from the actual halted vehicles and trips under identical measurement rules.

| Queue visibility | Trips completed | Mean queue (veh) | Switches | N–S service gap (s) | E–W service gap (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full count | 241 | 13.145 | 54 | 15 | 15 |
| Cap of three | 307 | 18.772 | 38 | 42 | 33 |
| Binary queue | 311 | 18.360 | 35 | 39 | 29 |

## Interpret the trade-offs

Mean queue averages the total halted vehicle count across simulated seconds. A service gap measures the longest consecutive stretch during which an axis had a queue and received no green, including clearance seconds. In this run, hiding counts above three or above one produced fewer switches and more completed trips, alongside larger mean queues and much longer service gaps on both axes. Fewer switches reduced the time lost to amber clearance, allowing more vehicles to depart within the 600-second window, while longer red stretches let queues accumulate between changes.

Treat this table as a diagnostic illustration for one rule, one layout and one seed. It supports the software mechanism for information-limit tests. It provides no general scientific claim that censored sensing improves junction throughput. Re-run with a different `--seed` or `--demand arterial` to see how those trade-offs shift when approaches load unevenly.

Always verify that scheduled and inserted counts match before attributing a lower queue to better sensing. If a command fails with `ValueError` because `--cap` is below two, remember that `examples/limited_observations.py` reserves `--cap 1` internally for the binary condition so the capped condition stays distinct.

Once you know what the simulator hands to the controller, read [neural network inputs](inputs.md) to see how JunctionRL encodes those physical measurements before a neural policy sees them.
