<h1 align="center">
  <img src="assets/junctionrl.svg" alt="JunctionRL — Traffic signal control in Python" width="100%">
</h1>

<p align="center">
  <a href="https://pypi.org/project/junctionrl/"><img src="https://img.shields.io/pypi/v/junctionrl?color=0f766e" alt="PyPI version"></a>
  <a href="https://pypi.org/project/junctionrl/"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fpypi.org%2Fpypi%2Fjunctionrl%2Fjson&amp;query=%24.info.requires_python&amp;label=python&amp;color=blue" alt="Required Python version"></a>
  <a href="https://github.com/ACabrejas/JunctionRL/actions/workflows/tests.yml"><img src="https://github.com/ACabrejas/JunctionRL/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/ACabrejas/JunctionRL" alt="MIT Licence"></a>
</p>

<p align="center">
  <a href="https://acabrejas.github.io/JunctionRL/"><strong>Manual</strong></a> &nbsp;·&nbsp;
  <a href="#installation">Installation</a> &nbsp;·&nbsp;
  <a href="#quick-start">Quick start</a> &nbsp;·&nbsp;
  <a href="docs/gui.md">Workbench</a> &nbsp;·&nbsp;
  <a href="docs/study.md">External agents</a> &nbsp;·&nbsp;
  <a href="docs/notebook.md">Notebooks</a> &nbsp;·&nbsp;
  <a href="https://github.com/ACabrejas/JunctionRL/releases/latest">Releases</a>
</p>

