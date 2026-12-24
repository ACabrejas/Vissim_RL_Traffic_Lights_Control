# Choose and test corridor signal plans

In the [network guide](corridor-network.md), you saw that a corridor expects one signal indication per junction for each simulated second. The module `junctionrl.plans` supplies five rule-based plans covering one to three junctions in north-to-south order, letting you run repeatable comparisons across `tee`, `pair`, `arterial3` and `short_pair` before training any learning controller.

Every call to a plan emits the indication for the simulated second about to begin, so the first call governs the interval from time 0 to just before time 1. Stage 0 serves north–south traffic and stage 1 serves east–west traffic. The indications `G0` and `G1` give green to the named stage, `Y0` and `Y1` give it amber, and `R` sets all approaches red. Whenever a plan switches from one stage to the other, it inserts exactly 3 seconds of amber followed by 2 seconds of all-red.

Each call `Plan.step(queues, downstream)` accepts two sequences containing one four-value row per junction in north, east, south, west order. Incoming counts measure halted vehicles on each approach. Downstream counts pair each approach with the receiving lane of its modelled movement. Four-leg junctions use straight-through movements, and `tee` routes the south approach to the east leg. The missing north arm of `tee` contributes zero to both inputs.

## Fixed-time and coordinated plans

Three plans follow repeating timetables that stay constant throughout an episode. They ignore live queue observations, making them useful references when you want to isolate the effect of green splits or offsets.

| Policy | Green lengths | Cycle | Offsets |
| --- | --- | --- | --- |
| `fixed` | 25 seconds per stage | 60 seconds | All zero |
| `coordinated` | 25 seconds per stage | 60 seconds | Travel-time offsets or explicit whole seconds |
| `webster` | From rates, bounded to 6–45 seconds per stage | 22–100 seconds per junction | All zero |

Every fixed cycle starts with stage 0 green. For indices 0 through 24 a 60-second symmetric cycle displays `G0`, indices 25 through 27 display `Y0`, indices 28 and 29 display `R`, indices 30 through 54 display `G1`, indices 55 through 57 display `Y1`, and indices 58 and 59 display `R`. Under `coordinated`, a junction with integer offset `d` displays the entry at `(t - d) % 60` at time `t`. By default, `d` equals `round(j * spacing / 12)`, where `j` is the zero-based junction index counted from the north and `spacing` is in metres.

Work through two examples to see how the formula shapes the green wave. On `arterial3` at 180 m spacing, the default offsets are `(0, 15, 30)`. At `t = 0`, the cycle indices evaluate to `0`, `45` and `30`, so the plan returns `("G0", "G1", "G1")`. Junction 2 begins stage 0 green at second 15 and junction 3 begins at second 30, matching a southbound vehicle travelling at 12 m/s. On `short_pair` at 45 m spacing, `round(45 / 12)` equals `4`, giving offsets `(0, 4)`. Positive offsets delay stage 0 green while negative offsets advance it. Keep the physical limitation in mind. Nominal travel-time offsets match an unimpeded southbound platoon moving at 12 m/s. Startup lost time, waiting vehicles already ahead of the platoon, northbound traffic and side-street arrivals all shift actual arrival times away from the ideal line.

The `webster` plan derives constant splits for each junction from one row of hourly approach rates ordered north, east, south and west, defaulting to zero if omitted. Using a nominal saturation rate of 1800 vehicles per hour, it computes critical flow ratios `y0 = max(qN, qS) / 1800` for stage 0 and `y1 = max(qE, qW) / 1800` for stage 1. Taking the maximum picks the busier approach within each paired stage. For this demonstration the plan assigns the whole of both five-second clearances to lost time, giving `L = 10` seconds. On a real approach some vehicles may discharge during amber. The first vehicles setting off at green also take time to accelerate. Measure effective lost time at the junction if you need calibrated splits.

Let `Y = y0 + y1`. When `Y` lies below 1, the nominal cycle equals `round((1.5 * L + 5) / (1 - Y))` seconds, clamped between 22 and 100 seconds. When `Y` reaches or exceeds 1, the cycle locks at 100 seconds. Available green equals `cycle - L` and is divided proportionally to `y0` and `y1`, falling back to equal halves when both ratios are zero. Stage 0 green is rounded and clamped so both greens remain between 6 and 45 seconds and sum to the available green.

