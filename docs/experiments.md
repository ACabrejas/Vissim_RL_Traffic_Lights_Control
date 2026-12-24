# Compare controllers on matched traffic

Before trusting a learned policy, you need a clean baseline comparison where every controller faces the same road geometry and the same scheduled vehicles. This chapter introduces `junctionrl-compare`, a command-line helper in `junctionrl.experiment` for isolated two-stage crossings, and shows how to read its traffic metrics and record evenly spaced queue traces. Use `junctionrl-compare` for quick baseline comparisons across layouts and demands, and keep the main `junctionrl` CLI for training, checkpoint validation, evaluation, reporting and dataset inspection.

The default `single_cross` junction has four 1 km arms with one incoming lane per approach and straight movements only. Stage 0 serves north–south and stage 1 serves east–west. The fixed plan alternates 25 seconds of green and three seconds of amber with zero all-red. The `longest_queue` responsive rule checks the total halting counts on each axis and requests the busier axis, keeping its current stage on ties. Holding extends green by three seconds, while switching spends three seconds in amber and six seconds on the new green. Review those intervals in [signal timing and discounting](timing.md) before changing timing parameters.

In Python, you can also test the built-in `actuated` rule, which yields to a waiting opposing queue when the active queue clears or after 15 seconds of green if the opposing queue is larger. Passing `detailed=True` adds per-axis summaries, stage switch counts, green seconds and the longest occupied red interval per axis.

```python
from junctionrl.control import TwoStageTiming
from junctionrl.demand import PROFILES
from junctionrl.experiment import actuated, evaluate

metrics = evaluate(
    actuated, seed=1001, duration=900, demand=PROFILES["arterial"],
    timing=TwoStageTiming(maximum_green_s=45), detailed=True,
)
print(metrics["by_axis"]["east_west"])
print(metrics["max_occupied_red_s_by_axis"])
```

The `max_occupied_red_s_by_axis` field counts the longest unbroken stretch of seconds during which an axis had at least one halted vehicle and lacked green, including amber and all-red clearance. Setting `maximum_green_s=45` prevents the busier axis from holding green indefinitely while side-street vehicles wait.

## Choose a layout and demand

Every comparison picks one road layout and one named demand profile from `junctionrl.demand`. The first entry in each row is the default.

| Option | Values |
| --- | --- |
| `--scenario` | `single_cross`, `short_blocks`, `right_turns`, `arterial_lanes` |
| `--demand` | `balanced`, `arterial`, `tidal`, `near_saturation`, `overnight` |

Each seed fixes an independent Bernoulli arrival draw for every approach and second inside `iter_departures`. The `balanced` profile applies ten equal hourly-rate bins of 180, 330, 600, 430, 240, 240, 430, 600, 330 and 180 vehicles per hour on every approach. The other four profiles use five equal bins. `arterial` loads north and south heavily (420 to 840 vehicles per hour) against light side streets (120 to 210), `tidal` reverses a peak between north and south while holding east and west at 240, `near_saturation` schedules 720 to 780 on all approaches and `overnight` stays between 30 and 60. The arrival probability during each second equals the bin rate divided by 3,600. Changing `duration` compresses or stretches the bins evenly across the episode, so always hold duration and seed identical when pairing two controllers.

To define your own schedule in Python, pass `DemandProfile(((600, 300), (150, 150), (300, 600), (150, 150)))` from `junctionrl.demand`. Rows follow north, east, south and west order, and each row holds integer vehicles per hour between 0 and 3,600 in equal portions of the episode. In this example, north and south swap loads halfway through the run.

With the `sumo` extra installed and your virtual environment active, try the two-lane arterial layout on arterial demand.

```sh
junctionrl-compare --scenario arterial_lanes --demand arterial --eval-seeds 1001 --eval-seconds 600
```

On Windows with SUMO 1.29.0, both controllers scheduled and inserted 260 vehicles. Fixed timing completed 185 trips and averaged 2.655 halted vehicles. Longest queue completed 186 trips and averaged 0.760 halted vehicles. To isolate the effect of adding lanes, rerun the command with only `--scenario` changed to `single_cross`. Compare controllers within each layout before interpreting differences between road geometries, because shorter exit arms let vehicles finish sooner even when signal timing behaves identically.

In Python, call `compare(scenario="short_blocks", demand="tidal")` from `junctionrl.experiment`. Lower-level `evaluate`, `SingleCross` and `SingleCrossEnv` accept the same scenario key and any `DemandProfile` object such as `PROFILES["tidal"]`.

The original `single_cross` plus `balanced` combination writes JSON `schema_version` 2 for backwards compatibility, storing a single `hourly_rate_per_approach` list under `demand`. Every other combination writes `schema_version` 3, adding the layout key in `scenario`, road geometry details under `layout` (`network_filename`, `arm_length_m`, `lanes_per_approach_nesw` and `right_turn_share`) and separate approach series under `demand.hourly_rates_by_approach`. Both schemas report the exact same paired traffic metrics. For an extended comparison using the `actuated` policy across all four layouts, see [layouts](layouts.md).

