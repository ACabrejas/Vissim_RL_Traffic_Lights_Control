# Coordinate two signals in UXsim

Picture two junctions separated by 180 m on a one-way eastbound road. If both arterial greens start together, vehicles released from the west signal travel down the block and reach a red light at the east signal. Delaying the east signal by the free-flow travel time between the two stop lines gives that platoon a chance to arrive on green. In this chapter you will inspect that offset in UXsim and read the trade-off it creates for cross-street drivers.

The script at `examples/corridor.py` is a standalone teaching example in the source checkout. It imports `TwoStageTiming` from `junctionrl.control` and drives `uxsim==1.16.0` directly, staying outside `junctionrl.simulators.uxsim`, Gymnasium and the `junctionrl-corridor` SUMO command. You can run it with the lightweight UXsim extra alone, and you should move to the SUMO corridor modules when you want bidirectional flow, stochastic arrivals or learned controllers.

## Install and run the comparison

Install the UXsim extra from the repository root and run the script with its default 600-second horizon.

```sh
python -m pip install -e ".[uxsim]"
python examples/corridor.py --seconds 600
```

The command accepts `--seconds`, which defaults to `600` and must be a positive integer. Supplying zero or a negative value fails argument parsing before UXsim starts, and calling `compare` directly with a non-integer or non-positive duration raises `ValueError`. The output is a JSON object containing the shared corridor parameters alongside `simultaneous` and `coordinated` result blocks.

## Inspect the network and deterministic demand

The corridor contains two signalised nodes named `west` at `x = 0` m and `east` at `x = 180` m. Every link has one lane and a free-flow speed of `12` m/s. The arterial entry link (`west_arterial`), the arterial exit link (`east_exit`), both incoming cross-street links (`west_cross`, `east_cross`) and both outgoing cross-street links (`west_cross_exit`, `east_cross_exit`) are each `120` m long. Only the inter-signal link (`east_arterial`, running from `west` to `east`) is `180` m long. Each vehicle receives a fixed route via `vehicle.enforce_route(route, set_avoid=True)` so drivers remain on their prescribed path regardless of queuing.

| Stream | Prescribed link sequence | First departure (s) | Headway (s) | Scheduled in 600 s |
| --- | --- | ---: | ---: | ---: |
| `through` | `west_arterial`, `east_arterial`, `east_exit` | 0 | 5 | 120 |
| `west_cross` | `west_cross`, `west_cross_exit` | 2 | 9 | 67 |
| `east_cross` | `east_cross`, `east_cross_exit` | 6 | 9 | 66 |

Both runs load the identical list of 253 departures returned by `departure_schedule(600)`. Deterministic headways remove random arrival bursts so the signal offset itself accounts for the visible change in queues and completed trips.

## Work through the cycle and the fifteen-second offset

Both junctions share `TwoStageTiming(all_red_s=2)`, which keeps `fixed_green_s=25` and `amber_s=3` while adding two seconds of all-red. `cycle_plan()` expands that plan into a 60-entry tuple with one `(stage, indication)` pair per simulated second.

| Cycle second index | Stage | Indication | UXsim `signal_phase` |
| --- | ---: | --- | ---: |
| 0 to 24 | 0 (arterial) | `green` | 0 |
| 25 to 27 | 0 (arterial) | `amber` | 2 (closed) |
| 28 to 29 | 0 (arterial) | `all_red` | 2 (closed) |
| 30 to 54 | 1 (cross street) | `green` | 1 |
| 55 to 57 | 1 (cross street) | `amber` | 2 (closed) |
| 58 to 59 | 1 (cross street) | `all_red` | 2 (closed) |

Both clearance intervals close every approach to junction transfers by assigning `CLOSED_PHASE = 2`, while vehicles already on a link keep moving toward the stop line. As in the single-cross adapter, `signal=[duration + 1] * 3` and resetting `node.signal_t = 0` every second stop UXsim from advancing phases independently.

