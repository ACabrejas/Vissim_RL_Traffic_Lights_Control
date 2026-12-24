# Train a centralised PPO controller on the corridor

In the [signal plans guide](signal-plans.md), five fixed and rule-based plans controlled one to three junctions along the same arterial family. This chapter swaps those rules for a single centralised Proximal Policy Optimisation (PPO) agent using Stable-Baselines3. The goal of this short exercise is to confirm that training, checkpoint saving and exact replay against the five plans all agree on held-out traffic seeds.

## Train, save and replay a checkpoint

Install the optional Stable-Baselines3 dependencies with `python -m pip install -e ".[sb3]"`. Run the commands from the repository root so `examples/train_corridor.py` resolves directly. On Windows, SUMO runs inside the Python process through `libsumo` by default. Load model archives only from trusted local sources, because Stable-Baselines3 checkpoint archives can execute code when loaded.

```sh
python -m pip install -e ".[sb3]"
python examples/train_corridor.py --scenario pair --demand arterial --duration 600 --steps 2048 --eval-seed 1001 --eval-seed 1002 --save-model corridor-ppo.zip
junctionrl-corridor --scenario pair --demand arterial --seconds 600 --seeds 1001 1002 --model corridor-ppo.zip --output replay.json
```

The second command runs the [five rule-based plans](signal-plans.md) alongside your saved policy and appends two `ppo` entries to `replay.json`. Open `replay.json` and match the `metrics` dictionary of each `ppo` row against the corresponding `traffic_metrics` entry in the training script's `evaluations` output for seeds 1001 and 1002. They should match exactly. Any change to the scenario, junction spacing, demand profile or episode duration breaks exact replay because the traffic schedule or observation changes. To inspect the learning curve beside paired queue differences later, redirect the training script's standard output into a JSON file and pass it to [the plotting helpers](sumo-corridor.md#plot-the-same-traffic-seeds).

## Match the corridor exercise and reward scope

The training script accepts the same four layouts as the command-line runner, ordered north to south. You can pass `--spacing` in metres on multi-signal corridors to test the `short_pair` spillback regime or a tighter `arterial3`. Supplying `--spacing` with `tee` raises an error because a single junction has no inter-signal distance.

By default, `--reward network` sums halted vehicles across every junction's incoming lanes. Switching to `--reward local --focus-junction 1` restricts the reward on `pair` to the south junction's incoming queues only. Notice an important experimental separation. Even under the local reward objective, the policy stays centralised, reading the full corridor observation and issuing a joint stage request for every junction. Comparing `local` against `network` on the same seeds tests whether rewarding only the downstream signal shifts queues upstream onto junction 0.

## Read the observation, action and reward clock

At each decision, one policy receives a flat observation vector containing 12 values per junction in north-to-south order, followed by one trailing value giving the fraction of the episode remaining. Each junction block lists four incoming halted counts in north, east, south, west order, then four outgoing halted counts in the same compass order, followed by `stage`, `green_seconds`, `amber_left` and `all_red_left`. Stage 0 serves north–south approaches and stage 1 serves east–west approaches.

| Scenario | Junctions | Observation length | Joint action shape |
| --- | ---: | ---: | --- |
| `tee` | 1 | 13 | 1 binary stage request |
| `pair` | 2 | 25 | 2 binary stage requests |
| `short_pair` | 2 | 25 | 2 binary stage requests |
| `arterial3` | 3 | 37 | 3 binary stage requests |

The joint action (`MultiDiscrete([2] * count)`) sends one stage request (`0` or `1`) per junction. The environment holds that request for 3 simulated seconds (`DECISION_INTERVAL_S = 3`), shortening only the final step if the episode horizon ends mid-interval. Underneath the 3-second hold, each junction's `SignalBank` runs at one-second resolution with a 6-second minimum green, a 45-second maximum green, 3 seconds of amber and 2 seconds of all-red. Just as in [foundations](foundations.md), a request arriving during amber or inside a minimum green waits until the timing rules permit the change.

After each simulated second in the hold, the environment sums the halted vehicles on the selected incoming approaches and negates the total. Work through one 3-second hold on `pair` under `network` reward. Suppose the total halted vehicles across all eight incoming lanes measure 5, 6 and 7 at the ends of the three consecutive seconds. The reward returned for that decision equals `-18.0`, measured in negative halted-vehicle-seconds. Summing across an episode gives the episode return in negative halted-vehicle-seconds. Remember the physical boundary behind that count. Only vehicles travelling below 0.1 m/s count as halted, so creeping cars lose time without changing the step reward directly.

## Understand rollout rounding and traffic seeds

The script trains PPO on CPU with `n_steps = 128` decisions per rollout and minibatches of `32`, taken from `src/junctionrl/experiments/algorithms.py`. Stable-Baselines3 rounds `--steps` upward to finish a complete rollout. Check the arithmetic on the 600-second example above. One 600-second episode holds `600 / 3 = 200` decisions. Requesting `--steps 2048` runs exactly 16 rollouts of 128 decisions, completing 10 full episodes and stopping 48 decisions into the eleventh. Requesting `--steps 1000` rounds up to 1024 decisions to complete the eighth rollout.

The `--train-seed` option seeds both the PPO learner and the environment's training traffic generator, accepting an unsigned 32-bit integer below `2**32`. Each `--eval-seed` specifies a unique held-out SUMO seed between `0` and `2147483647`, defaulting to `1001` when omitted. The training environment automatically skips every listed evaluation seed so training traffic stays disjoint from evaluation traffic. During evaluation, the script opens a fresh simulation for each held-out seed and calls the policy deterministically.

## Interpret the JSON report

Standard output contains a single JSON document. The arrays `training_returns` and `training_episode_lengths` record only completed training episodes, with lengths measured in 3-second decisions. The `evaluations` list records `sumo_seed`, `evaluation_seconds`, `episode_return` and `traffic_metrics` for each held-out seed.

Two mistakes distort comparisons if you read the JSON hastily. First, compare `training_returns` only across runs that share the same reward scope and duration. A `local` return sums one junction while a `network` return sums every junction, so raw returns cannot rank them directly. Second, read `mean_arrival_travel_time_s` alongside `scheduled`, `inserted` and `arrived`. Subtract `inserted` from `scheduled` to find how many vehicles remained delayed outside the entry boundary, and inspect `mean_queue_vehicles`, `mean_side_queue_vehicles`, `stops` and `blocked_internal_link_seconds` across identical seeds for every controller. Short runs verify the pipeline. For a study that makes claims about learned signal performance across seeds and baselines, follow the [RL reporting requirements](agents.md#report-learned-controller-performance).
