# Reconstruct and branch a SUMO junction

Offline analysis in [the previous chapter](offline.md) can rescore a recorded trajectory under a new reward equation, yet it can never show how queues would have evolved under a different signal choice. Testing a counterfactual action requires restoring the simulation immediately before a decision and advancing forward again. This chapter verifies deterministic action replay across the five generated junctions within the supported Windows configuration, contrasts replay against SUMO's native state-save commands, shows how to estimate prefix replay cost and exports counterfactual branches with lineage metadata that preserves split isolation.

## Run the reconstruction benchmark

Install the simulation extras and execute the packaged comparison script from a source checkout on Windows with in-process libsumo 1.29.0.

```sh
python -m pip install -e ".[gymnasium]"
python examples/check_reconstruction.py
```

The script prints one JSON record per run on the eight-stage `protected_cross` layout using the built-in `near_saturation` demand profile and the default timing clock. The fixed run lasts 91 seconds with traffic seed 7 and places a checkpoint at second 45 (decision index 15). The random run lasts 361 seconds with traffic seed 733, action RNG seed 49 and a checkpoint at second 201 (decision index 67). In the recorded run on Windows, the random episode reached a peak queue of 81 vehicles, up to 33 vehicles waiting for insertion and 55 observed same-edge lane changes. That lane-change count compares lane IDs on consecutive seconds, so two quick lane changes inside one second go uncounted.

Each episode begins from the same seeded demand generator, cached network XML and simulator options. The traffic seed fixes scheduled departure times and turning movements, yet after a branch diverges, actual insertion times can shift whenever queues back up to the network entry edge.

## Check Windows restrictions and the five generated junctions

Before running replay or branching code, query `replay_capabilities()` without starting SUMO.

```python
from junctionrl.reconstruction import replay_capabilities

print(replay_capabilities())
```

Verified replay requires Windows (`os.name == "nt"`), the in-process `libsumo` backend (`RL_TSC_BACKEND` unset or set to `"libsumo"`) and installed `libsumo` version `1.29.0`. Outside that combination, opening a replay session raises a `RuntimeError`.

The module accepts all five generated junction layouts in `junctionrl.junctions.JUNCTIONS`. Those five layouts are `urban_t`, `arterial_cross`, `protected_cross`, `skewed_arterial` and `five_leg`. Short verification checks covered all five layouts for 55 simulated seconds with a 9-second decision interval, including a final 1-second partial hold after the sixth decision. The longer 3-second tests described in the measured table below ran on `protected_cross`. Every verified configuration uses cars only (`cars_only=True`), no pedestrian service, unmodified stage sets, no interventions, the default clock (`minimum_green_s=6`, `amber_s=3`, `all_red_s=3`, `maximum_green_s=45`) and the `queue_integral` (or `queue_sum`) reward. Other demand profiles, operating systems, simulator versions and decision intervals require their own verification run before you rely on them.

To check an existing dataset episode before branching it, call `qualify_recording(dataset, episode_id)`. Qualification first inspects the manifest metadata to confirm Windows libsumo 1.29.0, cars only, zero pedestrians, default timing, unmodified stages, no interventions and a complete non-truncated source episode whose demand rates match the current profile. It then replays the stored action sequence from reset to check agreement with every recorded observation, decision timestamp, executed signal string, reward and optional `queue_trace`. Finally, it opens a fresh simulator and replays the entire episode a second time, verifying every microscopic frame against the first reconstruction. Because stored datasets keep only partial decision-boundary observations, qualification proves compatibility with saved evidence and repeatability of the new replay. Hidden simulator state beyond what was written to disk remains outside what a dataset check can confirm.

