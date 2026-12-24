# JunctionRL

**Traffic signal control experiments in Python**

JunctionRL lets you compare signal controllers under the same scheduled traffic, train a policy in SUMO and inspect the decisions it made. You can follow a request through amber and all-red, see how the queues changed, and calculate a different reward from the recorded measurements.

[Installation](docs/install.md) · [First experiment](docs/first-run.md) · [Software manual](docs/index.md) · [Notebooks](docs/notebook.md) · [Support and migration](docs/changes.md) · [Contributing](CONTRIBUTING.md)

![Five junctions, from a three-stage T junction to a twelve-stage five-arm junction](docs/results/junctions.svg)

The five junctions above have 3, 4, 8, 10 and 12 vehicle stages. The [network guide](docs/junctions.md) shows which turning movements receive green together. The toolkit also includes four simpler crossings and four corridors. Each of the 13 layouts accepts [pedestrian demand and mixed traffic](docs/pedestrians.md).

[Download v0.2.0 and the PDF manual](https://github.com/ACabrejas/JunctionRL/releases/tag/v0.2.0) | [Read the manual online](https://acabrejas.github.io/JunctionRL/)

## Quick start

Use Python 3.11 for the examples. Download the [source archive](https://github.com/ACabrejas/JunctionRL/archive/refs/tags/v0.2.0.zip) and extract it, or clone the repository. Open a terminal in the directory containing `pyproject.toml`.

```sh
python -m venv .venv
```

Activate the environment with `.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` in Bash. The experiment extra installs the simulator, the Gymnasium interface and the training libraries. A CPU is sufficient.

```sh
python -m pip install -e ".[experiment]"
python -m junctionrl.watch --scenario protected_cross --duration 72 --headless
```

The command runs a fixed plan at the eight-stage junction and prints a traffic summary. Compare the number of vehicles scheduled to depart with the numbers that entered and completed their trips. After only 72 simulated seconds many vehicles will still be on the road. A low average wait among the first arrivals can conceal a long queue.

For a visual demonstration on a desktop with SUMO-GUI, try [playback](docs/watch.md) with buses and pedestrians.

```sh
python -m junctionrl.watch --scenario protected_cross --composition mixed_urban --pedestrians 240 --gui
```

## Run an experiment

The [first lesson](docs/first-run.md) follows a stage request at second 45. It explains why some vehicles can still be waiting nine seconds later even though the requested movement has received green. Once you have seen how the signal clock works, use the same junction to check the training workflow.

```sh
junctionrl train --config examples/configs/recorded-junction.yaml --run runs/lesson
junctionrl validate-checkpoints --run runs/lesson
junctionrl evaluate --run runs/lesson
junctionrl report --run runs/lesson
```

Open `runs/lesson/report.html`. Select a traffic measure and compare the four saved policies on the validation traffic. The final comparison uses two different traffic sequences. This four-episode exercise checks the software and produces a small dataset. To investigate performance, first [design a comparison](docs/design.md) with independent training runs.

The learner's seed is 15. Use it to locate the saved decisions.

```sh
junctionrl inspect --run runs/lesson/policies/15/experience
```

You should find 32 decisions across four episodes. The [offline guide](docs/offline.md) shows how to retrieve a decision and determine which other rewards the measurements support. For a second experiment choose a fresh output directory. Use `junctionrl resume --run runs/lesson` to continue an interrupted job.

## Where to go next

| I want to… | Start here |
| --- | --- |
| Implement my own controller | [Write and test a queue rule](docs/first-contribution.md) |
| Understand an observation | [Sensors and visibility](docs/observations.md) and [policy inputs](docs/inputs.md) |
| Choose a measure of performance | [Reward design](docs/rewards.md) and [82 catalogue entries, including 16 presets](docs/reward-reference.md) |
| Train an agent | [13 online methods](docs/methods.md) and [training configuration](docs/experiments-runner.md) |
| Explain an unexpected learning curve | [Training diagnostics](docs/diagnostics.md) and [matched comparisons](docs/reports.md) |
| Learn from an existing dataset | [Five batch learners and fitted policy evaluation](docs/batch-learning.md) |
| Try another action at a recorded decision | [Replay restrictions and verification](docs/reconstruction.md) |
| Run independent experiments in parallel | [Estimate resources](docs/performance.md) and [schedule a local sweep](docs/sweeps.md) |

## Simulator support

SUMO is the primary simulator. Windows uses in-process libsumo for headless runs. Use a separate process for each simultaneous simulation. The optional [UXsim examples](docs/uxsim.md) demonstrate selected components. The [Vissim adapter](docs/vissim.md) requires a licensed Windows installation and has been checked with simulated COM objects. See the [support table](docs/changes.md) before choosing a workflow.

JunctionRL grew out of doctoral research on traffic signal control in Vissim. The package retains compatibility with the earlier `rl_tsc` import paths. If you have an existing installation, follow the [migration guide](docs/changes.md) before loading a checkpoint.

For attribution use [CITATION.cff](CITATION.cff). The toolkit is distributed under the [MIT licence](LICENSE). [NOTICE](NOTICE) describes the origin of the demonstration networks and third-party dependencies.
