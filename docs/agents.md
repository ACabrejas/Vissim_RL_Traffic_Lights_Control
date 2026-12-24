# Train a standard RL agent

Once you have chosen a candidate algorithm from [choosing a learning method](methods.md), you have two ways to train it in JunctionRL. For eight-stage junctions such as `protected_cross`, the managed CLI `junctionrl train` handles `traffic_v1` encoding, checkpointing, trajectory recording, validation on fixed seeds and HTML reporting. For compact two-stage experiments or custom loops written against external libraries, `SingleCrossEnv` exposes a standard [Gymnasium environment interface](https://gymnasium.farama.org/api/env/) directly.

## Pick a layout and traffic profile

To run a short software integration check on a four-arm crossing with shared right-turn lanes, execute the example script from an active environment in the repository root.

```sh
python -m pip install -e ".[sb3]"
python examples/train_sb3.py --algorithm dqn --steps 256 --duration 600 --scenario right_turns --demand arterial --eval-seed 1001
```

The command shares the [layout and demand choices](experiments.md#choose-a-layout-and-demand) of `junctionrl-compare`. Its four queue counts remain in north, east, south and west order, summing both lanes on multi-lane approaches. On `right_turns`, shared turn lanes prevent the policy from distinguishing turning vehicles from through traffic inside those totals.

## Train on the reference layout

`SingleCrossEnv` wraps the SUMO intersection behind Gymnasium while owning signal timing and clearance intervals. Any policy compatible with Gymnasium can observe traffic, select an axis and receive transitions. Install the SUMO and Stable-Baselines3 extras to run the default PPO smoke check.

```powershell
python -m pip install -e ".[sumo,sb3]"
python examples/train_sb3.py --algorithm ppo
```

The script accepts any registered discrete method supported by `single_cross` via `--algorithm`, including `ppo`, `dqn` and `a2c` (with `.[advanced]` installed for `sb3-contrib` methods). It runs `check_env`, wraps masked methods such as `maskable_ppo` with `MaskedRequests`, trains on CPU and prints traffic metrics for a separate evaluation seed. Stable-Baselines3 can round up the training decision count to finish a rollout, so read `training_decisions` in the JSON output. Use `--steps` and `--duration` to adjust workload. Check [Stable-Baselines3 algorithm support](https://stable-baselines3.readthedocs.io/en/master/guide/algos.html) for library details.

You can call `SingleCrossEnv` directly in Python.

```python
from stable_baselines3 import PPO
from junctionrl.gymnasium_env import SingleCrossEnv

env = SingleCrossEnv(duration=900)
try:
    model = PPO("MlpPolicy", env, n_steps=128, batch_size=32, seed=42, device="cpu")
    model.learn(total_timesteps=2048)
finally:
    env.close()
```

Install `.[sumo,gymnasium]` when integrating a learning library other than Stable-Baselines3. Add the `.[test]` extra to execute the simulator test suite with `python -m pytest`.

| Interface | Meaning |
| --- | --- |
| `Discrete(2)` | `0` serves north–south and `1` serves east–west. |
| Observation | `float32` array of north, east, south and west halting counts, stage index (outgoing stage during terminal clearance) and remaining fraction of the episode. |
| Reward | Negative total halting count sampled once after running the selected action. |
| End of episode | The scenario horizon is part of the task. Reaching it returns `terminated=True`, with remaining time observable throughout the episode. |
| Step info | `sim_time_s` and `step_duration_s` expose simulated seconds. The final step adds `traffic_metrics`. |

## Spot the differences from `protected_cross`

Engineers moving between `SingleCrossEnv` and `JunctionEnv` on `protected_cross` should account for four structural differences that affect learning and diagnostics. First, `SingleCrossEnv` evaluates `reward_fn` once inside `_end_step` after the action finishes. By contrast, `JunctionEnv` calls `reward_fn` after every simulated second and sums the result across the decision hold. Second, `SingleCrossEnv` uses `TwoStageTiming`, where holding extends green by `extension_s` (3 s) while switching consumes `amber_s + all_red_s + minimum_green_s` (9 s). Standard SB3 agents still apply one scalar `gamma` per decision regardless of elapsed seconds.

Third, when `maximum_green_s` is set on `SingleCrossEnv`, the simulator can override a hold request based on `green_age_s`, which is missing from the six-value observation vector. On `protected_cross`, `JunctionEnv` exposes `green_age_s`, `clearance_left_s` and `target_stage` explicitly. Fourth, `examples/train_sb3.py` and the direct snippet above pass raw observations straight into `MlpPolicy` without attaching `TrafficFeatures`. Queue values can therefore dominate the first-layer scale unless you supply your own extractor or switch to the managed runner.

Always note how seeds work when writing your own loop. Calling `env.reset(seed=...)` seeds Gymnasium's random generator, which then draws a fresh SUMO traffic seed on every subsequent reset. To pin one exact arrival trace for paired evaluation, pass `env.reset(options={"sumo_seed": 1001})`, matching `examples/train_sb3.py`. Check scheduled and inserted counts alongside [traffic metrics](experiments.md) before comparing controllers.

## Report learned controller performance

Require at least **1,500 completed training episodes per reported trained policy**. Train across multiple independent learner seeds to measure variation between training runs. Record completed episodes, total decision counts, simulated time, reward definition, model settings and the checkpoint selection rule. Short commands such as `--steps 256` or `total_timesteps=2048` verify software integration and data flow. Use episode logging to confirm the completed episode count before reporting any scientific result.

Define the evaluation protocol before launching training. Reserve multiple traffic seeds disjoint from both training and model selection. Pair every controller on identical layout geometry, scheduled departures, duration and SUMO version. Choose baselines suited to the intersection and document signal stages, legal movements and timing constraints. Confirm that each policy's observation vector and action mapping match the evaluated layout, and evaluate transfer to any new layout separately. Report variation across both retraining seeds and traffic seeds using physical metrics such as mean queue, time loss, service gaps and completed trips.

Pass `reward_fn` to `SingleCrossEnv` to try a different learning signal, or pass `timing` to alter clearance and green limits. Read [reward options](rewards.md) and [decision duration and discounting](timing.md) to align objectives with signal timing. When you are ready to run multi-seed studies on `protected_cross` with checkpoint validation and HTML reports, move to [training and evaluation](experiments-runner.md).
