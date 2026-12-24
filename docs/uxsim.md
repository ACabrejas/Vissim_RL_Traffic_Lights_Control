# Replay a fixed signal plan in UXsim

If you already model road networks in UXsim, you may want to confirm how JunctionRL shares arrival schedules and signal timing outside SUMO before writing any new code. Support for UXsim in this repository is partial. The capability map in `junctionrl.simulators.CAPABILITIES` lists only `fixed_plan_replay` for `uxsim`, so the adapter runs a fixed-time four-arm crossing and stays outside Gymnasium, the `junctionrl train`, `evaluate` and `collect` commands, adaptive controllers, pedestrians, mixed vehicle classes and turning movements.

That boundary is deliberate. UXsim advances vehicles with macroscopic platoon and link-transfer rules. SUMO simulates individual car-following dynamics inside explicit junction boxes. Sharing the departure generator and timing plan lets you inspect how the same schedule behaves under a different traffic model while keeping online learning benchmarks tied to one qualified simulator.

## Install the simulator and run the example

Install the optional UXsim extra from the repository root. `pyproject.toml` pins `uxsim==1.16.0` for reproducible behaviour, and the example script lives at `examples/uxsim_cross.py` in the source checkout. A wheel-only installation provides `junctionrl.simulators.uxsim.run`, though it omits the `examples` folder.

```sh
python -m pip install -e ".[uxsim]"
python examples/uxsim_cross.py --profile arterial --seed 1001 --seconds 600
```

The script accepts three flags. `--profile` chooses one of the named demand profiles in `junctionrl.demand.PROFILES` (`balanced`, `arterial`, `tidal`, `near_saturation` or `overnight`) and defaults to `balanced`. `--seed` selects the random stream passed to both `iter_departures` and UXsim's `World`, defaulting to `1001`. `--seconds` sets the simulated horizon and defaults to `600`. Passing zero or a negative number triggers an argument parser error before the simulator starts, and passing a non-integer or non-positive `duration` directly to `run` raises `ValueError`. If `uxsim` is missing from the active Python environment, `run` raises `ModuleNotFoundError` when it imports `uxsim.World`.

## Understand the model and fixed timing

Inside `src/junctionrl/simulators/uxsim.py`, `run` creates a UXsim `World` with `deltan=1` (one vehicle per platoon), `reaction_time=1`, `tmax=duration`, `random_seed=seed` and quiet console flags (`print_mode=0`, `save_mode=0`, `show_mode=0`). It places one signalised node named `cross` at `(0, 0)` with four straight-through approaches ordered north, east, south and west (`N`, `E`, `S`, `W`). Each incoming link (`in_N`, `in_E`, `in_S`, `in_W`) and outgoing link (`out_N`, `out_E`, `out_S`, `out_W`) is `992.8` m long with a free-flow speed of `13.89` m/s. Those dimensions match the edge lengths in `src/junctionrl/data/single_cross.net.xml`, where SUMO models straight movements through four internal junction links of `14.40` m each.

Signal group `0` serves the north–south approaches (`in_N` and `in_S`) and signal group `1` serves the east–west approaches (`in_E` and `in_W`). Setting `signal=[duration + 1] * 3` stops UXsim from advancing phases on its own timer, leaving `TwoStageTiming` in full command of every change. On each second, the adapter assigns `cross.signal_phase` to `interval.stage` when the indication is `green`, and to phase `2` (`closed`) during either `amber` or `all_red`. It resets `cross.signal_t = 0` before calling `world.exec_simulation(duration_t2=1)`.

Because UXsim gates link transfers without a separate amber indication, both clearance indications halt transfers across every approach in this adapter. SUMO models amber separately from all-red and carries vehicles across internal links inside the junction box. Insertion logic, vehicle dynamics and transfer timing therefore produce different halted counts and arrival totals between the two simulators even when both receive identical scheduled departure times.

When you omit the `timing` argument, `run` applies the default `TwoStageTiming()` values defined in `src/junctionrl/control.py`.

