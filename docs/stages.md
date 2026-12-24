# Stage requests and clearance

A stage identifies a set of compatible movements that may display green together. Switching from one stage to another takes time because outgoing vehicles must slow down and clear the intersection box before conflicting traffic receives green. In JunctionRL, the policy chooses a requested stage and a separate clock turns that request into the signal indication displayed during each simulated second.

## Inspect a transition without a simulator

You can test signal timing rules directly in Python before launching SUMO. Create a `StageTiming` object describing the durations in simulated seconds, pass it to `StageClock` and step the clock one second at a time.

```python
from junctionrl.stages import StageClock, StageTiming

timing = StageTiming(minimum_green_s=6, amber_s=3, all_red_s=3, maximum_green_s=45)
clock = StageClock(8, timing, initial_stage=2)
for second in range(1, 14):
    signal = clock.step(5)
    print(second, signal.stage, signal.indication, clock.target_stage)
```

| Seconds | Display | Reason |
| --- | --- | --- |
| 1–6 | Stage 2 green | The initial stage must reach its minimum green. |
| 7–9 | Stage 2 amber | The clock accepts stage 5 and commits to it. |
| 10–12 | All red | No movement receives green. |
| 13 | Stage 5 green | The new minimum green begins. |

Each call to `clock.step` supplies an absolute stage request for the coming second. Requests made during minimum green or during clearance are ignored and never placed into a waiting queue, so a controller that wants a change must keep repeating its request until the clock can accept it. Once amber begins, the clock commits to `target_stage` until clearance finishes. When `green_age_s` reaches `maximum_green_s`, a request to keep holding the active stage advances cyclically to the next stage index, while an explicit request for a different stage takes precedence. Passing `maximum_green_s=None` disables that automatic cap.

Notice that `StageClock` clears every movement on every change, even when a movement happens to belong to both the outgoing and incoming stages. It carries zero knowledge of lane geometry, interlocks or pedestrian crossings. The surrounding network definition must supply compatible stage sets and safe durations, and these default timings serve simulation experiments only.

## Check a changed timing plan in SUMO

Suppose northbound and southbound demand exchange places halfway through a short test. You want at least eight seconds of green and five seconds of clearance. Check the plan before asking a controller to learn it. With decisions one second apart you can see every indication. A nine-second decision could span the entire clearance.

This exercise uses the in-process libsumo connection supplied by the Windows SUMO extra. Run it in a fresh Python process with the Gymnasium extra installed and no GUI. The direct signal readback is for checking the plan. A controller normally receives only its observation. For a TraCI installation use the clock exercise above to verify the timing independently.

```python
import libsumo
from junctionrl.demand import DemandProfile, iter_departures
from junctionrl.junction_env import JunctionEnv
from junctionrl.stages import StageTiming

demand = DemandProfile(((600, 300), (150, 150), (300, 600), (150, 150)))
timing = StageTiming(minimum_green_s=8, amber_s=3, all_red_s=2, maximum_green_s=45)
planned = sum(1 for _ in iter_departures(demand, 40, 72))
with JunctionEnv("protected_cross", duration=72, decision_s=1,
                 demand=demand, timing=timing) as env:
    obs, info = env.reset(options={"sumo_seed": 40})
    print("Starting stage", int(obs[-5]))
    signal = libsumo.trafficlight.getIDList()[0]
    for second in range(72):
        obs, reward, ended, cut, info = env.step((second // 16 + 1) % 8)
        if second < 15:
            print(second, libsumo.trafficlight.getRedYellowGreenState(signal))
        if ended or cut:
            break
    metrics = info["traffic_metrics"]
    assert metrics["scheduled"] == planned
    print(planned, metrics["inserted"], metrics["arrived"])
```

The four pairs give hourly rates on the north, east, south and west approaches. Each value applies for 36 seconds. For seed 40 the final counts should be 31 scheduled, 31 admitted and three finished. The short window explains why so many journeys are still in progress.

The default cycle for this junction starts at stage 2. Although you request stage 1 immediately, the eight rows numbered 0 through 7 still show green for the starting movements. In the next three rows look for `y` on the movements losing green. Rows 11 and 12 show red everywhere. The first new green appears in row 13. The observation combines amber and all-red into one remaining clearance time, so its countdown alone cannot confirm that the two intervals were divided correctly.

