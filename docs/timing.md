# Signal timing and discounting in seconds

When you read a comparison between two traffic signal controllers, you need to know how long each decision keeps the road committed before the next choice takes effect. In the [first practical exercise](first-run.md), `JunctionEnv` asked the controller for a stage every nine simulated seconds on a fixed clock. `SingleCross` works differently because the decision duration depends on what the controller requests. Extending the current green spends three seconds on the road, while switching to the opposing stage spends clearance time plus a full minimum green on the new axis. If you compare raw rewards per step or apply a fixed discount factor per decision, a three-second hold and a nine-second switch receive the same weight even though three times as much simulated time elapsed during the switch.

The timing utilities in `junctionrl.control` live in the Python standard library, so you can test and inspect signal schedules before launching SUMO. Stage 0 serves north–south traffic and stage 1 serves east–west traffic. Each episode starts in stage 0, and every interval returned by `TwoStageTiming` holds the opposing stage red throughout. The default plan omits all-red and red-amber intervals.

| Decision | Default signal sequence | Elapsed time |
| --- | --- | ---: |
| Start with the initial stage | Green for 6 s | 6 s |
| Hold the current stage | Extend green by 3 s | 3 s |
| Switch to the opposing stage | Amber on the outgoing stage for 3 s, then green on the new stage for 6 s | 9 s |
| Fixed-time baseline | Green for 25 s, then amber for 3 s, then hand over | 28 s per stage |

If you request a switch on the very first decision, the signal skips the starting green and goes straight into three seconds of amber for stage 0 followed by six seconds of green for stage 1. That detail matters when reproducing a trace because a controller choosing action 1 at time zero spends its first nine seconds clearing an approach that had just turned green.

## Build and inspect a schedule

Suppose you want to see how changing the minimum green and extension length reshapes the decision clock. Run the following snippet with `junctionrl` installed to inspect three calls to `TwoStageTiming`. All durations must be whole seconds.

```python
from junctionrl.control import TwoStageTiming

timing = TwoStageTiming(minimum_green_s=8, extension_s=2, amber_s=3)
for interval in timing.adaptive(stage=0, action=1):
    print(interval.stage, interval.indication, interval.seconds)
# 0 amber 3
# 1 green 8

print(timing.adaptive(stage=0, action=0, first=True))
print(timing.fixed(stage=0))
```

The first call returns two `SignalInterval` objects totalling eleven seconds because stage 0 must show amber for three seconds before stage 1 serves its eight-second minimum green. Passing `first=True` to `adaptive` produces the eight-second opening green for stage 0, while subsequent holds return two-second extensions. Calling `timing.fixed(stage=0)` returns one half cycle of the fixed baseline, which stays at 25 seconds of green and three seconds of amber unless you change `fixed_green_s` or `amber_s`.

Adding a safety clearance interval works the same way. Setting `all_red_s=2` keeps all approaches red for two seconds after amber, leaving the other defaults unchanged. A switch grows from nine seconds to eleven seconds, and a fixed half cycle grows from 28 seconds to 30 seconds. Extensions stay at three seconds because the signal keeps serving the same stage. Zero disables all-red clearance. Pass the same `TwoStageTiming` object to `SingleCross(seed=7, timing=timing)` so that SUMO executes the exact intervals you inspected.

An optional `maximum_green_s` caps how long an adaptive green can run without yielding. With the default six-second minimum green and three-second extension, setting `maximum_green_s=10` means a hold requested at `green_age_s=8` ends early with only two seconds of green. On the following decision, `green_age_s` has reached 10, so `adaptive` overrides even another hold request and triggers amber plus the opposing minimum green. Pass `green_age_s` explicitly when planning manually, because `SingleCross` tracks it internally. That override is easy to miss when training a standard learner through `SingleCrossEnv`, whose six-number observation omits green age. The controller can appear to switch voluntarily when the timing cap forced the change.

## Follow a decision to the episode boundary

At the episode horizon, `SingleCross` stops on the exact configured second even if an interval has seconds left to run. Suppose a 60-second episode reaches second 58 and the controller requests a nine-second switch. The simulator executes two seconds of amber and stops at second 60 before all-red or the new green can start. In that terminal observation, `stage` still identifies the outgoing stage that was clearing when the clock ran out.

Always read `step.seconds` for the elapsed duration of a decision and `step.time` for cumulative simulated seconds. Assuming every switch lasts nine seconds will miscount elapsed time on the final transition and misalign any plot built from cumulative decision counts.

## Weight future rewards by elapsed seconds