## Reproduce the reference comparison

The packaged networks define 1 km arms (150 m in `short_blocks`) with a 13.89 m/s speed limit and turnarounds disabled. If you edit the geometry, run `python examples/build_network.py` with the `sumo` extra installed. The builder regenerates all four layouts into `src/junctionrl/data/`, checks link ordering and phase strings, and verifies that no two green movements conflict before writing the XML files.

Run the reference three-seed comparison over a full simulated hour with teleporting disabled (`--time-to-teleport -1`).

```sh
junctionrl-compare --eval-seeds 1001 1002 1003 --eval-seconds 3600 --output comparison.json
```

The [recorded output from SUMO 1.29.0](results/controls.json) summarises these three matched pairs.

| Seed | Scheduled | Fixed arrivals | Responsive arrivals | Fixed mean queue | Responsive mean queue |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1001 | 1,449 | 1,412 | 1,412 | 3.77 | 4.37 |
| 1002 | 1,423 | 1,387 | 1,389 | 3.66 | 4.24 |
| 1003 | 1,416 | 1,377 | 1,377 | 3.12 | 3.78 |

Look closely at seed 1002 because it shows why a single headline metric can mislead you. Both controllers inserted all 1,423 scheduled vehicles, and `longest_queue` finished two more trips (1,389 against 1,387), leaving 34 unfinished vehicles inside the network against 36 under fixed timing. Judging only by completed trips would favour `longest_queue`. On the same seed, mean queue rose from 3.66 to 4.24 halted vehicles, total vehicle time loss rose from 50,461.3 to 64,480.0 vehicle-seconds and total vehicle waiting time rose from 13,165.0 to 15,270.0 vehicle-seconds. Fixed timing achieved lower mean queues and lower time loss on all three seeds. On a synthetic balanced junction, reactive switching spent extra time in amber clearance and gave up usable green. Treat these numbers as evidence for these synthetic scenarios and two simple rules.

## Read what every traffic metric counts

Every run respects the exact trip count identity `scheduled = uninserted + unfinished_in_network + arrived`. `scheduled` counts trips generated by the demand profile. `inserted` counts vehicles that actually entered the road network. `arrived` counts vehicles that reached their exit boundary before the episode ended. When congestion spills back to the start of a short inbound link, SUMO holds arriving vehicles outside the network. Always check `scheduled` against `inserted` first, because a controller that blocks entry can display a deceptively small internal queue.

`mean_queue_vehicles` averages the total halting count across all four approaches once per simulated second, including amber and all-red seconds. `vehicle_time_loss_s` and `vehicle_wait_s` sum vehicle-seconds across every inserted vehicle, including trips still travelling when the clock stops. `mean_arrival_time_loss_s` and `mean_arrival_wait_s` average over arrived vehicles alone and return `null` when zero vehicles finish. Because unfinished trips often include the drivers delayed longest, check the full-network totals alongside the arrival-only means. On seed 1002 above, both measures agreed in direction (`longest_queue` raised arrival-only mean time loss from 35.96 s to 46.09 s and arrival-only mean wait from 9.36 s to 10.93 s). Full field definitions live in the [SUMO TripInfo definitions](https://eclipse.dev/sumo/docs/Simulation/Output/TripInfo.html).

Teleporting stays disabled throughout (`--time-to-teleport -1`) so SUMO never removes a gridlocked vehicle artificially. On high-demand runs such as `near_saturation` on `short_blocks`, queues can therefore grow without hidden resets.

## Record a time series

Decision-boundary observations arrive at irregular spacing whenever a controller mixes three-second extensions with nine-second switches. Any frequency or autocorrelation calculation needs evenly spaced samples. Stream a one-hertz trace directly to CSV with the example script [record_queues.py](../examples/record_queues.py).

```sh
python examples/record_queues.py > queues.csv
```

The script registers `on_sample` on `SingleCross` to write each second as it completes without holding the full episode in memory. The header row is `time_s,stage,indication,north,east,south,west`. The first data row carries `time_s` equal to 1 and reports the halting counts recorded at the end of the first simulated second. `indication` takes `green`, `amber` or `all_red`. During amber and all-red, `stage` still identifies the outgoing green stage. Check the `indication` column when analysing periodicity so you can see whether a queue wave matches the signal schedule itself.

To compare another controller on the same arrival clock, copy [record_queues.py](../examples/record_queues.py) and replace `longest_queue` with your rule. Next, read [signal timing and discounting](timing.md) to handle variable-length steps and elapsed-time value weights, or explore [pedestrians and fleets](pedestrians.md) to add mixed vehicle classes and crossings.
