# Change a controller and test its decisions

The street with a red light has one more waiting vehicle than the street with green. Is that enough reason to change the lights? A controller that reacts to every small difference can spend much of the day clearing one movement for another.

Here you will change a queue rule, test its switching point and compare it with the existing longest-queue rule. We use `single_cross`, a straight-through junction with one lane per approach. Its two actions keep the calculation short enough to do by hand. The [first junction tutorial](first-run.md) uses a different controller interface for eight stages.

## Start with a known result

Open the source checkout and activate its Python environment. From the folder containing `pyproject.toml`, install the simulator and testing tools.

```sh
python -m pip install -e ".[sumo,test]"
python -m pytest -q tests/test_custom_controller.py
python examples/custom_controller.py --seed 1001 --duration 600 --margin 0
```

Look for five passing tests. A skipped comparison means the active Python environment is missing simulator support. Check `python -c "import sumo, traci"` and, on Windows, `python -c "import libsumo"`.

The command prints two sets of traffic measurements. Find `custom_minus_baseline` at the end. All three differences should be zero. At margin zero both controllers switch only when the other axis has a larger total. A tie keeps the existing stage. A mismatch here is worth investigating before you try a new rule.

## Decide when the light should change

Open `examples/custom_controller.py` and find `threshold_queue`. Its input is an observation. Its output is a requested stage number. The signal clock handles clearance and limits the green to 45 seconds in this exercise.

The four lane counts are in north, east, south, west order. Use `(2, 3, 1, 2)` with stage 0 active.

| Axis | Stage | Waiting |
| --- | ---: | ---: |
| North and south | 0 | 2 + 1 = 3 |
| East and west | 1 | 3 + 2 = 5 |

The opposing lead is two vehicles. The controller uses a strict comparison, `other > active + margin`. Margin 2 therefore holds stage 0. Margin 1 requests stage 1. Try the calculation with stage 1 active before looking at the tests.

## Write the test first

Suppose your rule should switch when the opposing lead **reaches** the threshold and should always hold a tie. Work on a local copy. In `tests/test_custom_controller.py`, replace the body of `test_threshold_policy_holds_and_switches_by_axis_total` with this indented body.

```python
    queues = (2, 3, 1, 2)
    assert threshold_queue(Observation(queues, stage=0), margin=3) == 0
    assert threshold_queue(Observation(queues, stage=0), margin=2) == 1
    assert threshold_queue(Observation(queues, stage=1), margin=2) == 1
    assert threshold_queue(Observation((1, 1, 1, 1), stage=1), margin=0) == 1
```

Run `python -m pytest -q tests/test_custom_controller.py`. The second assertion should fail. That failure identifies exactly the decision you want to change.

In `threshold_queue`, replace its final return statement with these two lines. Keep the existing input checks.

```python
    lead = other - active
    return other_stage if lead >= max(1, margin) else observation.stage
```

Run the tests again. The lower bound of one vehicle protects the tie rule when the margin is zero. This is also how the [first notebook](notebook.md) interprets a required lead. Its timing settings differ from this script's 45-second limit.

## Measure the effect

```sh
python examples/custom_controller.py --seed 1001 --duration 600 --margin 3
```

A lead of at least three vehicles in your version is equivalent to a lead greater than two in the original. To reproduce the comparison with the **unchanged** file, use `--margin 2`.

On Windows with SUMO and libsumo 1.29.0, both rules admitted all 244 scheduled vehicles under balanced demand.

| Rule | Trips finished | Mean queue (vehicles) | Total time loss (vehicle-seconds) |
| --- | ---: | ---: | ---: |
| Longest queue | 164 | 2.382 | 6,469.30 |
| Lead of at least three | 165 | 2.548 | 6,630.44 |

The changed rule finished one extra trip and incurred more time loss. Neither rule learns from the reward. Both choose directly from the observation. Use [traffic measures](experiments.md) to see what enters each total.

Repeat on fresh traffic seeds before drawing conclusions. Preserve the seed, demand, duration, signal settings and exact comparison operator with the results. If a test fails unexpectedly, include the shortest reproduction, operating system and Python and simulator versions in the issue. Use a public example network when sharing a reproduction.
