# Inputs to a traffic signal policy

An observation arrives from SUMO in physical units such as halted vehicles, elapsed seconds and integer stage indices. Feeding those numbers straight into a neural network creates awkward scales. Queue counts can climb into the dozens while the remaining episode fraction stays inside `[0, 1]`, and nominal stage numbers like `7` carry far larger magnitude than `0` even though stage labels identify movement plans without any numeric ordering. Read [observations](observations.md) first so you know what each entry measures before checking how the policy transforms it.

## From a detector to the first layer

Inside JunctionRL, the environment, the dataset recorder and the replay buffer keep observations in physical units. For new online training runs through `junctionrl train`, the runner attaches a fixed PyTorch feature extractor named `TrafficFeatures` from `src/junctionrl/experiments/features.py`, selected by the default setting `algorithm.inputs: traffic_v1`. Stable-Baselines3 serialises that extractor inside `model.zip`, so the target network, validation pass, resumed training, final evaluation and playback all process observations identically.

| Field | Input to the network | Reason |
| --- | --- | --- |
| Halted vehicles per lane or approach | `q / (5 + q)` | Gives fine resolution for small queues while preserving the ordering of long queues |
| Current and target stage at a generated junction | Separate one-hot vectors | Stage indices identify movement plans, so a larger index should carry no extra weight |
| Green age at a generated junction | Seconds divided by 45 | Matches the runner's 45 s maximum green limit |
| Remaining clearance at a generated junction | Fraction of configured clearance limit | Captures how much of the committed changeover remains before the next green |
| Corridor timing | Green, amber and all-red seconds divided by their respective limits | Normalises each signal timer against its own upper bound |
| Two-stage axis and remaining episode fraction | Unchanged | Both values already lie inside `[0, 1]` |

For queues of 0, 1, 5, 10 and 25 vehicles, `q / (5 + q)` outputs `0.000`, `0.167`, `0.500`, `0.667` and `0.833`. Hard clipping at five would collapse the last three readings to an identical value and blind the policy to queue growth above five vehicles. The half-scale of five is an engineering default tuned for modest lane or approach queues. If a detector aggregates many lanes on a heavy arterial, check whether larger queues crowd near `1.0`. The transformation uses no validation or evaluation statistics and carries no running averages across episodes.

## Follow a `protected_cross` vector through `traffic_v1`

At second 45 of the `protected_cross` example from the [first practical exercise](first-run.md), `duration_s` is 72, `amber_s` is 3 and `all_red_s` is 3, giving a maximum clearance of 6 seconds. Suppose five halted vehicles sit as one vehicle in the north through lane `iN_1` and four in the south through lane `iS_1` while stage 0 has been green for 21 seconds. The raw `JunctionEnv` observation contains 19 `float32` numbers. Its first 14 entries hold the clockwise lane counts, followed by `stage = 0`, `green_age_s = 21`, `clearance_left_s = 0`, `target_stage = 0` and remaining episode fraction `27 / 72 = 0.375`.

`TrafficFeatures(space, kind="junction")` expands those 19 entries into 33 network inputs because each of the eight stages receives its own one-hot slot in both the current-stage vector and the target-stage vector (`19 + 2 × (8 − 1) = 33`). You can verify the mapping without starting SUMO.

```python
import gymnasium as gym
import numpy as np
import torch
from junctionrl.experiments.features import TrafficFeatures

high = np.array([72 * 4] * 14 + [7, 72, 6, 7, 1], dtype=np.float32)
space = gym.spaces.Box(0, high)
extractor = TrafficFeatures(space, kind="junction")

raw = torch.tensor([[
    0, 1, 0, 0,  0, 0, 0,  0, 4, 0, 0,  0, 0, 0,
    0, 21, 0, 0, 27 / 72,
]], dtype=torch.float32)
encoded = extractor(raw)
print(tuple(raw.shape), "->", tuple(encoded.shape))
print("queues:", [round(v, 3) for v in encoded[0, :14].tolist()])
print("stage:", encoded[0, 14:22].tolist(), "target:", encoded[0, 24:32].tolist())
print("green, clearance, remaining:", [round(v, 3) for v in encoded[0, [22, 23, 32]].tolist()])
```