## Decision length and partial holds

Controllers inside `JunctionEnv` typically act less frequently than once per second. By default `decision_s=3`, which holds the requested stage across three consecutive one-second calls to `clock.step`. Changing `decision_s` alters how tightly a policy tracks the timing rules. Suppose a stage has just started green with the timing above (6 seconds minimum green, 3 seconds amber, 3 seconds all-red) and the controller requests stage 5 every time it runs. Under a 3-second decision interval, decisions at seconds 0 and 3 run through the minimum green, amber begins at second 6, all-red spans seconds 9 to 12 and the first green second of stage 5 occurs during the decision starting at second 12. Under the 9-second decision interval used in the [first practical exercise](first-run.md), the first request already carries through seconds 0 to 9, so amber finishes before the controller wakes up at second 9, and the second request receives three seconds of all-red plus six seconds of green on stage 5. Comparing two policies trained with different `decision_s` values therefore compares different response latencies and different reward sums per step.

At the end of an episode, the remaining simulation time can be shorter than `decision_s`. For instance, a 10-second episode with `decision_s=3` runs three full 3-second steps followed by a **partial hold** of 1 second. `JunctionEnv.step` computes `seconds = min(self.decision_s, self.duration - self.time)` and reports the exact length executed inside `info["step_duration_s"]`. That final shortened step yields a smaller absolute reward sum even if traffic queues stay unchanged, so avoid comparing raw per-step rewards across full holds and partial holds.

During minimum green or clearance, several different stage requests produce identical signal indications over the next hold. Call `env.request_mask()` to inspect which requests yield distinct clock trajectories over the upcoming `min(self.decision_s, self.duration - self.time)` seconds. Internally, `stage_mask` simulates each candidate request on a copy of the clock and retains one representative per distinct outcome, preferring an explicit changeover at a hard maximum. A common trap is calling `env.request_mask()` after enabling pedestrian service. That raises a `ValueError` because the helper models vehicle-only timing.

## What the agent sees

The observation vector from `JunctionEnv` starts with one halting count per incoming lane. Five clock features complete the vector in fixed order, namely the active or outgoing `stage`, `green_age_s`, `clearance_left_s`, the committed `target_stage` and the fraction of the episode remaining. Through the final all-red second, `stage` remains equal to the outgoing index while `target_stage` already points to the green stage about to start. Reading only `stage` during clearance hides where the signal is heading.

The default `queue_sum` reward adds the negative halting count after each simulated second inside the hold. Two vehicles stopped throughout a 3-second decision produce a reward of −6 vehicle-seconds. The original two-stage [environment](agents.md) samples its queue reward once at the decision boundary. Check which environment you selected before interpreting reward magnitudes or training curves across experiments.

## Choose the legal actions

The eight-stage [protected cross](junctions.md) also operates as a four-stage junction when you pass its default cycle as `stage_indices`.

```python
from junctionrl.junction_env import JunctionEnv

with JunctionEnv("protected_cross", stage_indices=(2, 0, 3, 1)) as env:
    print(env.stage_names)
```

Actions are reindexed in the exact order provided, so action 0 selects catalogue stage 2 (`N–S protected left`). The constructor guards against misconfigured action spaces by raising a `ValueError` if you supply fewer than two indices, duplicate an index, pass an index outside the catalogue or pick a subset that leaves any controlled vehicle movement permanently red. `env.baseline("fixed")` cycles through the supplied order. When you omit `stage_indices`, it follows the junction's default fixed cycle. On shared lanes, `env.baseline("queue")` awards credit to a stage only when every legal movement from that lane turns green, because a lane-level halting count hides which turn the leading vehicle wants.

The same `StageClock` and five-element observation tail drive the [Vissim adapter](vissim.md) using lane counts and timing from the Vissim model. In multi-signal [corridor plans](signal-plans.md), each junction maintains its own independent clock for adaptive control. To add pedestrian crossings that pause these vehicle clocks cleanly, continue to [pedestrians in SUMO](pedestrians.md).
