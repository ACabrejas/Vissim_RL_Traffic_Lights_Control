# Compare traffic signal control across layouts

A control rule that works well on a long, straight crossroads can behave very differently once approaches shorten, lanes double or right turns share an entry lane with through traffic. This chapter keeps a single two-stage signal and the same demand schedules fixed while changing one geometric feature at a time. Across all four variants of `SingleCross`, stage 0 serves north–south traffic and stage 1 serves east–west traffic. The four queue measurements always report total halted vehicles by approach in north, east, south and west order, including on `arterial_lanes` where the north and south counts each sum across two lanes.

| Scenario | Geometry and movements |
| --- | --- |
| `single_cross` | Baseline. 1,000 m arms, one lane per direction, straight movements. |
| `short_blocks` | 150 m arms. Shorter entry links reduce storage and shorter exit links bring trips to the boundary sooner. |
| `right_turns` | 1,000 m arms. Each scheduled vehicle has a 25% chance of turning right from its shared lane. Right turns and through traffic use the same approach green. |
| `arterial_lanes` | 1,000 m arms. North and south have two lanes in each direction. East and west keep one. All traffic goes straight. |

![Reference, short blocks, shared right turns and wider arterial layouts. Arm lengths in metres.](results/layout-guide.svg)

To run quick comparisons from the command line without writing Python, follow the [command guide](experiments.md#choose-a-layout-and-demand).

## Run a layout

From the repository root with the [SUMO extra installed](../README.md#quick-start), run the examples below. Each invocation evaluates one layout and demand pair on traffic seed 2401. On Windows, setting `RL_TSC_BACKEND` to `libsumo` selects in-process SUMO explicitly.

```powershell
$env:RL_TSC_BACKEND = "libsumo"
python examples/compare_layouts.py --scenario single_cross --regime arterial --eval-seeds 2401
python examples/compare_layouts.py --scenario short_blocks --regime near_saturation --eval-seeds 2401
python examples/compare_layouts.py --scenario right_turns --regime near_saturation --eval-seeds 2401
python examples/compare_layouts.py --scenario arterial_lanes --regime arterial --eval-seeds 2401
```

In the JSON printed to standard output, inspect `fixed` and `actuated` inside the cell's `pairs` entry. Do not stop at `mean_queue_vehicles`. On `short_blocks`, check `uninserted` to see whether vehicles waited outside the road network because the 150 m entry link filled up. On `arterial_lanes`, open `by_axis` and compare north–south green seconds against the north–south queue. In Python, pass the same `scenario` key to `SingleCross`, `SingleCrossEnv` or `evaluate`.

## Matched experiment

The checked-in benchmark runs 1,200 simulated seconds per episode, covering five 240-second demand bins and more than 20 fixed cycles. The `arterial` profile loads north–south far more heavily than east–west (420 to 840 vehicles per hour against 120 to 210 vehicles per hour). The `near_saturation` profile schedules 720 to 780 vehicles per hour on every approach. Treat that name as a label for an input schedule. Because capacity depends on lane count and turning speed, the same hourly arrival rate saturates a one-lane road with shared right turns differently from a two-lane arterial.

Traffic seeds 2401, 2402 and 2403 were reserved for this comparison. Within each demand regime and seed, every layout and controller receives identical scheduled departure times and approaches. On `right_turns`, a separate random stream assigns turns from the same seed so the arrival sequence matches `single_cross`. Fixed timing alternates 25-second greens. The actuated rule yields when an opposing queue is present and the active queue has cleared, or after 15 seconds of green when the opposing queue is larger. It operates with a 6-second minimum green, 3-second extensions and a 45-second maximum green. Both controllers show 3 seconds of amber and 0 seconds of all-red during every changeover.

```powershell
$env:RL_TSC_BACKEND = "libsumo"
python examples/compare_layouts.py --output docs/results/layouts.json --chart docs/results/layouts.svg
```

The [raw measurements](results/layouts.json) preserve the paired values, hourly rates, timing parameters and package versions. The checked-in run executed on Windows with `libsumo` 1.29.0.

## Reading the results

![Actuated minus fixed mean queue by layout and demand. Dots mark the mean and horizontal lines show the range across the three seeds.](results/layouts.svg)

Every cell in the table reports actuated minus fixed within one layout and demand regime. Queue values give the mean paired difference followed by the smallest and largest differences observed across the three seeds. Negative queue and time-loss entries favour actuated control, while positive values favour fixed timing.

| Demand | Layout | Queue (vehicles) | Time loss (vehicle-s) | Completed trips | Uninserted trips |
| --- | --- | ---: | ---: | ---: | ---: |
| Arterial | Straight cross | −3.27 [−3.69, −2.93] | −4,552 | +7.0 | +0.3 |
| Arterial | Short blocks | −2.90 [−3.23, −2.29] | −2,599 | +2.3 | 0.0 |
| Arterial | Right turns | −6.09 [−6.97, −5.45] | −9,037 | +19.0 | −0.3 |
| Arterial | Two N/S lanes | −1.83 [−2.13, −1.64] | −2,798 | +5.3 | 0.0 |
| Near saturation | Straight cross | +4.51 [+2.66, +6.41] | +22,342 | −49.7 | 0.0 |
| Near saturation | Short blocks | +4.73 [+3.84, +5.21] | +15,861 | −65.7 | +49.0 |
| Near saturation | Right turns | +1.81 [+0.90, +2.34] | +27,932 | −54.0 | 0.0 |
| Near saturation | Two N/S lanes | −4.04 [−5.53, −1.17] | −2,770 | +9.3 | 0.0 |

Under `arterial` demand, actuation reduced mean queue and total time loss on every layout and every seed by shifting green time toward the busier north–south approaches. The largest improvement appeared on `right_turns`, where the fixed plan averaged 7.83 halted vehicles on north–south and actuation brought that count down to 1.80. Inside the packaged `right_turns` network, turning links carry a speed limit of 6.51 m/s against 13.89 m/s for straight movements. Slower turning vehicles hold back following traffic in the shared single lane, so giving the heavier axis timely green matters even more.

Under `near_saturation` demand, the sign reversed on all three single-lane layouts. Actuation spent 75 to 158 extra seconds in amber per episode on average across the four layouts, trading usable discharge time for frequent changeovers. Those shorter greens lengthened occupied red intervals and pushed mean queues and time loss upward in every seed. The two-lane layout behaved differently because parallel north–south lanes discharged traffic faster than a single lane, leaving room to reallocate green east–west. Compared with fixed timing on `arterial_lanes`, actuation gave north–south 193 fewer green seconds on average (raising its queue by 1.40 halted vehicles) while giving east–west 35 extra green seconds (cutting its queue by 5.44 halted vehicles). Total mean queue fell on all three seeds, although time loss increased on one seed (seed 2403 at +1,839.4 vehicle-s against −4,340.4 and −5,808.7 on seeds 2401 and 2402).

A sharp warning sits in the `short_blocks` row under `near_saturation` demand. Actuation left 55 to 67 vehicles still waiting outside the network to enter, compared with 9 to 13 under fixed timing, producing paired increases of 46 to 55 uninserted vehicles across the three seeds. When a queue fills a 150 m inbound road, SUMO holds new arrivals at the entry boundary. Judging that run solely on internal queues misses the backlog accumulating upstream of the simulated road.

## Metric boundaries

Mean queue averages halted vehicles across all inbound lanes once per simulated second, including during amber and all-red intervals. The bracketed ranges describe only the three matched seeds. Total vehicle time loss covers every inserted vehicle, including vehicles still inside the network when the episode stops. An occupied red interval tracks consecutive seconds during which an axis has a halted vehicle and lacks green, including changeover seconds, even if different vehicles join and leave during that span.

Every episode respects the accounting identity `scheduled = uninserted + unfinished_in_network + arrived`. Vehicles held in `uninserted` at the cutoff contribute nothing to either internal queue or time-loss totals, so reading `mean_queue_vehicles` in isolation risks rewarding a controller that blocks traffic from entering. The experiment starts empty, disables teleporting (`--time-to-teleport -1`) and terminates sharply at 1,200 seconds with no drain period. Because vehicles reach the stop line and exit sooner on 150 m arms than on 1,000 m arms, avoid comparing raw arrival counts across different layouts. Compare paired differences within the same geometry. These synthetic, isolated crossroads omit downstream spillback, left turns, pedestrians and field calibration. To explore protected left turns and larger stage catalogues, move on to [SUMO junctions](junctions.md), or add mixed traffic and crossings in [pedestrians in SUMO](pedestrians.md).
