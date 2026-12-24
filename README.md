<h1 align="center">
  <img src="assets/junctionrl.svg" alt="JunctionRL — Traffic signal control in Python" width="100%">
</h1>

<p align="center">
  <a href="https://acabrejas.github.io/JunctionRL/"><strong>Manual</strong></a> &nbsp;·&nbsp;
  <a href="docs/first-run.md">First experiment</a> &nbsp;·&nbsp;
  <a href="docs/notebook.md">Notebooks</a> &nbsp;·&nbsp;
  <a href="https://pypi.org/project/junctionrl/">PyPI</a> &nbsp;·&nbsp;
  <a href="https://github.com/ACabrejas/JunctionRL/releases/latest">Releases</a>
</p>

**JunctionRL** lets you train traffic signal controllers in SUMO, compare them with conventional control rules on the same journeys and inspect individual decisions. Use the local browser workbench, run a study from YAML or connect your own policy to a Gymnasium environment.

| [Design a study](docs/gui.md#1-design-a-short-experiment) | [Inspect a recorded run](docs/gui.md#4-inspect-the-result) |
| --- | --- |
| [![Designer showing an eight-stage crossing, traffic demand and training budget](docs/gui/designer.png)](docs/gui/designer.png) | [![Results showing the training history, validation checkpoints and held-out traffic](docs/gui/overview.png)](docs/gui/overview.png) |
| Choose the junction, demand, signal timings and reward. | Follow a point on a learning curve down to the signal changes that produced it. |

## Run your first junction

Start with a [Python 3.11 virtual environment](docs/install.md#prepare-python) on Windows or Linux. The following commands install the published release with SUMO and PyTorch, then open the workbench in your browser. The example runs on a CPU and needs no source checkout.

```sh
python -m pip install "junctionrl[gui,experiment]==0.3.0"
junctionrl-gui --workspace my-study
```

1. In **Designer**, keep the starter study. A reinforcement learning controller (PPO) requests one of eight green stages every nine seconds. Each stage serves a group of compatible movements.
2. Open **Review & jobs → Run locally**. Check the destination and select **Confirm and run**.
3. In **Local jobs**, choose **Open results** when the study finishes. Select the learner, then **Decisions**. You should find six training episodes with twelve decisions each.

The same workspace command reopens your jobs. For an existing run, [open its folder directly](docs/gui.md#open-a-workspace). Inspection works without SUMO or the trained model.

### What happened between 36 and 45 seconds?

In this recorded example the controller requested stage 7. Stage 1 was halfway through its six-second minimum green. The remaining three seconds of green, three seconds of amber and three seconds of all-red occupied the entire interval. **Stage 7 received no green during that decision.**

[![Decision 5 shows the requested west approach, the east–west movements still receiving green, and the three parts of the nine-second interval](assets/decision-detail.png)](docs/gui.md#4-inspect-the-result)

Open **Agent inputs** to see what the controller could observe. Under **Measurements**, check what went into the reward. A vehicle can spend several seconds waiting and clear the junction before the next observation. The final queue alone would miss that delay.

## Design a comparison

[![Five SUMO junctions drawn at a common scale, with three, four, eight, ten and twelve signal stages](docs/results/junctions.svg)](docs/junctions.md)

The five junctions above sit alongside [four two-stage layouts](docs/layouts.md) and [four corridors](docs/sumo-corridor.md). All 13 support [pedestrian crossings](docs/pedestrians.md). The eight-stage `protected_cross` in the centre is the starter junction.

**Does it help to request green more often?** Reopen **Designer**. Under **Study**, keep the nine-second baseline and add a six-second alternative. Over the same 108 seconds the controller now makes 18 requests instead of 12. Choose **Review & jobs → Run locally** and confirm a new run with both variants.

When both finish, open **Experiments**, select the learners from both variants and choose **Compare**. These short runs let you check the setup. The [matched experiment](docs/experiments-runner.md#compare-two-decision-intervals-locally) repeats both settings with three learner seeds and reserves separate traffic for validation and evaluation.

- Look for **Matched routes**. The same number of vehicles can take very different routes through a junction.
- Read **Time loss** alongside the number of vehicles that entered and finished their trips. A controller can accumulate less time loss simply by admitting fewer vehicles.
- Compare each learner with **Fixed** and **Queue** at its own decision interval. Their opportunities to switch change too.

## Investigate a decision

In **Decisions**, cite the request at 36 seconds and the first matching green at 45 seconds. Save both in a [research note](docs/research.md). The nine seconds between them measure the signal’s response. To study how long vehicles lost on their journeys, select held-out vehicle time loss instead.

| [Trace the decision](docs/gui/research-note.png) | [Check the proposed study](docs/gui/research-plan.png) |
| --- | --- |
| [![A note cites the request and the first matching green](docs/gui/research-note.png)](docs/gui/research-note.png) | [![The preview lists both intervals, traffic draws and training budget](docs/gui/research-plan.png)](docs/gui/research-plan.png) |

Choose a saved CPU study and review the comparison, seeds and training budget. The built-in comparison agent uses local rules and needs no model download or API key.

| Action | What happens next |
| --- | --- |
| **Propose only** | Read the proposed change, ask for a correction or save it as a new draft. Training stays off. |
| **Run and report** | Confirm one fixed investigation. The local worker runs the variants, checks traffic coverage and returns measurements and cited commentary to the note. |

You can close the browser while the job runs. Reopen the same workspace to inspect the report. If the recorded routes differ, JunctionRL withholds the paired estimate. You decide what to test next.

## Reproduce a study from YAML

This separate [four-episode example](examples/configs/recorded-junction.yaml) records the measurements needed to check a reward calculation. Download the [0.3.0 source archive](https://github.com/ACabrejas/JunctionRL/archive/refs/tags/v0.3.0.zip), open a terminal beside `pyproject.toml` and use the environment installed above. Choose a fresh run directory.

```sh
junctionrl check-config --config examples/configs/recorded-junction.yaml
junctionrl train --config examples/configs/recorded-junction.yaml --run runs/lesson
junctionrl validate-checkpoints --run runs/lesson
junctionrl evaluate --run runs/lesson
junctionrl report --run runs/lesson
junctionrl verify-report --run runs/lesson
```

Open `runs/lesson/report.html` to inspect the four checkpoints and the evaluation on two held-out traffic seeds. To browse the decisions, run `junctionrl-gui runs/lesson`. See [training and recovery](docs/experiments-runner.md) if the run stops early.

### Check all 32 rewards without restarting SUMO

The YAML setting `queue_sum` counts halted vehicles once per second. Training adds those penalties over each decision interval. To reproduce the total from the recording, use `queue_integral`, which scores the accumulated vehicle-seconds of waiting. The catalogue entry `queue_sum` scores a single snapshot.

```python
from junctionrl.dataset import Dataset
from junctionrl.reward_catalog import score_reward

data = Dataset("runs/lesson/policies/15/experience")
checked = 0
for header, decisions in data.episodes():
    for row in decisions:
        reward = score_reward("queue_integral", row["measurements"])
        assert reward == row["reward"]
        checked += 1
print(f"Verified {checked} decisions")
```

The [reward catalogue](docs/reward-reference.md) gives worked examples for 66 definitions and 16 presets. You can [rescore a recording](docs/offline.md) wherever it contains the required measurements. To investigate how traffic would have changed under a different action, see [experimental replay and branching](docs/reconstruction.md) for Windows and libsumo.

## Work with JunctionRL

| Task | Guides and examples |
| --- | --- |
| Implement a controller | [Change a queue rule and test it](docs/first-contribution.md) · [Observation features](docs/observations.md) · [Signal timing](docs/timing.md) |
| Train an agent | [13 online methods and supported action spaces](docs/methods.md) · [Input processing](docs/inputs.md) · [Learning and loss plots](docs/diagnostics.md) |
| Build an offline dataset | [Record trajectories](docs/collection.md) · [Coverage and splits](docs/offline.md) · [Five offline learners and policy evaluation](docs/batch-learning.md) |
| Run several experiments | [Parallel sweeps](docs/sweeps.md) · [Resource estimates](docs/performance.md) · [Google Batch and Slurm exports](docs/deployment.md) |
| Present a result | [Read the report](docs/reports.md) · [Watch a policy in SUMO](docs/watch.md) · [Make a film](docs/films.md) |

### Before sending a job to a cluster

The workbench runs locally by default. You can export a ZIP for Google Cloud Batch or Slurm without a cloud account. To [review one Batch job offline](docs/gui.md#6-preview-one-google-batch-job-offline), stop the workbench and reopen the same workspace with the preview flag.

```sh
junctionrl-gui --workspace my-study --batch-preview
```

Select **Review Batch** and compare the seeds, worker size and destination with your study. The review stays in the workspace. [Live browser controls](docs/gui.md#7-use-google-batch-with-explicit-approval) are experimental and require a separate `--batch-live` launch. Uploading an image, storing files and running a job can incur charges.

The [Python Batch operator](docs/deployment.md) completed one live collection job in London and verified the downloaded archive. The check covered 12 seconds of synthetic traffic at `protected_cross`. Remote training remains unverified. Tests of browser submission used simulated provider responses.

## Compatibility and project history

**Simulator support.** SUMO supports the complete workflow. [UXsim](docs/uxsim.md) provides selected teaching examples. The [Vissim adapter](docs/vissim.md) requires a licensed Windows installation and has been checked with simulated COM objects.

JunctionRL grew out of doctoral research on traffic signal control in Vissim. For projects using the earlier `rl_tsc` imports, see the [migration guide](docs/changes.md).

[Contribute](CONTRIBUTING.md) · [Cite JunctionRL](CITATION.cff) · [MIT licence](LICENSE) · [Third-party notices](NOTICE)
