# Component guide

JunctionRL is packaged as `junctionrl`, with source code under `src/junctionrl/`. The core package depends only on Python's standard library (Python 3.10 or later declared in `pyproject.toml`), so timing checks, demand schedules, rewards and observations work even before you install a simulator. Optional extras layer in SUMO, Gymnasium, training libraries, UXsim or Windows Vissim COM bindings according to what you actually plan to run.

If you already work in a particular simulator, start by checking which extra and environment match your task. Keeping unused dependencies out of your virtual environment makes installation faster and avoids mixing incompatible simulator assumptions.

## Choose an installation extra

Install from the repository root with editable mode (`-e`) when working from a source checkout.

| Install command | What it adds |
| --- | --- |
| `python -m pip install -e .` | Core standard-library modules for signal timing, demand, observations, rewards and plans |
| `python -m pip install -e ".[sumo]"` | `eclipse-sumo`, `sumo-data`, `traci` and Windows `libsumo` pinned to `1.29.0` |
| `python -m pip install -e ".[gymnasium]"` | SUMO extra plus `gymnasium` and `numpy` for Python RL environments |
| `python -m pip install -e ".[sb3]"` | Gymnasium extra plus `stable-baselines3` for short learning examples |
| `python -m pip install -e ".[experiment]"` | SB3 extra plus `PyYAML`, `tensorboard` and `psutil` for YAML runs, recovery and reports |
| `python -m pip install -e ".[uxsim]"` | `uxsim==1.16.0` for the partial fixed-plan replay and corridor scripts |
| `python -m pip install -e ".[vissim]"` | `gymnasium`, `numpy` and Windows-only `pywin32>=306` for experimental COM control |
| `python -m pip install -e ".[notebook]"` | Gymnasium extra plus `jupyterlab` and `matplotlib` for SUMO notebooks |

`pyproject.toml` also defines `advanced` (adding `sb3-contrib`), `batch` (adding `torch`), `films` (adding `pillow` and `imageio-ffmpeg`), `docs` (`mkdocs`), `print` (PDF manual toolchain) and `test` (`pytest`). Installing `.[vissim]` adds the Python COM bindings only. PTV Vissim and its licence remain separate local installations. Installing the package registers three primary console commands (`junctionrl`, `junctionrl-compare` and `junctionrl-corridor`) alongside legacy `rl-tsc` aliases.

## Check simulator support before selecting an environment

The package declares its exact simulator scope in `src/junctionrl/simulators/__init__.py` under `CAPABILITIES`.

| Simulator | Declared capabilities | Evidence and current status |
| --- | --- | --- |
| `sumo` | `gymnasium`, `train`, `evaluate`, `playback`, `pedestrians`, `vehicle_mix`, `record`, `protected_cross_windows_replay` | Full research workflow tested with SUMO 1.29.0 |
| `uxsim` | `fixed_plan_replay` | Partial support via standalone scripts, verified by `tests/test_uxsim.py` without Gymnasium or training |
| `vissim` | `gymnasium`, `com_signal_control` | Experimental Windows COM wrapper verified by mock tests in `tests/test_vissim.py`, with live licensed verification pending |

Use this table to avoid wasted setup. A reader looking to train policies with `junctionrl train`, record datasets with `junctionrl collect` or generate HTML reports needs SUMO. A reader evaluating fixed-plan UXsim behaviour needs only `.[uxsim]`. A reader testing an existing `.inpx` file works directly with `VissimEnv` and mock or site-specific checks.

For SUMO scenarios, `junctionrl.simulators.sumo.make_env(scenario, **settings)` selects the matching Gymnasium environment class automatically. Passing an unknown scenario name raises `ValueError` listing all valid names across `JUNCTIONS`, `SCENARIOS` and `CORRIDORS`.

