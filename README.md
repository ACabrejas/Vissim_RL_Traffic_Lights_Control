<h1 align="center">
  <img src="assets/junctionrl.svg" alt="JunctionRL — Traffic signal control in Python" width="100%">
</h1>

<p align="center">
  <a href="https://acabrejas.github.io/JunctionRL/"><strong>Manual</strong></a> &nbsp;·&nbsp;
  <a href="https://acabrejas.github.io/JunctionRL/docs/gui.html"><strong>Workbench tutorial</strong></a> &nbsp;·&nbsp;
  <a href="https://pypi.org/project/junctionrl/">PyPI</a> &nbsp;·&nbsp;
  <a href="docs/notebook.md">Notebooks</a> &nbsp;·&nbsp;
  <a href="https://github.com/ACabrejas/JunctionRL/releases/latest">Downloads</a>
</p>

JunctionRL is a Python toolkit for **traffic signal control and reinforcement learning in SUMO**. Design a junction experiment in your browser or in YAML, train a controller, and compare it with conventional signal plans on the same scheduled journeys. Open a recorded decision in the workbench to see what the controller observed, which movements received green and how the queues changed.

## Try the workbench

In a fresh [Python 3.11 environment](docs/install.md), install the workbench and the simulation tools. The first example runs on a CPU.

```sh
python -m pip install "junctionrl[gui,experiment]==0.2.1"
junctionrl-gui --workspace my-study
```

The workbench opens in your browser. **Designer** starts with an eight-stage junction and a short PPO training run. Keep the defaults, open **Review & jobs**, and select **Run locally** to inspect the training file. Choose **Confirm and run** to start.

[![The JunctionRL designer shows the selected movements, approach demand and simulation budget for a protected junction](docs/gui/designer.png)](docs/gui.md)

Open **Local jobs** to follow the run. You can close the browser and come back to the same workspace. When the job finishes, choose **Open results**. The starter study records 72 decisions across six episodes. Use it to learn how to read a run before [designing a comparison](docs/design.md).

Already have a recorded run? Install just `junctionrl[gui]` and pass its directory to `junctionrl-gui`. You can inspect the measurements without installing SUMO or loading the model.

## Why did the controller ask for green and get none?

In the workbench, open **Decisions**. In the recorded example below, the controller asks for stage 7 at 36 seconds. Stage 1 has served only three of its six seconds of minimum green. It stays green for three more seconds, followed by three seconds of amber and three seconds of all-red. That accounts for the entire nine-second decision interval.