**JunctionRL** is a Python toolkit and local browser workbench for reproducible **traffic signal control** and **reinforcement learning** experiments in [SUMO](https://eclipse.dev/sumo/).

Most RL traffic-control scripts blur what an agent *requests* with what the signals *actually display*. JunctionRL enforces real signal clocks, evaluates learners against conventional baselines on **identical scheduled routes**, and records auditable decision histories you can inspect, rescore under new rewards, train offline learners on, or drive cleanly from an external AI assistant—without restarting the simulator.

[![JunctionRL Decision Inspector comparing Requested Stage 7 (W split) against Executed Stage 1 (E–W through and right), showing 3 s remaining minimum green, 3 s amber, and 3 s all-red filling the 9 s interval](assets/decision-detail.png)](docs/gui.md#4-inspect-the-result)

*Requested vs. executed control on `protected_cross`: Stage 7 is requested while Stage 1 still owes 3 s of minimum green, followed by 3 s of amber and 3 s of all-red—so Stage 7 receives no green during that 9 s decision interval.*

---

## Why JunctionRL?

- **Decoupled signal clocks** — `StageClock` and `TwoStageTiming` enforce minimum green, amber, all-red, and maximum green independently of the learner, exposing feasible `request_mask()` actions (vehicle-only) and exact `step_duration_s` for partial terminal holds.
- **Physical-time discounting & interval fidelity** — Scale discount factors to physical seconds (`discount_factor`, `interval_reward`) and integrate 1 Hz measurements across each decision interval rather than relying on end-of-step snapshots.
- **Route-matched, admission-aware evaluation** — Check scheduled `routes_sha256` digests, report `scheduled / inserted / arrived` trips alongside queues, run `Fixed` and `Queue` baselines at each variant's own decision interval, block train/validation/test seed overlap, and verify copied reports with `junctionrl verify-report`.
- **Literature-cited reward catalogue** — 82 entries (66 definitions and 16 weight presets) linked to source papers and equations, with strict sign, unit, and missing-sensor validation—using identical standard-library code online and offline.
- **Zero-dependency offline audit & crash-safe runs** — Core `junctionrl` uses only the Python standard library to relabel SHA-256-verified episodes, audit state-action coverage, and create leakage-free splits across repeated seeds and counterfactual branches via union-find; online runs use atomic checkpoint commits and byte-exact diagnostic recovery.
- **External-agent ready, researcher controlled** — Versioned JSON and Python study APIs (`junctionrl study`) let external AI tools discover capabilities, preview validated studies, run one explicitly approved local or cloud study, and cite verified results—with zero embedded chat, model, or autonomy loop, and **Allow cloud spending** off by default.

---

## Installation

Requires **Python 3.10+** (**Python 3.11** is the tested reference version on Windows and Linux) inside a virtual environment—see [docs/install.md](docs/install.md#prepare-python) for venv commands.

```sh
# 1. Core library only (zero dependencies: clocks, demand, reward catalogue, offline dataset audit)
python -m pip install junctionrl

# 2. SUMO 1.29.0 + Gymnasium environments (lightweight simulation, no PyTorch)
python -m pip install "junctionrl[gymnasium]"

# 3. Local browser workbench (design studies, inspect saved runs & export cluster plans—no simulator)
python -m pip install "junctionrl[gui]"

# 4. Full workbench + SUMO + online RL training (installs SUMO, Stable-Baselines3 & PyTorch; trains on CPU by default)
python -m pip install "junctionrl[gui,experiment]"
```

**Installing from a source checkout (including before a new release reaches PyPI):** run `python -m pip install -e ".[gui,experiment]"` (or `.[gymnasium]`, `.[gui]`, `.[experiment]`) in the directory containing `pyproject.toml`.

> **Download size note:** `[experiment]`, `[advanced]`, and `[batch]` install `torch`. On Linux, PyPI serves multi-GB CUDA wheels by default; pre-install CPU-only PyTorch first (`python -m pip install "torch>=2.6,<3" --index-url https://download.pytorch.org/whl/cpu`) if you do not need GPU wheels.

<details>
<summary><strong>All optional extras &amp; verification commands</strong></summary>

| Install command | What it adds |
| --- | --- |
| `python -m pip install "junctionrl[sumo]"` | `eclipse-sumo`, `sumo-data`, `traci`, and Windows in-process `libsumo` (all pinned to `1.29.0`) |
| `python -m pip install "junctionrl[experiment]"` | `[gymnasium]` plus `stable-baselines3`, `torch`, `PyYAML`, `tensorboard`, and `psutil` |
| `python -m pip install "junctionrl[advanced]"` | `[experiment]` plus `sb3-contrib` (`trpo`, `maskable_ppo`, `recurrent_ppo`, `qrdqn`) |
| `python -m pip install "junctionrl[batch]"` | `torch` for CPU offline RL (`bc`, `fqi`, `cql`, `bcq`, `iql`, `fqe`) |
| `python -m pip install "junctionrl[deploy]"` | Lightweight `junctionrl-deploy` CLI for Google Cloud Batch & Slurm bundles (no simulator) |
| `python -m pip install "junctionrl[notebook]"` | `[gymnasium]` plus `jupyterlab` and `matplotlib` (notebooks live in `examples/` in the source archive) |
| `python -m pip install "junctionrl[films]"` | `[gymnasium]` plus `pillow` and `imageio-ffmpeg` (`examples.films` requires a source checkout/archive) |
| `python -m pip install "junctionrl[uxsim]"` | `uxsim==1.16.0` for fixed-plan replay (standalone corridor script `examples/corridor.py` is in the source archive) |
| `python -m pip install "junctionrl[vissim]"` | `gymnasium`, `numpy`, and Windows `pywin32` for the experimental PTV Vissim COM wrapper |

Verify any installation with `python -m pip check` and `junctionrl algorithms`.

</details>

---

## Quick start

Activate your Python 3.11 virtual environment (see [Installation](#installation) or [docs/install.md](docs/install.md#prepare-python)), then choose how you want to start:

### 1. Python & Gymnasium API (fast simulation without PyTorch)

Requires `"junctionrl[gymnasium]"` (or `"junctionrl[sumo]"` for the low-level `SingleCross` interface):

```python
from junctionrl.demand import PROFILES
from junctionrl.simulators.sumo import make_env

with make_env(
    "protected_cross",
    duration=72,
    decision_s=9,
    demand=PROFILES["arterial"],
) as env:
    obs, info = env.reset(options={"sumo_seed": 40})
    done = False
    while not done:
        action = env.baseline("queue", obs)  # replace with your own policy
        obs, reward, terminated, truncated, info = env.step(action)
        done = terminated or truncated

    m = info["traffic_metrics"]
    print(
        f"scheduled={m['scheduled']} inserted={m['inserted']} "
        f"arrived={m['arrived']} mean_queue={m['mean_queue_vehicles']:.2f}"
    )
# SUMO 1.29.0: scheduled=44 inserted=44 arrived=11 mean_queue=3.97 (33 still in network at 72 s)
```

Call `env.decision_constraints()` to inspect active timing locks, or `env.request_mask()` for feasible actions (vehicle-only; requires `pedestrians=0`). Always use a `with` block on Windows: headless `libsumo` runs in-process and permits one active simulation per Python process.

### 2. Local browser workbench

Requires `"junctionrl[gui,experiment]"` to train locally, or `"junctionrl[gui]"` to design studies, adjust cloud spending settings, and inspect existing runs without SUMO:

```sh
junctionrl-gui --workspace my-study
```

Open **Designer** to inspect the starter eight-stage `protected_cross` PPO study, launch it under **Review & jobs → Run locally**, and explore **Overview** and **Decisions** once it finishes. Re-running the same command reconnects to saved jobs; opening a finished run folder (`junctionrl-gui runs/lesson`) needs neither SUMO nor the trained model.

### 3. Reproducible YAML study from the CLI

From a cloned repository or the [latest release source archive](https://github.com/ACabrejas/JunctionRL/releases/latest) (which supplies `examples/configs/`), install `"junctionrl[experiment]"` (or `-e ".[experiment]"`) and run:

```sh
junctionrl check-config --config examples/configs/recorded-junction.yaml
junctionrl train --config examples/configs/recorded-junction.yaml --run runs/lesson
junctionrl validate-checkpoints --run runs/lesson
junctionrl evaluate --run runs/lesson
junctionrl report --run runs/lesson
junctionrl verify-report --run runs/lesson
```

This trains PPO on `protected_cross`, validates every checkpoint on reserved traffic, evaluates the final policy against matched `Fixed` and `Queue` baselines on unseen seeds, and writes a self-contained `runs/lesson/report.html` (also browsable in `junctionrl-gui runs/lesson`).

### 4. Structured study CLI for external AI agents

External assistants (such as Codex, Claude Code, or Antigravity) can inspect capabilities and preview a validated study without launching any job:

```sh
junctionrl study discover
junctionrl study preview --workspace my-workspace --request examples/study.json
```

In Python, call `junctionrl.study.discover()` (which includes an editable `exampleRequest` even without a source checkout) and `junctionrl.study.preview(workspace, request)`. After the researcher reviews the normalised variants, workload, and target (**local** vs. **cloud**), approve one exact `STUDY_ID` via `junctionrl study run --workspace my-workspace --request request.json --approve STUDY_ID`. See [docs/study.md](docs/study.md).

---

## Core components

### Local browser workbench

`junctionrl-gui` serves a private loopback (`127.0.0.1`) interface for designing, running, and auditing experiments without editing YAML by hand:

[![JunctionRL Workbench Designer showing protected_cross stages, directional demand profiles, and live simulated-time Study Budget](docs/gui/designer.png)](docs/gui.md#1-design-a-short-experiment)

- **Design & preflight** — Pick junctions, demand profiles, signal timing, rewards, algorithms, and explicit train/validation/held-out seed splits with live simulated-time budgets and seed-overlap checks.
- **Recoverable local jobs & external study inspection** — Run CPU variants sequentially, monitor live stage logs, cancel safely, resume interrupted runs from committed checkpoints, or open **Local jobs → Inspect study** to inspect external-agent studies read-only in the same workspace.
- **Route-matched comparison & decision inspection** — Compare learners across variants with route-digest verification, drill down from learning curves to individual signal decisions, or export self-contained deployment ZIPs.

### Working with external AI agents

JunctionRL embeds **no chat interface, no language model, and no autonomy loop**. Instead, it exposes versioned JSON and Python operations (`junctionrl study` and `from junctionrl import study`) so an external assistant handles dialogue, literature, study translation, and interpretation while the researcher stays in charge of the science and execution:

- **Discover & preview without side effects** — `junctionrl study discover` / `junctionrl.study.discover()` returns installed scenarios, algorithms, rewards, held-out metrics, dependency preflight, and an editable template. `junctionrl study preview` normalises one to six explicit CPU variants, validates disjoint seeds and metric compatibility, estimates workload and rollout overshoot, and returns a content-bound `studyId` without launching anything.
- **Explicit human approval & target choice** — Present the previewed `studyId`, variants, workload, and execution target (**local** or **cloud**) to the researcher. `junctionrl study run --workspace W --request R --approve STUDY_ID` binds one local job to that exact preview; repeating an approval reopens the existing job, and changed inputs require a fresh preview. Track progress via `plan`, `status`, `logs`, `cancel`, and explicit `recover`.
- **Verified results & citations** — `junctionrl study results` returns units, `complete`, per-variant `verified` status, exclusions, learner/traffic coverage, matched differences (`right - left`), file SHA-256 citations, and limitations. Missing or mismatched evidence withholds paired comparisons.
- **Host trust boundary** — A `studyId` hash identifies settings, not human consent. Enforce approval and shell/filesystem/credential restrictions through your host client permissions. See [docs/study.md](docs/study.md).

### Research notebook & offline comparison helper

From a recorded run (such as the 36 s → 45 s Stage 7 delay shown above), use **Decisions** to cite the request and the first matching green inside a manual [research note](docs/research.md) ([example note](docs/gui/research-note.png)). The nine seconds between them measure signal response. To study journey delay across drivers, choose held-out vehicle time loss instead.

[![JunctionRL Plan investigation screen showing the cited 36 s and 45 s intervals, validated 9 s vs 6 s PPO study budget and seeds, Offline comparison helper scope, and Propose only / Run and report controls](docs/gui/research-plan.png)](docs/research.md)

Select a saved CPU study and review the comparison, ordered seeds, and training budget (one local CPU worker comparing up to two decision intervals). The built-in **offline comparison helper** uses fixed local rules with no AI model, download, or API key.

| Action | What happens next |
| --- | --- |
| **Propose only** | Review the rule-generated draft comparison, request a revision note, or save it as a new draft. Training stays off. |
| **Run and report** | Confirm one fixed local investigation. The worker runs the variants, checks route coverage, and attaches verified measurements and citations to the note. |

You can close the browser while the job runs and reopen the same workspace to inspect the report. If scheduled routes differ, JunctionRL withholds the paired estimate. You decide what to test next.

### Road environments, traffic & baselines

JunctionRL provides **13 synthetic SUMO road environments** across three families, **5 built-in demand profiles** (`balanced`, `arterial`, `tidal`, `near_saturation`, `overnight`), and custom binned N/E/S/W arrival rates:

[![Five SUMO multi-stage junctions drawn from netconvert lane geometry at a common 100 m scale: urban_t, arterial_cross, protected_cross, skewed_arterial, and five_leg](docs/results/junctions.svg)](docs/junctions.md)

*Five multi-stage junctions rendered directly from `netconvert`-generated SUMO lane geometry at a common 100 m scale.*

| Family | Class | Scenarios | Action space & focus |
| --- | --- | --- | --- |
| **Multi-stage junctions** | `JunctionEnv` | `urban_t` (3 stages), `arterial_cross` (4), `protected_cross` (8), `skewed_arterial` (10), `five_leg` (12) | `Discrete(n_stages)` · conflict-checked protected turns, split & overlap stages ([guide](docs/junctions.md)) |
| **Two-stage crossroads** | `SingleCrossEnv` | `single_cross`, `short_blocks`, `right_turns`, `arterial_lanes` | `Discrete(2)` · geometry ablations: arm storage, shared right turns, lane count ([guide](docs/layouts.md)) |
| **Arterial corridors** | `CorridorEnv` | `tee` (1 signal), `pair` (2, 180 m), `arterial3` (3, 180 m), `short_pair` (2, 45 m) | `MultiDiscrete([2] * n_signals)` · green-wave offsets, platoons & spillback ([guide](docs/sumo-corridor.md)) |

[![Southbound vehicle trajectories on a time–space diagram with stop-line signal bands and a heatmap of incoming queues across two coordinated signals](docs/results/progression.svg)](docs/sumo-corridor.md)

*Time–space progression on `pair`: southbound trajectories, stop-line signal indications, and all-approach queue heatmap under a 15 s corridor offset.*

- **Multimodal traffic on all 13 layouts** — Enable pedestrian crossings (`pedestrians=0..3600` persons/h per junction, served by an exclusive all-walk phase with vehicle-clearance verification) and mixed vehicle fleets (`cars`, `mixed_urban`, `freight`, `bus_corridor`, or custom passenger/delivery/bus/truck shares). See [docs/pedestrians.md](docs/pedestrians.md).
- **Conventional baselines** — `fixed` and `queue` (`longest_queue`) are built into `env.baseline()` and `junctionrl evaluate` across all 13 SUMO layouts. Two-stage corridors additionally support `coordinated` (offset green waves), `actuated`, `pressure` (max-pressure), and `webster` plans via `junctionrl.plans` and `junctionrl-corridor` ([docs/signal-plans.md](docs/signal-plans.md)).

### Algorithms, rewards & offline learning

Run `junctionrl algorithms` (works in a zero-dependency install) to inspect the live registry, accepted parameters, and supported environment kinds.

| Mode & status | Family | Methods | Corridor support | Extra |
| --- | --- | --- | --- | --- |
| **Online · Supported** | On-policy & value | `ppo`, `a2c`, `dqn` | `ppo`, `a2c` only | `[experiment]` |
| **Online · Experimental** | On-policy (extended) | `trpo`, `maskable_ppo` *(vehicle-only; `pedestrians=0`)*, `recurrent_ppo` | Yes | `[advanced]` |
| **Online · Experimental** | Value-based | `double_dqn`, `dueling_dqn`, `double_dueling_dqn` | No (single junction) | `[experiment]` |
| **Online · Experimental** | Distributional & actor–critic with replay | `c51`, `rainbow`, `discrete_sac`, `qrdqn` (`[advanced]`) | No (single junction) | `[experiment]` / `[advanced]` |
| **Offline · Experimental** | CPU batch RL & evaluation | `bc`, `fqi`, `cql`, `bcq`, `iql`, plus `fqe` (Fitted Q Evaluation) | No (single junction) | `[batch]` |

- **Reward catalogue (82 entries)** — 66 base definitions and 16 named weight presets covering queues, wait times, time loss, speed, throughput, multimodal vehicle+pedestrian objectives, delay fairness, momentum, network pressure, spillback, and switching penalties. Online SUMO training supports the 74 entries whose measurements SUMO collects (37 vehicle/mixed + 37 multimodal when `pedestrians > 0`); 8 entries require external/offline measurements, and `score_composite` combines rewards in Python/offline workflows ([docs/rewards.md](docs/rewards.md), [docs/reward-reference.md](docs/reward-reference.md)).
- **Zero-simulator offline relabelling & leakage-free splits** — Episodes recorded during training or via `junctionrl collect` are stored as SHA-256-verified compressed blocks. Using only the Python standard library, `OfflineData` verifies measurement availability, rescores trajectories under alternative rewards, projects observations, and keeps repeated traffic seeds and counterfactual branch families together across train/validation/evaluation splits:

```python
from junctionrl.offline import OfflineData

data = OfflineData(["runs/lesson/policies/15/experience"])  # recorded by Quick start #3
split = data.split(seed=314, validation=0.2, held_out=0.25)
if "queue_mean" in data.available_rewards():
    rows = list(data.transitions(reward="queue_mean", projection="queues_stage", families=split.train))
    print(f"Relabelled {len(rows)} training transitions across {len(split.train)} families")
```

- **Counterfactual replay & branching** *(experimental, Windows `libsumo 1.29.0`)* — Fork from a qualified recorded decision (`junctionrl branch` or `junctionrl.counterfactual`) to test alternative signal requests under identical upstream traffic while preserving episode family lineage ([docs/reconstruction.md](docs/reconstruction.md)).

### Playback, sweeps & cloud spending controls

- **Watch, notebooks & films** — Replay rules or saved checkpoints in SUMO-GUI (`python -m junctionrl.watch --run runs/lesson --gui`; experimental desktop check), follow 6 self-contained Jupyter notebooks (`examples/*.ipynb`, [docs/notebook.md](docs/notebook.md)), or render MP4 replays and lane maps (`python -m examples.films`, [docs/films.md](docs/films.md)) from a source checkout.
- **Parallel sweeps & resource planning** — Estimate runtime and disk budgets (`python -m junctionrl.estimate`), run multi-worker local sweeps (`python -m junctionrl.sweep`), and build multi-run HTML comparison dashboards (`python -m junctionrl.experiments.dashboard`).
- **Google Cloud Batch, Slurm & cloud spending controls** — Export self-contained offline scheduler bundles with SHA-256 verification via `junctionrl-deploy` or the workbench without cloud credentials. **Settings → Cloud → Allow cloud spending** defaults **OFF** (persisted per workspace and checked across GUI, CLI, and Python), blocking all new billable cloud staging, submissions, retries, and credit-funded jobs while keeping local studies, offline preview (`--batch-preview`), history, and cancellation of running jobs available. Enabling it reveals a per-investigation spending cap (`EUR`, `GBP`, or `USD`, default zero; read-only for agents via `junctionrl study batch budget`) without submitting or authorising any job. Experimental live Batch controls (`--batch-live` / `BatchOperator`) require separate per-attempt operator approval of a gross estimate and remain distinct from the spending switch ([docs/cloud-budget.md](docs/cloud-budget.md), [docs/deployment.md](docs/deployment.md)).

[![Workbench Settings → Cloud screen showing Allow cloud spending saved Off, currency and maximum cloud spend per investigation fields, and guidance that local studies and offline previews remain available](docs/gui/cloud-settings.png)](docs/cloud-budget.md)

---

## Support & compatibility

| Area | Status | Scope & boundaries |
| --- | --- | --- |
| **SUMO 1.29.0 headless** (workbench, YAML runner, baselines, rewards, offline audit) | **Supported** | Tested on **Windows** (`libsumo`) and **Linux** (`traci`), Python 3.10+ (3.11 reference); macOS unverified. Interactive SUMO-GUI playback is **Experimental**. |
| **External-agent study interface & manual Notebook** ([study](docs/study.md), [notebook](docs/research.md)) | **Supported (local)** | Local `junctionrl study` discovery, preview, explicit approval, single-attempt execution, verified results, and Workbench inspection verified end-to-end with an isolated external client (all 44 citation hashes matched). |
| **Online & offline RL** | **Supported / Experimental** | `ppo`, `a2c`, and `dqn` have end-to-end verified workflows; the other 10 online methods and 6 CPU offline batch methods are **Experimental** (fixture-verified). |
| **Counterfactual replay & branching** | **Experimental** | Qualified on Windows + `libsumo 1.29.0`, cars-only, zero pedestrians, 5 generated junctions, default timing clock & unmodified stages, `queue_integral`/`queue_sum` reward. |
| **Google Cloud Batch, Slurm & cloud spending controls** ([budget](docs/cloud-budget.md), [deploy](docs/deployment.md)) | **Offline & spending gates verified · Live experimental** | Offline ZIP export, `--batch-preview`, and **Allow cloud spending** / per-investigation caps are verified across GUI, CLI, Python, and restarts using simulated provider responses. Live Batch controls remain **Experimental** (`BatchOperator` verified on a synthetic `europe-west2` collection job; browser submission tested with simulated responses; remote training and live Slurm unverified). |
| **UXsim 1.16.0** ([guide](docs/uxsim.md)) | **Compatibility** | Fixed-plan single-cross replay (`junctionrl.simulators.uxsim`) sharing demand schedules and timing clocks, plus standalone deterministic corridor script `examples/corridor.py` (no Gymnasium/training). |
| **PTV Vissim COM** ([guide](docs/vissim.md)) | **Compatibility** | Windows `VissimEnv` Gymnasium wrapper verified against mock COM doubles; live licensed verification pending. |

*Upgrading from `rl-tsc`?* Compatibility imports (`import rl_tsc`) and CLI aliases (`rl-tsc`, `rl-tsc-compare`, `rl-tsc-corridor`) remain available—see [docs/changes.md](docs/changes.md).

---

## Documentation

Read the searchable **[Online Manual](https://acabrejas.github.io/JunctionRL/)** (offline HTML and PDF editions are attached to each [GitHub Release](https://github.com/ACabrejas/JunctionRL/releases/latest)), or jump directly to a guide:

- **Getting started:** [Foundations (no install)](docs/foundations.md) · [Installation](docs/install.md) · [Graphical workbench](docs/gui.md) · [First experiment](docs/first-run.md) · [Six notebooks](docs/notebook.md) · [Troubleshooting](docs/troubleshooting.md)
- **Traffic & junctions:** [Signal stages](docs/stages.md) · [Multi-stage junctions](docs/junctions.md) · [Two-stage layouts](docs/layouts.md) · [SUMO corridors](docs/sumo-corridor.md) · [Pedestrians & fleets](docs/pedestrians.md) · [Signal plans](docs/signal-plans.md)
- **Controllers & rewards:** [Implement a rule](docs/first-contribution.md) · [Observations & inputs](docs/observations.md) · [Timing & timescales](docs/timing.md) · [Learning methods](docs/methods.md) · [Choosing a reward](docs/rewards.md) · [Reward catalogue](docs/reward-reference.md)
- **Studies & offline RL:** [Experimental design](docs/design.md) · [Working with an external AI agent](docs/study.md) · [Investigate a decision](docs/research.md) · [Training & recovery](docs/experiments-runner.md) · [Reports & diagnostics](docs/reports.md) · [Record datasets](docs/collection.md) · [Offline analysis](docs/offline.md) · [Batch learning](docs/batch-learning.md) · [Replay & branching](docs/reconstruction.md)
- **Scaling & reference:** [Watch in SUMO-GUI](docs/watch.md) · [Make films](docs/films.md) · [Sweeps & resource estimates](docs/sweeps.md) · [Google Batch & Slurm](docs/deployment.md) · [Cloud spending controls](docs/cloud-budget.md) · [CLI & Python API](docs/interfaces.md) · [Source & test map](docs/coverage.md) · [Changes](docs/changes.md)

---

## Contributing, citation & licence

JunctionRL began from doctoral research on traffic signal control and is maintained as a standalone open-source engineering toolkit.

- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, test suites, and review guidelines.
- **Licence:** Released under the [MIT Licence](LICENSE). See [NOTICE](NOTICE) for third-party notices and dependency licences.
- **Citation:** Structured metadata is maintained in [CITATION.cff](CITATION.cff):

```bibtex
@software{cabrejas_egea_junctionrl,
  author  = {Cabrejas Egea, Alvaro},
  title   = {JunctionRL},
  version = {0.3.0},
  year    = {2026},
  url     = {https://github.com/ACabrejas/JunctionRL}
}
```