| Class | Observation | Action |
| --- | --- | --- |
| [SingleCrossEnv](agents.md) | Four approach queues, active stage and remaining time fraction | One of two stages (`Discrete(2)`) |
| [JunctionEnv](junctions.md) | Incoming lane queue counts and five timing features | One configured compatible green set (`Discrete(len(stages))`) |
| [CorridorEnv](corridor-training.md) | Incoming and downstream queues plus each junction's timing and remaining time | One stage request per signal (`MultiDiscrete([2] * count)`) |
| [VissimEnv](vissim.md) | User-selected `link-lane` queue counts and five timing features | One configured Vissim stage (`Discrete(len(stages))`) |

The snippet below checks how `make_env` resolves a staged SUMO junction and reports its array shape and action count without training a policy.

```python
from junctionrl.simulators.sumo import make_env

with make_env("protected_cross", duration=72, decision_s=9) as env:
    obs, info = env.reset(options={"sumo_seed": 40})
    print(obs.shape, env.action_space.n, info["sim_time_s"])
```

That call instantiates `JunctionEnv` for `protected_cross`, producing a 19-element observation (`14` incoming lanes plus `5` timing features), `8` discrete stage actions and `sim_time_s` equal to `0`.

Watch the backend lifecycle when running multiple SUMO environments. On Windows, `src/junctionrl/sumo.py` defaults to `libsumo`, which runs inside the Python process and allows one active simulation per process. Opening a second environment before closing the first raises `RuntimeError("libsumo supports one active simulation per process.")`, so use a `with` block or place concurrent runs in separate processes. Linux defaults to `traci`. Set the environment variable `RL_TSC_BACKEND` to `libsumo` or `traci` to choose explicitly. TraCI opens a local TCP socket and may prompt Windows Firewall. GUI playback through `sumo-gui` switches to TraCI automatically.

## Reuse standalone building blocks

Several core modules run without any simulator import, so you can plug them into an existing workflow or a custom simulator adapter.

Signal timing starts with [StageClock](stages.md) for arbitrary multi-stage junctions and [TwoStageTiming](timing.md) for isolated two-stage signals. `StageClock` steps one simulated second at a time while enforcing minimum green, amber, all-red and optional maximum green. It powers both `JunctionEnv` in SUMO and `VissimEnv` in Vissim. `TwoStageTiming` generates complete decision and fixed-plan intervals and drives both SUMO's `SingleCross` and the UXsim examples.

Traffic demand comes from [DemandProfile](experiments.md) and `iter_departures` in `junctionrl.demand`. Each profile stores four equal-length tuples of hourly integer rates (0 to 3,600 vehicles/h) in north, east, south and west order. A traffic seed reproduces the exact scheduled departure times across simulators, while physical road length and insertion rules decide which vehicles actually enter the network.

Controller logic stays decoupled from simulation internals. [Observation tools](observations.md) (`with_queue_cap` and `stage_observation`) transform queue readings and build the five-element clock tail. [Reward functions](rewards.md) (`queue_sum`, `queue_squared`, `queue_with_incentive`, `total_delay`) score measurements directly, and [signal plans](signal-plans.md) accept counts and emit indications with no simulator connection. For alternative simulators and reporting, `junctionrl.simulators.uxsim.run` executes the [UXsim single-cross replay](uxsim.md), `examples/corridor.py` compares offsets in the [UXsim corridor](corridor.md), and [corridor plots](sumo-corridor.md#plot-the-same-traffic-seeds) render recorded JSON traces with `matplotlib` without restarting a simulation.

## Separate current synthetic layouts from historical research

The original research models, Vissim agents and notebooks are kept separately. The protected junctions inside `junctionrl.junctions` (`urban_t`, `arterial_cross`, `protected_cross`, `skewed_arterial` and `five_leg`) are newer synthetic designs created for reproducible testing. The original Single Cross Triple carries its own movements and phase diagram, so check movement definitions carefully before reusing policies or comparing rewards across historical and current networks.

From here, look up exact CLI commands and Python signatures in [commands and Python interfaces](interfaces.md), trace tests and dependency licences in [contributor coverage and checks](coverage.md), or open the simulator chapter matching your setup ([UXsim replay](uxsim.md), [UXsim corridor](corridor.md), [Vissim COM](vissim.md) or [the first SUMO exercise](first-run.md)).