Imagine you want a reward arriving 60 seconds in the future to carry half the weight of an immediate reward. Call that horizon `H = 60` seconds. After `d` seconds have elapsed, the continuation multiplier from `discount_factor` is `0.5 ** (d / H)`. Check how this behaves on the two adaptive decisions from the default timing table. One three-second hold multiplies future value by `0.5 ** (3 / 60)`, which is about `0.965936`. Three holds in a row span nine seconds and multiply future value by `0.965936 ** 3`, which equals `0.901250`. A single nine-second switch gives `0.5 ** (9 / 60)`, the exact same `0.901250`. With `all_red_s=2`, an eleven-second switch gives `0.5 ** (11 / 60)`, or about `0.880666`.

Now work through one three-second extension in which four vehicles are halted at the end of the first second, two at the end of the second and none at the end of the third. With negative queue rewards `[-4, -2, 0]` and a 60-second half-life, each second receives the weight for the moment that second ends.

| Second ending at | Reward | Weight for `H = 60` | Discounted contribution |
| --- | ---: | ---: | ---: |
| 1 s | −4 | 0.988514 | −3.954056 |
| 2 s | −2 | 0.977160 | −1.954320 |
| 3 s | 0 | 0.965936 | 0.000000 |

Adding the three contributions yields `−5.908376` discounted vehicle-seconds, and the continuation multiplier at the end of the decision is `0.965936`. The function `discounted_interval` computes both values in one call.

```python
from junctionrl.control import discounted_interval

reward, continuation = discounted_interval([-4, -2, 0], half_life_s=60)

def target(done, next_value):
    return reward if done else reward + continuation * next_value
```

When an episode terminates midway through amber or all-red, pass only the seconds actually observed and drop the continuation term from `target`. Notice that the default `step.reward` on `SingleCross` calls `reward_fn` once at the end of the decision, reading only the final snapshot `0` in this example. That single snapshot loses the `−4` and `−2` samples inside the extension. To recover the full sequence, pass a callback with `SingleCross(on_sample=...)` and collect the one-second `Sample` entries as SUMO advances.

### Relating the helper to the experiment runner

The helper credits each sample at the end of its second. Its first sample receives a weight of `0.5 ** (1 / H)`. The [training runner](runner-reference.md) measures offsets from zero, so its first sample has weight one before reward scaling. It also asks for an exponential time constant `T`. Set `T = H / log(2)` to get the same decay between successive samples. For a 60-second half-life this gives about 86.56 seconds.

To compare raw sums, first undo any scaling used by the runner. Then multiply its weighted sum by `exp(-1 / T)` to shift all sample times forward by one second. The discount on the continuation after a complete hold is the same in both conventions.

## Check that splitting a trace preserves the return

You can verify the elapsed-time arithmetic directly in SUMO by running `python examples/discounted_queues.py` with the `sumo` extra installed. The script in [discounted_queues.py](../examples/discounted_queues.py) runs a 600-second episode with `all_red_s=2` and a 60-second half-life under the `longest_queue` controller. It accumulates discounted returns one variable-length decision at a time and checks that their weighted sum matches calling `discounted_interval` once over all 600 individual seconds to within `1e-10`.

That equality guarantees consistency across different partitions of the same trajectory. Changing the control policy still changes the arrivals discharged and the trajectory itself. When running standard Stable-Baselines3 agents through `SingleCrossEnv`, remember that the training loop applies one scalar discount factor `gamma` per decision regardless of whether the step lasted three, nine or eleven seconds. Always report the timing parameters, elapsed simulation time, reward sampling rule and discount convention together so a reader can compare two experiments on equal footing.

## Try both clocks with a tabular learner

The [tabular example](../examples/horizon_pilot.py) uses a small table of action values so you can follow the update without a neural network. It varies two choices independently. The reward can sample the queue at the end of a decision or accumulate it through the interval. The continuation can decay once per decision or with elapsed time.

With the SUMO extra installed, run the following command from the source directory. Choose a new output filename if you want to keep an earlier run.

```sh
python examples/horizon_pilot.py --output timing-example.json
```

Read the traffic seeds and timing settings alongside the contrasts. Compare methods that differ in only one choice. The short training schedule illustrates the calculation and is too small to rank the methods reliably.

If you plan to analyse recurring queue periods with autocorrelation or a spectrum, decision-boundary samples will mislead you because a switch takes longer than an extension. Start from a [uniformly sampled one-hertz queue trace](experiments.md#record-a-time-series), then move to [switch response and planning horizons](timescales.md) to see how a single delayed change behaves over time.