| Setting | Default (s) | Role in the fixed plan |
| --- | ---: | --- |
| `fixed_green_s` | 25 | Green duration served to each stage before clearance |
| `amber_s` | 3 | First clearance interval, mapped to closed phase `2` in UXsim |
| `all_red_s` | 0 | Optional second clearance interval, also mapped to phase `2` |
| `minimum_green_s` | 6 | Used by adaptive timing, inactive in fixed replay |
| `extension_s` | 3 | Used by adaptive timing, inactive in fixed replay |
| `maximum_green_s` | `None` | Optional adaptive green cap, inactive in fixed replay |

With the defaults, each stage occupies 28 seconds (`25` s green plus `3` s amber), giving a complete cycle of 56 seconds.

## Trace one transition and read the measurements

The Python script below mirrors the fixture in `tests/test_uxsim.py`. It overrides the default timing with a shorter fixed green and an explicit all-red interval, uses the `tidal` profile for 89 seconds, and records every second through the `on_sample` callback. Each callback receives a `Sample(time, stage, indication, queues)` instance from `junctionrl.observations`.

```python
from junctionrl.control import TwoStageTiming
from junctionrl.demand import PROFILES
from junctionrl.rewards import queue_sum
from junctionrl.simulators.uxsim import run

samples = []
result = run(
    seed=1001,
    duration=89,
    demand=PROFILES["tidal"],
    timing=TwoStageTiming(fixed_green_s=14, amber_s=3, all_red_s=2),
    on_sample=samples.append,
)
assert [sample.time for sample in samples] == list(range(1, 90))
assert result["queue_reward_vehicle_seconds"] == sum(queue_sum(s.queues) for s in samples)
print(result)
print("First clearance:", [(s.time, s.stage, s.indication) for s in samples[13:19]])
```

Running this code prints the summary JSON followed by six entries spanning seconds 14 to 19. Second 14 finishes stage `0` green, seconds 15 to 17 carry stage `0` amber, and seconds 18 and 19 carry stage `0` all-red before stage `1` receives green at second 20. Inside UXsim, all five seconds from 15 to 19 run under closed phase `2`, while the `Sample` record preserves the logical `amber` and `all_red` labels from `TwoStageTiming`.

At the end of every simulated second, `run` counts vehicles travelling below `0.1` m/s on each incoming link (`in_N`, `in_E`, `in_S`, `in_W`). It passes that four-tuple to `junctionrl.rewards.queue_sum`, which negates the total and adds it to `queue_reward_vehicle_seconds`. The returned dictionary reports four values.

| Output key | Unit | What it measures |
| --- | --- | --- |
| `scheduled` | vehicles | Departures generated by `iter_departures(demand, seed, duration)` |
| `arrived` | vehicles | Vehicles whose UXsim `state` equals `"end"` when the run finishes |
| `mean_queue_vehicles` | vehicles | `-queue_reward_vehicle_seconds / duration`, or `0.0` when reward is zero |
| `queue_reward_vehicle_seconds` | vehicle-seconds | Cumulative negative halted count summed across every second end |

Vehicles still waiting upstream to enter an incoming link stay outside `link.vehicles` and therefore contribute zero to the halted queue count. Always inspect `arrived` beside `scheduled` and `mean_queue_vehicles` so incomplete trips and entry blocking remain visible during interpretation.

## Evidence and next task

The test file `tests/test_uxsim.py` holds two automated checks. The first confirms that `run` produces real halted queues, schedules the exact count emitted by `iter_departures`, returns one sample per second and matches the sum of `queue_sum` rewards. The second runs both UXsim and SUMO's `SingleCross` over 89 seconds with `demand=PROFILES["tidal"]` and `TwoStageTiming(fixed_green_s=14, amber_s=3, all_red_s=2)`, asserting identical `scheduled` totals and identical `(time, stage, indication)` traces. Run `python -m pytest tests/test_uxsim.py` in an environment with `uxsim` (and `traci` for the cross-simulator test) to verify locally. Those checks establish schedule and timing parity only. Exact queue magnitudes and travel times still differ between macroscopic link transfers and microscopic car-following.

To watch how signal offsets coordinate two linked junctions in UXsim, continue to [the UXsim corridor exercise](corridor.md). When you need adaptive rules, Gymnasium environments, recorded datasets or trained policies, move to [the first SUMO exercise](first-run.md) and review [the component guide](project-guide.md) to pick the matching extra.