On the 14 lane counts, lane `iN_1` maps to `0.167` and lane `iS_1` maps to `0.444`. Indices 14 to 21 form `[1, 0, 0, 0, 0, 0, 0, 0]` for stage 0, index 22 holds `21 / 45 = 0.467`, index 23 holds `0.000`, indices 24 to 31 repeat the one-hot vector for target stage 0, and index 32 keeps `0.375`. If the controller requests stage 3 and the signal clock reaches second 48 during all-red with `clearance_left_s = 3`, indices 14 to 21 stay on outgoing stage 0, index 22 drops to `0.000`, index 23 rises to `3 / 6 = 0.500`, and indices 24 to 31 switch to `[0, 0, 0, 1, 0, 0, 0, 0]` for target stage 3. Keeping `stage` and `target_stage` separate tells the network both which movement is clearing and which movement is guaranteed green next.

Notice one subtle assumption in `TrafficFeatures`. For `kind="junction"`, `clock_scale` divides `green_age_s` by a fixed constant of `45.0` and divides `clearance_left_s` by `max(1.0, float(observation_space.high[-3]))`. That matches the runner's default `StageTiming(all_red_s=3, maximum_green_s=45)`. If you reuse `TrafficFeatures` on a custom `JunctionEnv` with a much longer `maximum_green_s`, green age inputs will exceed `1.0` without error.

## Compare layouts and offline learners

The same extractor handles all three environment kinds. On `single_cross`, the raw width of 6 stays 6 because only `x[:, :4]` receives `q / (5 + q)` while the binary stage and remaining fraction pass through unchanged. On a corridor with `count` junctions, the raw width of `12 × count + 1` also stays unchanged. Each 12-value junction block scales its eight incoming and downstream counts, preserves its binary stage, and divides green, amber and all-red seconds by `observation_space.high[9:12]` clamped to at least 1 (`[45, 3, 2]` under `TIMING` in `src/junctionrl/plans.py`). Pedestrian settings add no pedestrian counts to any of these three encodings.

`TrafficFeatures` checks finite observation bounds at construction time and checks matching current and target stage bounds for junctions, or groups of 12 with shared timing bounds for corridors. A custom environment that violates those bounds raises a `ValueError` immediately before silent NaN inputs can enter training.

## Reproduce an older input convention

New YAML configurations default to `traffic_v1`. When reproducing a pre-versioned recipe for a fresh experiment, request raw features explicitly.

```yaml
algorithm:
  name: ppo
  inputs: raw
```

Existing model files and resumed runs keep whichever extractor was stored in their checkpoint. A run manifest that predates input versioning resumes with `raw` automatically. Supplying a custom `features_extractor_class` or `features_extractor_kwargs` inside `policy_kwargs` requires `algorithm.inputs: raw`, otherwise `model_parameters` in `src/junctionrl/experiments/features.py` raises a `ValueError` to prevent overwriting your extractor silently. Standalone scripts using `SingleCrossEnv` directly, including `examples/train_sb3.py`, bypass the runner and feed raw observations to SB3 unless you pass `TrafficFeatures` manually.

Recorded rewards remain in the units chosen by the environment or the `interval_reward` wrapper, which can apply an explicit physical scale and time discount. The offline CPU learners in `junctionrl.batch_learning` fit their own per-feature mean and standard deviation (with a scale floor of `1.0` to protect constant lanes and rare flags) using training families only. Applying `traffic_v1` inside the recorded dataset and then running batch standardisation would distort the inputs twice. Keep dataset observations raw.

## Check a run before interpreting results

Open `manifest.json` inside your run directory and verify the resolved `algorithm.inputs` value. Print a few recorded transitions from the experience dataset to confirm lane order, active stage and target stage against the signal programme. Then run `junctionrl validate-checkpoints --run runs/trial` to compare checkpoints on identical validation arrivals. Remember that a smoother value loss can accompany worse junction delay. Consult [diagnostics](diagnostics.md) when reading optimiser scalars, and compare physical traffic metrics including completed trips, scheduled counts and unfinished journeys on independent evaluation seeds.

If you plan an ablation comparing `traffic_v1` with `raw` on `protected_cross`, hold traffic seeds, architecture depth, optimisation budget and discount horizon fixed. Changing stage encoding from two integers to two eight-element one-hot vectors widens the first layer from 19 to 33 inputs, so comparing the two presets alone cannot isolate the effect of queue scaling from the effect of stage encoding.

With the observation and its network representation clear, proceed to [choosing a learning method](methods.md) to match an algorithm to your control question on `protected_cross`.
