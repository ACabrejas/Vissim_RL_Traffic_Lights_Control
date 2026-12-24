# Learn JunctionRL in six notebooks

Start with a pair of traffic lights. Change a controller, watch what happens to individual vehicles and inspect the record of each decision. The last lesson asks whether a proposed collection will fit on your machine.

Each lesson is self-contained. If you have just completed the [eight-stage walkthrough](first-run.md), lesson 3 returns to that junction with pedestrians. Lessons 1 and 2 use simpler roads so you can follow one queue or one car.

## Open a notebook

Use Python 3.11 from the source checkout. The folder should contain `pyproject.toml` and `examples`. If you already have a working `.venv`, skip the first line.

On Windows use PowerShell.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[notebook,gymnasium]"
.\.venv\Scripts\python.exe examples/install_sumo_kernel.py
.\.venv\Scripts\python.exe -m jupyterlab
```

On Linux use a shell such as Bash.

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -e ".[notebook,gymnasium]"
.venv/bin/python -m jupyterlab
```

In the JupyterLab browser window, open `examples` and double-click the notebook. The **kernel** is the Python process that runs its cells. Pick **JunctionRL (libsumo)** on Windows. It starts the simulator library before the notebook opens its history database. This avoids a conflict between two versions of SQLite. On Linux choose the environment's Python 3 kernel.

Use **Kernel → Restart Kernel and Run All Cells** for a first pass. To try a change, edit a value and press **Shift+Enter** to run the cell. Rerun the later cells that depend on it. If the results look inconsistent, restart the kernel and run from the beginning. Keep one simulation active per process on Windows.

All default exercises run locally. The switches for training, fitting a model to recorded data, benchmarking workers and using Colab start off.

## Choose a lesson

| Notebook in `examples/` | First thing to check |
| --- | --- |
| [1 · first_experiment.ipynb](../examples/first_experiment.ipynb) | The two rules face the same 244 scheduled trips. |
| [2 · corridor.ipynb](../examples/corridor.ipynb) | A 15-second offset changes where a group of vehicles meets the next red. |
| [3 · multimodal.ipynb](../examples/multimodal.ipynb) | The crossing totals from 60 decisions agree with the episode count. |
| [4 · collect_and_inspect.ipynb](../examples/collect_and_inspect.ipynb) | Both recording profiles contain 124 decisions. |
| [5 · replay_and_branch.ipynb](../examples/replay_and_branch.ipynb) | The original request reproduces the recorded continuation. Requires Windows and libsumo 1.29.0. |
| [6 · parallel_and_cloud.ipynb](../examples/parallel_and_cloud.ipynb) | The two-worker estimate is shorter than the one-worker estimate for the same collection. |

## 1. Read a change of green

On the straight-through crossroads, north and south share one green. East and west share the other. The fixed rule follows a timetable. The longest-queue rule requests the busier direction. Find an east–west green in the upper panel and read the queue counts for those seconds directly underneath it.

![Seconds 90 to 210. Each column pairs the signal indication with north–south and east–west queues.](results/notebook.svg)

The solid blue line counts halted vehicles on the north and south approaches. The dashed orange line counts those on east and west. The curves use one-second readings without averaging. The plots show part of a 600-second episode with balanced traffic and seed 1001.

Here are reference measurements from SUMO 1.29.0 on Windows. A service gap is a continuous stretch with a queue on an axis and no green for it. Mean wait covers only completed trips.

| Rule | Finished | Mean queue (vehicles) | Mean wait (s) | Switches | Longest N–S gap (s) | Longest E–W gap (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed | 159 | 2.71 | 5.96 | 21 | 27 | 28 |
| Longest queue | 164 | 2.64 | 5.63 | 51 | 12 | 14 |
| Lead of at least three | 165 | 2.56 | 6.78 | 33 | 26 | 27 |

The third rule switched less often than longest queue but left each axis waiting longer at least once. Try a required lead of five. Then [put the rule in a Python file](first-contribution.md). That exercise adds a 45-second maximum green, which can change the comparison.

## 2. Follow a platoon

A platoon is a group travelling together. Follow one blue vehicle path through the two signal bands. A horizontal segment means it stopped. The darker patches underneath show where more vehicles waited, including cross-street traffic. Check each plot's colour scale.

Try seed 1002. The [corridor example](sumo-corridor.md) shows why a change in mean queue and a change in completed trips need separate interpretation.

## 3. Add pedestrians

Find a drop in the number waiting. Does the cumulative crossing count jump at the same instant? Someone who has started crossing has left the queue but may still be in the road. See [pedestrian service](pedestrians.md).

For the optional PPO exercise, install `python -m pip install -e ".[experiment]"` in the active project environment and restart the kernel. Change `train_demo` to `True`. The printed [playback command](watch.md) uses a temporary checkpoint. Keep the kernel running until playback finishes.

## 4. Calculate a different reward

Each recorded episode lasts 91 seconds. At three seconds per request that gives 30 complete intervals and a final one-second interval. Four episodes give 124 rows. Check whether each profile can supply the measurements needed for a new score.

For the optional imitation exercise install `python -m pip install -e ".[batch]"` in the same environment. Set `FIT_DEMO = True` before running the lesson. Two training passes demonstrate [learning from saved decisions](batch-learning.md). The final cell removes the temporary datasets.

## 5. Reconstruct a decision

The comparison begins at second 54. Sum the 29 queue readings ending at second 83 to recover the waiting cost in vehicle-seconds. The branch and original trajectory share one identifier for splitting the data.

If the environment check skips the simulator cells, read the [reconstruction requirements](reconstruction.md). If the original continuation differs, investigate that mismatch before interpreting an alternative action.

## 6. Estimate the cost of collecting data

The example calculation uses illustrative measurements. Replace them with a [local benchmark](performance.md) of the profile and duration you plan to collect. Set `RUN_LOCAL_WORKERS = True` for a two-worker check inside the checkout.

The [Colab exercise](cloud.md) has separate switches for installation, one short CPU run and an archive. Leave them off for a local session. To keep a complete run on your own machine, follow the [runner guide](runner-reference.md) and [open a report](reports.md).
