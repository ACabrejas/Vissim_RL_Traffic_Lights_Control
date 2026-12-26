# Which movement gets the next green?

Five vehicles are waiting at a crossroads. The controller asks for the east–west left turns to get a green. Nine seconds later, nine vehicles are waiting. Did the controller get what it asked for? How much time did drivers spend queuing?

You will follow that decision in SUMO, a simulator that moves individual vehicles through a road network. Then you will give the same junction to a learning controller, inspect a decision it made and compare it with two simple rules.

**Prefer a browser?** The [Workbench walkthrough](gui.md) uses **Home → Start with demo** and needs no Python script. Its six 108-second episodes include research recordings for the graphical Inspector. This chapter follows a different example, with four 72-second training episodes and a diagnostic recording you can read in Python. Keep the two sets of numbers separate.

## Prepare the example

Use Python 3.11 and the [source archive](https://github.com/ACabrejas/JunctionRL/archive/refs/tags/v0.6.0.zip) or the checkout supplied with this guide. Extract it to a short path. Open a terminal in the folder containing `pyproject.toml`, `src` and `examples`. Check that `examples/configs/recorded-junction.yaml` exists. The tutorial uses this file later. If you installed a wheel, get the matching source archive for the examples.

Create a private Python environment for this project. On Windows use PowerShell.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On Linux use a shell such as Bash.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
```

Run the remaining commands in that terminal. If PowerShell blocks activation, replace `python` with `.\.venv\Scripts\python.exe` and `junctionrl` with `.\.venv\Scripts\junctionrl.exe` throughout.

Install the experiment tools once. This includes SUMO, Gymnasium and the PyTorch library used for training. If you plan to stop after comparing the two rules, replace `.[experiment]` with the lighter `.[gymnasium]`. Gymnasium provides the Python interface that lets a controller observe traffic and ask for a signal change.

```sh
python -m pip install -e ".[experiment]"
python -c "from junctionrl.junction_env import JunctionEnv; print('Ready')"
```

You should see `Ready`. If the import fails, check the location printed by `python -m pip show junctionrl`. It should point to this environment. On Windows the examples use libsumo, which runs the simulator inside Python. You can check it with `python -c "import libsumo"`. No traffic window opens during this lesson.

## Read the junction

Open the [junction plans](junctions.md) and find the third drawing, `protected_cross`. The north and south approaches have four incoming lanes each. The east and west approaches have three each. Each lane reports a queue, the number of vehicles currently halted there.

A **stage** gives a group of compatible movements a green. There are eight stages, numbered 0 to 7. Stage 0 serves north–south through traffic and right turns. Stage 3 gives east–west left turns their own green. The controller can request a stage every nine simulated seconds. SUMO advances one second at a time between requests.

The **fixed** rule follows a repeating stage order. The **queue** rule looks at the incoming lanes and requests a stage that can serve the largest number of waiting vehicles. To compare them, give each rule the same planned arrivals. We use the arterial demand profile, which loads the approaches unevenly. The traffic seed, 40, identifies one draw from that profile.

## Run both rules

Read the first 14 numbers of the observation clockwise, starting on the north approach. There are **4 north, 3 east, 4 south and 3 west** lane counts. Python's `obs[:14]` selects them. The remaining five numbers describe the current stage, green age, time left in clearance, target stage and fraction of the episode remaining.

Save this code as `compare_rules.py` next to `pyproject.toml`. Each call to `reset` starts a fresh episode, here a 72-second visit to the junction. Each call to `step` sends one request and returns the next observation, the reward, two flags indicating whether the episode ended and a dictionary of measurements. `ended` marks a terminal state, here the end of the scheduled 72 seconds. `cutoff` would indicate a run stopped early by an external limit. Either flag tells us to stop asking for stages.

```python
from junctionrl.demand import PROFILES
from junctionrl.junction_env import JunctionEnv

for rule in ("fixed", "queue"):
    with JunctionEnv("protected_cross", duration=72, decision_s=9,
                     demand=PROFILES["arterial"]) as env:
        obs, info = env.reset(options={"sumo_seed": 40})
        while True:
            start = info["sim_time_s"]
            waiting = int(sum(obs[:14]))
            request = env.baseline(rule)
            obs, reward, ended, cutoff, info = env.step(request)
            if rule == "fixed" and start == 45:
                print("Before:", waiting, "Request:", request)
                print("After:", int(sum(obs[:14])), "Reward:", reward)
            if ended or cutoff:
                break

        trips = info["traffic_metrics"]
        print(rule, trips["scheduled"], trips["inserted"], trips["arrived"],
              round(trips["mean_queue_vehicles"], 2))
```

Run the file from the same terminal.

```sh
python compare_rules.py
```

With SUMO 1.29.0 on Windows the output was

```text
Before: 5 Request: 3
After: 9 Reward: -55.0
fixed 44 44 10 5.39
queue 44 44 11 3.97
```

Read the last two lines in this order.

| Rule | Scheduled | Entered | Finished | Mean number waiting |
| --- | ---: | ---: | ---: | ---: |
| Fixed | 44 | 44 | 10 | 5.39 |
| Queue | 44 | 44 | 11 | 3.97 |

All 44 scheduled vehicles entered in each run. Only 10 or 11 finished their trips before the clock stopped. Some vehicles were still travelling, others were waiting. An average computed only over completed trips omits most of this traffic. The mean queue counts halted vehicles throughout the episode. The queue rule had a smaller mean on this particular draw.

If the scheduled counts differ between rules, check that both calls use seed 40, the same demand and the same duration. Keep those settings fixed when changing a controller.

## Account for the nine seconds

At second 45, stage 0 has been green for 21 seconds. This is already longer than the six-second minimum green, so the change can begin immediately. In the [timing example](foundations.md), a request arrives just as green begins and has to wait. Here, the fixed rule asks for stage 3. The signal clock must clear vehicles from the previous movement before it can serve the next one.

| Simulation interval | Signal on the road | Vehicles halted after each second |
| --- | --- | --- |
| 45–48 s | Amber for the previous movement | 4, 4, 5 |
| 48–51 s | All approaches red | 5, 6, 7 |
| 51–54 s | Green for stage 3 | 7, 8, 9 |

The count of five belongs to the observation at second 45. At second 46, the first reading in the table, four vehicles are halted. A vehicle can start moving and stop counting as halted while it is still inside the network.

The request succeeded. Stage 3 received three seconds of green during this decision. The other six seconds were spent changing the signal. A request records what the controller chose. The **executed signal** records what drivers saw.

One stopped vehicle contributes one vehicle-second for each second it waits. Add the nine counts in the table to get 55 vehicle-seconds. The reward is −55 because the learner seeks a higher score and we want less waiting. The counts at the start and end alone cannot recover this result.

## Give the junction to a learner

A **policy** maps an observation to a choice of stage. A learning algorithm changes that policy using experience. Here we use Proximal Policy Optimisation (PPO). It collects a short sequence of decisions, then adjusts the probabilities of its choices using the rewards it received and its estimate of future rewards.

The example runs on a CPU. If you installed only the simulation tools earlier, run `python -m pip install -e ".[experiment]"` before continuing.

Open `examples/configs/recorded-junction.yaml`. The junction, reward, demand, duration and nine-second interval match the first exercise. Eight requests fill one episode. PPO collects eight decisions per rollout. This example uses one batch of eight for one pass through each rollout. Four episodes are enough to check that training, saving and recording work.

| Setting | Purpose |
| --- | --- |
| Learner seed 15 (`policy_seeds`) | Initialises the learner and its exploration |
| Traffic seeds 30–33 | Give training four different arrival schedules |
| Validation seed 40 | Reuses the traffic you inspected above to check progress |
| Evaluation seeds 50 and 51 | Reserve two unseen schedules for the final comparison |

Use a fresh output directory. Training saves a checkpoint, a copy of the learner and its training state, after each episode.

```sh
junctionrl train --config examples/configs/recorded-junction.yaml --run runs/lesson
junctionrl validate-checkpoints --run runs/lesson
```

Training should report `completed_episodes` of 4 and `decisions` of 32. The validation command should print a path ending in `checkpoint-validation.json` and `"measurements": 4`. In `runs/lesson/checkpoint-validation.json`, each row in `pairs` gives one checkpoint's traffic measurements on seed 40. Follow `mean_queue_vehicles` across the four rows. Holding traffic fixed makes this easier to read than comparing training rewards from different seeds.

If training stops after a checkpoint, confirm the original process has stopped and inspect the error before using `junctionrl resume --run runs/lesson`. The example limits recorded decisions to 1,000,000 bytes. If you extend the lesson and hit that limit, review the recording settings in a new configuration. Resuming the old one keeps its limit. To change settings, edit a copy of the configuration and start a fresh directory. If a directory already exists, choose another name and use it in every subsequent command.

## Compare on fresh traffic

Use the final checkpoint for this exercise. Decide that before looking at the two reserved traffic schedules. Choosing a checkpoint because it scored well on those schedules would make the comparison optimistic.

```sh
junctionrl evaluate --run runs/lesson
junctionrl report --run runs/lesson
```

Open `runs/lesson/report.html` in a browser. Try these checks.

1. In **Learning through training**, set **Rolling window** to one. Each point now represents one episode. A larger window averages neighbouring measurements.
2. In **Final policy on held-out traffic**, compare seeds 50 and 51. Choose mean queue and the queue rule as the reference. A difference of −2 means that on average two fewer vehicles were waiting under PPO. Switch to the fixed rule. The difference can change even though the PPO policy stays the same.
3. Check admissions and completed trips. A shorter queue inside the network can come from fewer vehicles entering it.
4. In **Optimisation diagnostics**, inspect the value loss. It describes errors in the learner's prediction of future reward. A controller can learn to predict a long queue accurately. To judge the traffic, return to the vehicle counts.

These short runs demonstrate how to make a comparison. Four training episodes and two evaluation seeds give little evidence about which policy would work better in regular use.

### Open the finished run in the Workbench

For an interactive view of the same evidence, open the completed directory from the activated environment.

```sh
junctionrl-gui --workspace lesson-workspace runs/lesson
```

In **Results**, open learner 15. In **Final evaluation**, select **Seed 50** and compare **Admitted** and **Completed** with the report’s entered and finished counts. Repeat for **Seed 51**. The diagnostic recording in this lesson supports the Python exercise below. For graphical decision playback, start a separate draft with **Study → Recording → Recording detail** set to **research** and keep the native observation layout.

## Check a recorded decision

Training wrote one dataset for learner 15. Inspect the experience directory inside the run.

```sh
junctionrl inspect --run runs/lesson/policies/15/experience
```

Expect **4 episodes, 32 transitions and 288 simulated seconds**. A transition records the observation, request, outcome and next observation for one decision. If the inspector cannot find a dataset, check that the path ends in `experience` and that the configuration contains `training.recording`.

Save the following as `read_decision.py` next to `compare_rules.py`. It finds a decision with waiting traffic and calculates its reward again using the recorded measurements. This step also works with the core package alone and a copy of the dataset.

```python
from junctionrl.dataset import Dataset
from junctionrl.reward_catalog import score_reward

data = Dataset("runs/lesson/policies/15/experience")
waiting = (
    row for header, rows in data.episodes()
    for row in rows if row["reward"] < 0
)
row = next(waiting, None)
if row is None:
    raise RuntimeError("No decision with waiting traffic found")

recovered = score_reward("queue_integral", row["measurements"])
print("Request:", row["action"], "Executed:", row["executed"])
print("Recorded:", row["reward"], "Recovered:", recovered)
assert row["reward"] == recovered
```

```sh
python read_decision.py
```

For example, one Windows run printed

```text
Request: 1 Executed: [[3, ['rrrrrrryyyyrrr']], [3, ['rrrrrrrrrrrrrr']], [3, ['rrrrGGrrrrrGGr']]]
Recorded: -7.0 Recovered: -7.0
```

Your learner may choose another request. Read `Executed` in order. Each entry pairs a duration in seconds with the signal indications for that part of the decision. In a vehicle signal string, `r` means red, `y` means amber and `G` indicates a protected green. The durations should add to nine seconds. The last two scores should agree. At this junction the simulator calls `queue_sum` once per second and adds the negative counts. The offline scorer `queue_integral` takes the negative of the accumulated vehicle-seconds in the same decision. Those two calculations agree here because SUMO takes one-second steps. Applying `queue_sum` just once at the end would score a single reading. Just as at second 45, you need the whole interval to account for the reward.

For a next exercise, [change a controller](first-contribution.md), [watch a junction](watch.md) or [follow the notebooks](notebook.md). The [configuration guide](experiments-runner.md) explains the settings. Continue to [recording and recovery](runner-reference.md) to reopen your experiment. For problems with installation or playback, see [troubleshooting](troubleshooting.md).