To verify a layout interactively in Python, construct a `ReplayConfig` for one of the five scenarios and run `record_episode` followed by `check_reconstruction`. The CLI branching workflow for a dataset episode is documented in [branch from a recorded episode](runner-reference.md#branch-from-a-recorded-episode). When many stage requests collapse to the same signal behaviour over the first hold, `distinct_requests(source, index)` from `junctionrl.counterfactual` returns one representative action per distinct clock and signal trace so you avoid duplicating identical branches.

## Replay and native SUMO restores

`record_episode(config, actions, label="source")` captures an immutable `Episode` containing the action requests, decision times and one `Second` frame per simulated second. Each `Second` stores `time_s`, `signal`, `clock` (`stage`, `target_stage`, `green_age_s` and `clearance_left_s`), `queues`, `observation`, `reward`, a tuple of `Vehicle` records (ID, road, lane, route, route index, lane position, lateral position, speed, waiting time, accumulated waiting time and time loss), `departed`, `arrived`, `pending` insertions and cumulative `history` (`queue_seconds`, `teleports` and `collisions`). Second zero carries the initial observation and a reward of zero. The `actions` argument accepts an integer sequence, a callable mapping an observation tuple to an integer stage, or the built-in strings `"fixed"` and `"queue"`.

Use `save_recipe(source, path)` to write a compact JSON recipe storing configuration, requests, input hashes and the trajectory identity without retaining individual vehicle frames. Version 1 recipes omit `scenario` and `decision_s` for the original `protected_cross` 3-second configuration, while version 2 records both fields explicitly for any other layout or decision interval. Calling `load_recipe(path)` runs the sequence in a fresh session and aborts if `simulator`, `network_sha256`, `routes_sha256` or the full-trace SHA-256 `id` disagrees with the saved recipe.

`check_reconstruction(source, decision_index)` evaluates four ways of restoring the simulator at a decision boundary. `action_replay` resets SUMO, feeds the recorded request prefix and checks every frame through the checkpoint before continuing. The three native methods build the checkpoint from that verified prefix, keep the Python clock and history counters in memory and save a gzip snapshot with `simulation.saveState`. `native_default` calls `simulation.loadState` with default options, `native_rng_precision_16` enables `--save-state.rng true` and `--save-state.precision 16`, and `native_rng_precision_16_full_reload` reloads the high-precision snapshot with `--begin` and the original generated route file containing explicit vehicles.

Each native test captures the loaded SUMO state before reissuing the external controller's last online signal command and refreshing queue subscriptions, then continues with the remaining recorded requests. Full reload emits SUMO's warning that it ignored the saved `online` traffic light program. Official documentation notes that saving RNG state is optional and platform-dependent, precision is configurable, and saved states omit upcoming departures, internal lane-change model state and internal state used by some car-following models. Quick loads can miss vehicles from incrementally loaded route files or flows, whereas explicit vehicles loaded via non-incremental files preserve those inputs. Consult [SUMO save and load](https://sumo.dlr.de/docs/Simulation/SaveAndLoad.html) and [TraCI simulation state](https://sumo.dlr.de/docs/TraCI/Change_Simulation_State.html) for the simulator's full contract.

## Interpret the measured restoration results

Action replay matched every recorded field at both checkpoints and across both continuations. The table counts continuation seconds with at least one exact mismatch in each field group. Vehicle state checks accumulated waiting and time loss alongside positions, lanes and speeds, so even tiny numerical drift registers as a mismatch.

| Run and restore method | Vehicle state | Queue and observation | Reward | Source departure IDs missing / extra |
| --- | ---: | ---: | ---: | ---: |
| Fixed, replay | 0 / 46 | 0 / 46 | 0 / 46 | 0 / 0 |
| Fixed, quick default | 46 / 46 | 30 / 46 | 30 / 46 | 0 / 4 |
| Fixed, quick RNG and precision 16 | 46 / 46 | 40 / 46 | 38 / 46 | 0 / 4 |
| Fixed, full reload | 16 / 46 | 0 / 46 | 0 / 46 | 0 / 0 |
| Random, replay | 0 / 160 | 0 / 160 | 0 / 160 | 0 / 0 |
| Random, quick default | 160 / 160 | 87 / 160 | 76 / 160 | 0 / 0 |
| Random, quick RNG and precision 16 | 160 / 160 | 159 / 160 | 142 / 160 | 1 / 1 |
| Random, full reload | 156 / 160 | 109 / 160 | 95 / 160 | 0 / 0 |

Departure counts compare vehicle IDs that entered during the continuation window, where insertion delays can shift vehicles across seconds or beyond the horizon. At the fixed checkpoint, the largest same-lane position error dropped from roughly 0.005 m under default precision to zero with 16 decimal places. On the longer random episode, full reload kept every reference departure ID while lanes, positions and speeds subsequently diverged. Those measurements document where the traces separated without attributing exact shares to individual simulator models or omitted fields.

In one local measurement run on Windows, restoring the fixed checkpoint took 45 ms by replay, 14 to 17 ms by quick load and 35 ms by full reload. On the random episode, restoring took 149 ms by replay, 16 to 17 ms by quick load and 47 ms by full reload. Restore timings include trace capture, and replay includes full prefix verification. Native gzip checkpoints occupied 4.7 to 7.3 kB for the fixed case and 8.2 to 13.0 kB for the random case, whereas the compact JSON replay configuration, provenance, request prefix and per-frame hashes occupied 3.5 kB and 14.0 kB (excluding the full in-memory trace used to diagnose mismatches). Exact save, restore and continuation timings are reported separately by `examples/check_reconstruction.py`.

## Estimate replay and branching cost

Because `action_replay` starts every branch from time zero and verifies each prefix frame, cost grows linearly with both the fork timestamp and the number of tested alternatives. Local measurements recorded in [docs/results/collection-costs.json](results/collection-costs.json) and summarised in [resource planning](performance.md) quantify a single 91-second fixed-control fixture on Windows with libsumo 1.29.0. Across three trials, recording the in-memory reference took a median 0.134 s (range 0.127 to 0.241 s), replaying the 54-second prefix and comparing one 29-second alternative took a median 0.161 s (range 0.154 to 0.196 s), and writing the resulting 10 transitions took a median 0.095 s (range 0.090 to 0.115 s) while consuming 1,506 bytes including the dataset manifest.

Scale that calculation before launching a batch of forks. Testing eight distinct alternatives at second 600 with a 30-second continuation replays 630 simulated seconds per alternative, totalling 5,040 simulated seconds for the branches alone before counting the initial recording and dataset writes. Using `distinct_requests(source, index)` removes requests forced into identical clock and signal paths during minimum green or clearance, directly cutting wasted replays. A single `libsumo` process allows one active simulation at a time, so branches execute sequentially inside each process.

## Run counterfactual requests and preserve families

The example below records a fixed episode on `protected_cross`, selects one switch-eligible decision with at least five queued vehicles, compares the original request against its neighbour and groups identical continuations.

```python
from junctionrl.counterfactual import compare_requests, equivalent_requests, sample_decisions
from junctionrl.reconstruction import ReplayConfig, record_episode

source = record_episode(ReplayConfig(seed=7, duration_s=91), "fixed")
indices = sample_decisions(
    source, count=1, seed=313, horizon_s=29,
    minimum_queue=5, require_switch_opportunity=True,
)
index = indices[0]
original = source.actions[index]
branches = compare_requests(
    source, index, (original, (original + 1) % 8), horizon_s=29,
)

for branch in branches:
    print(branch.start_s, branch.end_s, branch.action, branch.reward_delta)
print(equivalent_requests(branches))
```

Each branch forks immediately before the chosen decision inside a fresh simulator instance, checks the source episode identity and input hashes, and verifies every prefix frame up to the fork. Any mismatch aborts the branch immediately. Legal requests on `protected_cross` run from 0 through 7, and the signal clock still enforces minimum green, maximum green, amber and all-red timing. A different stage index can produce no immediate difference during minimum green or clearance, or emit the same amber while committing a different target stage. `Branch` records whether either `signal` or `clock` differed during the first decision, and `equivalent_requests` clusters actions whose full measured continuations matched exactly.

By default, every alternative receives the original recorded requests at all subsequent decision boundaries. Supplying `continuation_policy` applies a frozen, deterministic callable mapping observation tuples to stage requests after the fork. In that mode the reference rollout uses the original request at the fork followed by the same callable, supplying each trajectory with its own observations. Keep the policy weights fixed and inference deterministic so differences reflect the first decision alone.

Both trajectories span the exact same absolute simulated seconds, including a final partial decision when the horizon stops inside a hold. `reward_delta` equals the alternative reward minus the matched reference reward, so a positive delta indicates fewer accumulated queued vehicle-seconds. The `Episode` returned by `record_episode` is immutable and safe to reuse across many branches.

Export the verified recipe alongside the source trajectory and its alternatives inside one [dataset](collection.md).

```python
from pathlib import Path
from junctionrl.reconstruction import save_recipe, load_recipe
from junctionrl.counterfactual import write_source, write_branch
from junctionrl.dataset import DatasetWriter

save_recipe(source, Path("runs/decision.json"))
verified = load_recipe(Path("runs/decision.json"))
writer = DatasetWriter("runs/alternatives", {"scenario": "protected_cross"})
write_source(writer, verified)
for branch in branches:
    write_branch(writer, verified, branch)
```

`write_source` stores the reference episode with `family=source.id`, and `write_branch` marks each continuation with `family=source.id`, `parent=source.id` and a `branch` dictionary capturing the fork index, start time, end time, state hash and chosen action. Any branch ending before the source episode horizon is marked `truncated`. Always keep the exact software revision next to the JSON recipe, because a fresh `load_recipe` call regenerates vehicle frames in memory and rejects any single-frame difference. When you bring `runs/alternatives` into [offline analysis](offline.md), `OfflineData.split()` automatically keeps the source episode and all of its counterfactual branches in one partition, preventing leakage across training, validation and evaluation.