Two worked calculations show how the bounds act. First, rates `(0, 180, 900, 180)` give `y0 = 0.5`, `y1 = 0.1` and `Y = 0.6`. The formula yields `(1.5 * 10 + 5) / 0.4 = 50` seconds, leaving 40 seconds of green. Stage 0 receives `round(40 * 0.5 / 0.6) = 33` seconds and stage 1 receives `7` seconds. Second, running `junctionrl-corridor` with `--scenario pair --demand arterial` passes the mean hourly rates `(624.0, 156.0, 624.0, 156.0)` to both junctions. That gives `Y = 780 / 1800`, a rounded cycle of `35` seconds and `25` seconds of available green. The raw proportional split gives `20` seconds to stage 0 and `5` seconds to stage 1, so the 6-second minimum green clamps the splits to `19` and `6` seconds.

Those splits remain fixed for the entire run and treat the arterial boundary rates as identical at every signal. In physical traffic, upstream queues and signals reshape the arrival pattern before cars reach downstream junctions. The 1800 vehicles per hour saturation rate and 10-second lost time also serve as uncalibrated modelling assumptions covering lane use, turning delays and discharge headways. On `tee`, the absent north approach receives zero demand.

## Queue-responsive plans

The two adaptive plans start in stage 0 green and enforce a 6-second minimum green and a 45-second maximum green at every junction independently. Even if the opposing approaches stand completely empty, reaching 45 seconds forces a changeover. Once amber starts, the transition always completes before another request takes effect.

| Policy | Rule once the minimum green has elapsed |
| --- | --- |
| `actuated` | Switch when the served approaches have zero halted vehicles and the opposing approaches have at least one. |
| `pressure` | For each stage, sum incoming halted counts minus their paired downstream halted counts. Switch when the opposing stage has strictly higher pressure. On ties, hold the current green until another rule applies. |

Notice what each rule can and cannot observe. The `actuated` rule reads instantaneous halted counts once per second, so a moving platoon approaching a green stop line stays invisible until a vehicle slows below 0.1 m/s. It can therefore terminate green just before a fast platoon arrives. The `pressure` rule brings downstream congestion into the decision, which becomes relevant in the `short_pair` exercise when queues threaten to fill the 45 m link. Because it subtracts only one paired downstream count per approach, it omits turning proportions, remaining downstream link capacity and differences in service rate between movements.

## Run a plan and inspect the signal clock in Python

You can test a plan directly in Python without launching SUMO. Always create a fresh `Plan` instance for each episode so its internal clock and signal state reset cleanly. For adaptive policies, `green_lengths` and `cycle_lengths` both equal `None`. Passing offsets to any policy besides `coordinated` raises a `ValueError`.

```python
from junctionrl.plans import Plan

plan = Plan("coordinated", count=3, spacing=180)
empty = ((0, 0, 0, 0),) * 3

assert plan.offsets == (0, 15, 30)
assert plan.green_lengths == ((25, 25),) * 3
assert plan.cycle_lengths == (60, 60, 60)
assert plan.step(empty, empty) == ("G0", "G1", "G1")
```

To prototype your own rule-based or learning controller at one-second resolution, instantiate `SignalBank(count)` and pass one integer stage request (`0` or `1`) per junction to `bank.step(actions)` each second. Each junction tracks its own independent clock. After a changeover begins, subsequent requests leave the clearance and the initial 6 seconds of the new green untouched.

The table below traces a two-junction `SignalBank(2)` that has just finished 6 seconds of `G0` at both signals. From second 6 onwards, junction 0 requests stage 1 while junction 1 continues requesting stage 0. Notice that `stages` keeps the outgoing stage `0` throughout clearance, `green_seconds` counts completed green seconds including the emitted second and drops to zero during clearance, and `amber_left` and `all_red_left` count down including the emitted second.

| Elapsed second | Emitted | `stages` | `green_seconds` | `amber_left` | `all_red_left` |
| --- | --- | --- | --- | --- | --- |
| 6 to 7 | `('Y0', 'G0')` | `(0, 0)` | `(0, 7)` | `(3, 0)` | `(0, 0)` |
| 7 to 8 | `('Y0', 'G0')` | `(0, 0)` | `(0, 8)` | `(2, 0)` | `(0, 0)` |
| 8 to 9 | `('Y0', 'G0')` | `(0, 0)` | `(0, 9)` | `(1, 0)` | `(0, 0)` |
| 9 to 10 | `('R', 'G0')` | `(0, 0)` | `(0, 10)` | `(0, 0)` | `(2, 0)` |
| 10 to 11 | `('R', 'G0')` | `(0, 0)` | `(0, 11)` | `(0, 0)` | `(1, 0)` |
| 11 to 12 | `('G1', 'G0')` | `(1, 0)` | `(1, 12)` | `(0, 0)` | `(0, 0)` |

Initially every stage is 0 and all three counters are zero. Once you are comfortable testing fixed offsets and queue-responsive rules across the four layouts, continue to the [corridor training guide](corridor-training.md) to replace the hand-written plan with a centralised PPO policy.
