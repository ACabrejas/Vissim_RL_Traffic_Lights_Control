# Use a PTV Vissim network

If you already maintain a road network in PTV Vissim, `VissimEnv` offers an experimental Gymnasium wrapper that controls one signal controller inside an existing `.inpx` file. The Vissim model continues to define geometry, vehicle inputs, routing and any other controllers in the network.

Be clear about the verification boundary before planning research on top of this adapter. All automated checks in `tests/test_vissim.py` run against mock COM doubles, and live verification with a licensed PTV Vissim installation remains pending. As recorded in [the coverage inventory](coverage.md), `pywin32` was also absent from the inspection environment. In `junctionrl.simulators.CAPABILITIES`, `vissim` exposes only `gymnasium` and `com_signal_control`, so it stays outside `junctionrl train`, `evaluate`, `collect` and the YAML experiment runner.

## Install and prepare a working copy

Live execution requires 64-bit Python on Windows and a local PTV Vissim installation with a COM-enabled licence. Inside Vissim, check **Help > Register COM Server** and consult **Help > COM Help** for your installed release. PTV publishes [guidance for external Python scripts](https://support.ptvgroup.com/en-us/knowledgebase/article/KA-04614). Install the optional extra from the toolkit checkout, which adds `gymnasium>=1.2,<2`, `numpy>=1.22` and Windows-only `pywin32>=306`.

```powershell
python -m pip install ".[vissim]"
```

Before writing Python code, prepare four items in Vissim. Work on a copy of your `.inpx` with all companion files beside it, because Vissim writes evaluation outputs according to the model's own settings. Pick one signal controller that accepts `SigState` writes through COM on one-second boundaries, starting with a simple fixed-time controller while no second script or external process writes to its groups. Record the complete list of signal group IDs attached to that controller and group compatible IDs into stages you have checked for movement conflicts, pedestrian clearances and controller interlocks. Finally, list every incoming lane you want the policy to observe as `link-lane` strings in observation order, including upstream lanes where spillback belongs in your queue count.

Listing the complete signal-group roster matters because `VissimNetwork` compares `controller.SGs.GetAll()` against `config.signal_group_ids` before issuing any signal command. A missing or unknown ID raises `VissimError` naming both differences, preventing a typo from leaving an uncommanded group green or running an internal programme.

## Configure stages and request decisions

The example below controls controller `61` with five signal groups (`4`, `9`, `12`, `18`, `21`) and three stages. Replace the `.inpx` path and every ID with values from your model. Stages `0` and `2` both include group `4`, while group `21` stays red throughout because no stage lists it.

```python
from junctionrl.simulators.vissim import VissimEnv, VissimSignalConfig
from junctionrl.stages import StageTiming

config = VissimSignalConfig(
    controller_id=61,
    signal_group_ids=(4, 9, 12, 18, 21),
    stages=((4, 9), (12,), (4, 18)),
    approach_lanes=(("10-1", "10-2"), ("21-1",), ("12-1",)),
)

with VissimEnv(
    r"C:\models\my_junction.inpx",
    config,
    duration=20,
    decision_interval_s=1,
    timing=StageTiming(minimum_green_s=6, amber_s=3, all_red_s=2),
) as env:
    observation, info = env.reset(seed=42)
    terminated = False
    while not terminated:
        observation, reward, terminated, truncated, info = env.step(2)
        print(info["sim_time_s"], info["signal_indication"], info["queues"], reward)
```

Validation runs before Vissim opens so configuration mistakes fail immediately.

| Argument or field | Constraint enforced by `junctionrl` |
| --- | --- |
| `controller_id` | Positive integer matching an existing signal controller |
| `signal_group_ids` | Nonempty sequence of distinct positive integers matching the controller's full roster |
| `stages` | At least two distinct nonempty stage tuples whose IDs all appear in `signal_group_ids` |
| `approach_lanes` | Nonempty sequence of nonempty `link-lane` strings (for example `'12-2'`), unique across approaches and within each link's `NumLanes` |
| `duration`, `decision_interval_s` | Positive integers in simulated seconds (defaults `600` and `3`) |
| `timing` | `StageTiming` instance (defaults `minimum_green_s=6`, `amber_s=3`, `all_red_s=2`, `maximum_green_s=None`) |
| `sim_resolution` | Positive integer or `None` to inherit the model's `SimRes` |
| `vehicle_input_volumes` | Mapping from positive input IDs to finite nonnegative volumes in vehicles/h for `Volume(1)` |
| `prog_id` | String matching `Vissim.Vissim` or a version suffix such as `Vissim.Vissim.10` |

Actions are zero-based indices into `config.stages`. Each call to `step(action)` repeats the requested stage for `min(decision_interval_s, duration - sim_time_s)` simulated seconds, so the final decision shrinks when `decision_interval_s` does not divide `duration`. At `reset`, `VissimSignalUnit.take_control` commands all groups `RED` and then commands the initial stage `GREEN` before the first controller tick so every group enters COM override (`ContrByCOM`). Whenever a stage switch begins, `StageClock` sends `AMBER` to the outgoing stage and then `RED` to every group before enabling the target stage. `VissimSignalUnit.apply` always commands `RED` before any permissive indication, and groups shared between consecutive stages pass through the same clearance. If a new request arrives during clearance, `StageClock` can consider it only after the committed stage finishes its minimum green. Setting `maximum_green_s` caps a green hold and advances cyclically to the next stage when the policy asks to stay past that cap.

After advancing `SimRes` substeps to complete one simulated second, `VissimSignalUnit.verify` reads back both `ContrByCOM` and `SigState` for every group. A silent rejection, a lost override or a stalled `SimSec` raises `VissimError` straight away.

The observation vector begins with the queued vehicle counts grouped by `approach_lanes` in configured order. Its final five elements come from `junctionrl.observations.stage_observation` and report the current or outgoing stage index, green age in seconds, remaining clearance seconds, target stage index and fraction of the episode remaining. During clearance, the stage index still names the outgoing stage. The `info` dictionary exposes `vissim_seed`, `sim_time_s`, `step_duration_s`, `queues` and `signal_indication` (reflecting the last simulated second of the decision).

Understand how rewards differ from the SUMO `JunctionEnv` tutorial in [the first practical exercise](first-run.md). `VissimEnv` reads Vissim's `InQueue` attribute for vehicles on the configured lanes and calls `reward_fn(info["queues"])` once per decision on the final second's snapshot, defaulting to `junctionrl.rewards.queue_sum`. It does not sum halted vehicle-seconds across intermediate seconds inside a multi-second decision. Pass another callable such as `junctionrl.rewards.queue_squared` to adjust the penalty shape, and review [reward functions](rewards.md) before comparing curves. Because Vissim's `InQueue` classification and SUMO's halting speed threshold define different traffic states, treat queue numbers as simulator-specific.

## Manage resets, demand overrides and COM lifetime

Calling `reset(seed=42)` seeds Gymnasium's random generator and draws a Vissim seed in the range `1` to `2_147_483_647`, reported in `info["vissim_seed"]`. Notice that this range starts at `1`, while SUMO accepts `0` as well. Reuse an exact Vissim seed with `reset(options={"vissim_seed": 123})`.

Each reset reloads the `.inpx` into the same dedicated COM server started via `DispatchEx` with `CLSCTX_LOCAL_SERVER`. It configures `SimPeriod = duration + 1` (keeping vehicle state readable during the final sample at `duration`), `RandSeed`, `NumRuns = 1`, `SimBreakAt = 0` and optionally `SimRes`. When you pass `vehicle_input_volumes={53: 750}`, `VissimNetwork` updates `Volume(1)` in vehicles per hour for each listed input ID at every reset and verifies readback. Routing, vehicle composition and later time intervals stay inside the Vissim model.

Keep one environment per Python process and call `reset`, `step` and `close` on the same apartment-threaded Python thread while COM is open. Calling any of them from another thread raises `VissimError` naming thread ownership. Using the `with VissimEnv(...) as env:` context manager ensures `stop()` and `Exit()` run on exit. If any error occurs during `reset` or `step` (including a missing link, unexpected `InQueue` value outside `{True, False, -1}`, rejected `SigState` or stalled clock), the environment closes its COM instance immediately and clears its active episode so any later `step` raises `gym.error.ResetNeeded`. The adapter never saves the `.inpx` or deletes prior evaluation files. `render_mode` must remain `None`. If Vissim displays its application window, that comes from Vissim itself.

## Verify with mocks and on a licensed machine

On any machine with Gymnasium installed and no Vissim licence, run the mock regression suite.

```sh
python -m pytest tests/test_vissim.py
```

Those tests exercise eight-stage timing traces, shared signal groups, live queue reads, reset reloading, shortened final intervals, rejection of invalid stages and mismatched rosters before any signal write, loss of `ContrByCOM`, failure cleanup on load, stop and exit, duplicate lane rejection and thread ownership. Passing mocks confirm Python integration logic while leaving real COM timing behaviour untested.

On Windows with a licensed Vissim installation, verify a working copy and record the Vissim version, service pack, network path, seed and `SimRes`. First, run a one-second decision trace and check the signal times table or signal-group states to confirm that the initial green holds for its minimum and that every `AMBER`, `RED` and `GREEN` transition lands at the expected controller tick. Recall that `reset` reports the initial command at time zero before the first controller tick. Consult the COM Help supplied with your installed version of Vissim if controller attributes differ. Second, inspect a multi-lane queue and reconcile `info["queues"]` against Vissim vehicle records (`Lane` and `InQueue`) at the same second, including upstream spillback and the final decision. Third, reset with the same `vissim_seed` and replay identical requests to confirm matching state and reward traces, then test an early reset, a double close and a fresh environment while checking that the dedicated Vissim instance exits cleanly and reviewing any evaluation files created by the model.

This adapter covers one controlled junction, explicit stages, whole-second amber and all-red, `InQueue` lane counts and optional interval-1 input overrides. Red-amber, controller-specific signal sequences, native queue-counter and delay evaluations and coordinated multi-junction control require other workflows. Provide your own licensed Vissim network and matching signal definitions. For full reproducible training and evaluation today, switch to [the first SUMO exercise](first-run.md) or review [the component guide](project-guide.md) to select the right module.