[![At 36 seconds stage 7 is requested. The recorded interval shows stage 1, amber and all-red, each lasting three seconds.](assets/decision-detail.png)](docs/gui.md#4-inspect-the-result)

Use the right arrow to follow the next interval. **Agent inputs** shows the observations available to the policy. **Measurements** shows the evidence used to calculate its reward. The distinction matters when a sensor captures only part of a queue.

## Choose the traffic and the controller

[![Five SUMO junctions with 3, 4, 8, 10 and 12 vehicle stages, in increasing order of complexity](docs/results/junctions.svg)](docs/junctions.md)

The [13 SUMO layouts](docs/layouts.md) include four simple crossings, the five junctions above and four corridors. Each supports [vehicle-only and pedestrian demand](docs/pedestrians.md). Change the turning demand, add buses to the fleet or keep traffic identical while varying how often the controller acts.

| Question | Where to start |
| --- | --- |
| Does a shorter decision interval help? | Run the [matched 9 s and 6 s examples](docs/experiments-runner.md#compare-two-decision-intervals-locally). Each uses the same three learner seeds and separate training, validation and evaluation traffic. |
| How does my controller compare with a cyclic plan or a queue rule? | [Write a controller](docs/first-contribution.md), then [compare traffic outcomes](docs/reports.md) on held-out journeys. |
| Which learning methods fit my action space? | Check the [13 online methods](docs/methods.md), their supported layouts and [input processing](docs/inputs.md). |
| Why has learning stalled? | Look at [losses and policy diagnostics](docs/diagnostics.md) alongside checkpoint scores, arrivals and queues. |
| Can I learn from recorded decisions? | [Inspect coverage and split trajectories](docs/offline.md), then try the [five batch learners and fitted policy evaluation](docs/batch-learning.md). |
| What would another action have done? | Read the [experimental reconstruction guide](docs/reconstruction.md) for the Windows and libsumo requirements and the checks needed before branching. |

## Check what you are comparing

Two controllers can receive the same number of vehicles and still face different traffic. Starting with 0.2.1, the workbench checks the scheduled SUMO routes for each held-out traffic seed. A warning identifies older results where only seeds and vehicle counts are available. When the decision interval differs, read each learner against the reference controllers for its own interval. Changing when a controller can request a green can change the reference result too.

## Run an experiment from the terminal

Working from the development branch? Install the checkout with `python -m pip install ".[gui,experiment]"` and use its own examples. The release links below refer to the published package.

Download the [v0.2.1 examples](https://github.com/ACabrejas/JunctionRL/archive/refs/tags/v0.2.1.zip) and open a terminal in the extracted directory. With the installation above, run the following commands in order. Use a fresh output directory.

```sh
junctionrl check-config --config examples/configs/recorded-junction.yaml
junctionrl train --config examples/configs/recorded-junction.yaml --run runs/lesson
junctionrl validate-checkpoints --run runs/lesson
junctionrl evaluate --run runs/lesson
junctionrl report --run runs/lesson
junctionrl verify-report --run runs/lesson
```

Open `runs/lesson/report.html` to compare four checkpoints from one learner on the validation traffic. The final evaluation uses two held-out traffic seeds. To explore the same run in the workbench, use `junctionrl-gui runs/lesson`. To continue interrupted training from a trusted checkpoint, use `junctionrl resume --run runs/lesson`.

### Score the same decisions under a different reward

Six vehicles waiting in one lane and three in each of two lanes give the same total queue. Squaring each lane queue before summing gives the first arrangement twice the penalty. The example below scores the lane queues **at the end of each decision**. The training run accumulates queue lengths every second, so its logged rewards use a different time scale.

```python
from junctionrl.offline import OfflineData

data = OfflineData(["runs/lesson/policies/15/experience"])
for name in ("queue_sum", "queue_squared"):
    rows = list(data.transitions(reward=name))
    print(name, len(rows), "decisions", [row["reward"] for row in rows[:5]])
```

Both passes read the same 32 decisions. The [reward catalogue](docs/reward-reference.md) describes 82 entries, including 16 presets. Use `data.available_rewards()` to check which ones the recorded measurements support. [Relabelling](docs/offline.md) changes the scores assigned to the observed journeys. A controller trained on those scores could take different actions.

## Run more than one job

Use [local sweeps](docs/sweeps.md) to run independent experiments in separate processes. For a remote CPU job, choose **Export deployment plan** in the workbench or prepare a bundle from the terminal.

```sh
junctionrl-deploy --config examples/configs/matched-9s.yaml --target batch --out batch-review
junctionrl-deploy --config examples/configs/matched-9s.yaml --target slurm --out slurm-review
```

Both commands write local files. Before you send a study to a scheduler, compare the seeds in the exported plan with your original study and check the worker count, time limit and storage destination.

In this development build, start `junctionrl-gui --workspace my-study --batch-preview` to [review a single Google Batch job](docs/gui.md#6-preview-one-google-batch-job-offline) in the browser. You can save the review and reopen it without a Google account. The browser runs studies locally and leaves remote submission disabled.

The [deployment guide](docs/deployment.md) covers Google Cloud Batch, Slurm and the experimental Python Batch operator. The operator tests use a simulated Google Cloud CLI. Live scheduler execution remains unverified.

## Support and attribution

SUMO is the primary simulator. Headless runs use libsumo on Windows and TraCI on Linux. The [UXsim examples](docs/uxsim.md) demonstrate selected interfaces. The [Vissim adapter](docs/vissim.md) requires a licensed Windows installation and has been tested with simulated COM objects.

JunctionRL grew out of doctoral research on traffic signal control in Vissim. The [migration guide](docs/changes.md) covers the earlier `rl_tsc` imports, checkpoint compatibility and support levels.

[Contribute](CONTRIBUTING.md) · [Cite JunctionRL](CITATION.cff) · [MIT licence](LICENSE) · [Third-party notices](NOTICE)