At each simulated second, the script indexes the cycle with `plan[(second - delay) % len(plan)]`. The west signal uses `delay = 0` in both runs. The simultaneous run sets `delay = 0` on the east signal too, so both arterial greens begin at second 0. The coordinated run sets `delay = round(180 / 12) = 15` on the east signal, equal to the free-flow travel time across the `180` m link at `12` m/s. At second `0`, `(0 - 15) % 60` evaluates to `45`. That index sits inside stage 1 cross-street green, leaving 10 seconds of green (`45` to `54`) and 5 seconds of clearance (`55` to `59`). The east signal therefore starts its first arterial green at second `15`, right when an unimpeded vehicle leaving `west` at second `0` reaches the east stop line.

## Interpret the 600-second benchmark

With UXsim 1.16.0 and the default 600-second horizon, both runs scheduled 253 trips.

| Metric | Simultaneous (`offset_s = 0`) | Coordinated (`offset_s = 15`) |
| --- | ---: | ---: |
| Mean halted vehicles across all four signal approaches | 7.09 | 5.18 |
| East arterial queue, vehicle-seconds | 1,201 | 9 |
| East cross-street queue, vehicle-seconds | 689 | 734 |
| Completed through trips | 107 | 111 |
| Completed trips across all streams | 236 | 240 |

The coordinated offset cuts waiting on `east_arterial` from 1,201 to 9 vehicle-seconds because eastbound platoons usually reach the east stop line while stage 0 is green. That gain lowers the mean halted queue across all four incoming links from 7.09 to 5.18 vehicles and lifts completed trips from 236 to 240. At the same time, east cross-street waiting rises from 689 to 734 vehicle-seconds because shifting the east cycle changes which 9-second cross-street arrivals meet red.

Read the travel-time and completion fields together. At each second end, queues count vehicles travelling below `0.1` m/s on `west_arterial`, `west_cross`, `east_arterial` and `east_cross`. The JSON also prints `awaiting_insertion`, counting vehicles whose UXsim `state` remains `"home"` or `"wait"`, alongside `mean_arrived_travel_s`, which averages `vehicle.travel_time` strictly over trips with `state == "end"` (returning `None` if zero trips finished). Comparing `mean_arrived_travel_s` in isolation omits unfinished trips and can disguise vehicles delayed inside the network or held back at an origin.

Two modelling risks deserve attention before you generalise this number. First, the 15-second offset is a geometric estimate based on free-flow speed. Once queues form ahead of the east stop line or turning vehicles slow discharge, actual travel time departs from `180 / 12` and discrete one-second steps shift arrival boundaries. Second, this example models one deterministic, one-way corridor with single-lane links and zero turns. Bidirectional progression, turning queues and calibrated road geometry require dedicated models and evaluation.

## Inspect the signal log in Python

When you want to check phase alignment second by second before comparing longer runs, import `departure_schedule` and `run` from `examples.corridor` and attach an `on_sample` callback.

```python
from examples.corridor import departure_schedule, run

departures = departure_schedule(600)
trace = []
def record(second, phases, queues):
    trace.append((second, phases, queues))

result = run(duration=600, offset_s=15, departures=departures, on_sample=record)
print("Arrived:", result["arrived"], "Mean queue:", round(result["mean_queue_vehicles"], 2))
for second, phases, queues in trace[12:18]:
    print(f"t={second:2d} s  phases={phases}  queues={queues}")
```

Each callback receives the elapsed second (`second + 1`), the latest `(west, east)` entry from `node.signal_log`, and the four halted queue counts in `APPROACHES` order (`west_arterial`, `west_cross`, `east_arterial`, `east_cross`). Look for `(0, 2)` at `t=15` and `(0, 0)` at `t=16`. The row labelled 15 describes the last second of clearance. Green begins at the 15-second boundary, so the first completed second of green appears in row 16.

## Next task

Return to [UXsim single-cross replay](uxsim.md) if you need the shared `DemandProfile` contract with SUMO. When you are ready for bidirectional two- or three-signal corridors, downstream spillback checks, seeded side-street demand and plotting helpers, continue to [the SUMO corridor exercise](sumo-corridor.md), [corridor network measurements](corridor-network.md), [coordinated signal plans](signal-plans.md) and [centralised corridor training](corridor-training.md).
