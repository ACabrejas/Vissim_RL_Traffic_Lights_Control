# What does a controller learn to value?

Four vehicles are waiting at a two-approach junction. Does it matter whether two wait on each approach or all four queue on one? Different reward functions give different answers to that question, and a learning controller adjusts its signal choices to earn the highest total score it can under the formula you select.

| Waiting vehicles on two approaches | `queue_sum` | `queue_squared` | `queue_with_incentive` |
| --- | ---: | ---: | ---: |
| 2 and 2 | −4 | −8 | −4 |
| 4 and 0 | −4 | −16 | +6 |

Under `queue_sum`, both outcomes score −4 because the linear penalty sees only the total of four halted vehicles. Under `queue_squared`, each approach queue is squared before summing, so concentrating all four vehicles onto one approach costs −16 compared with −8 for the balanced split. That curvature encourages the controller to balance queues across competing approaches. Under `queue_with_incentive`, each empty approach receives a default bonus of 10, turning a four-vehicle queue beside an empty lane into +6. Clearing one short lane can therefore look better than halving two longer queues, which matters whenever you evaluate starvation on the busier road.

Every reward in JunctionRL follows the same optimisation direction, with higher scores always preferred. The complete generated catalogue of all 66 base definitions and 16 named weight presets lives in the [reward reference](reward-reference.md), where each entry includes a runnable Python expression. Use this chapter to understand what those numbers mean before you compare controllers or change a configuration.

## Sign, units and aggregation

Three checks prevent most silent errors when comparing reward curves across experiments. The first check is sign. Penalty terms such as queues, waiting times, time losses, stops, switches, clearance seconds, pressure, occupancy and spillback are negated so that a score closer to zero represents better traffic performance. Benefit terms such as throughput, average speed, momentum and empty-approach bonuses remain positive. Difference terms such as `delta_queue`, `delta_wait_time` and `delta_time_lost` subtract the current reading from the previous one, so a falling queue or shorter wait yields a positive score. Check printed-equation variants carefully, because two legacy formulas from published papers keep unusual signs that this manual flags below.

The second check is units. Raw queue rewards inherit the units of whatever detector produced the readings. In the bundled SUMO environments, queues count halted vehicles, so `queue_sum` reports vehicles and `queue_squared` reports vehicles squared. A simulator that reported queue lengths in metres would turn the same two functions into metres and square metres. Any bonus added to a queue penalty must share the units of the linear term, and composite rewards that mix vehicles with seconds or pedestrians produce unitless scores that depend on the chosen weights.

The third check is aggregation across time. In the [first practical exercise](first-run.md), a nine-second decision in `JunctionEnv` logged five halted vehicles before the request, nine at the end and a reward of −55.0. That figure came from summing the halted count at every one-second simulation tick inside the decision, giving 55 vehicle-seconds of waiting negated to −55.0. Scoring only the final reading of nine would return −9.0 and lose the trajectory inside the interval. Record whether a reward is sampled once at the end of a decision or accumulated over every simulated second before comparing runs with different decision intervals.

## Score a single snapshot

Install the core package from the repository root with `python -m pip install -e .`. The snapshot functions in `junctionrl.rewards` rely solely on the Python standard library, so you can test formulas without launching a simulator.

```python
from junctionrl.rewards import queue_sum, queue_squared, queue_with_incentive, total_delay

queues = (4, 0)
assert queue_sum(queues) == -4
assert queue_squared(queues) == -16
assert queue_with_incentive(queues, bonus=2) == -2
assert total_delay(45.5) == -45.5
```

Pass one finite, nonnegative reading per approach at the decision boundary. Negative values, infinities and `NaN` raise a `ValueError`, catching broken detector streams before they corrupt training. In `queue_with_incentive`, the bonus applies only when an approach queue equals zero exactly. Passing a tiny positive residual such as `0.01` metres skips the bonus and applies the negative queue penalty instead.

`total_delay` accepts a single network-wide delay reading in vehicle-seconds and returns its negative. A missing reading (`None`) returns `0.0`, preserving the archived VISSIM convention for steps where the simulator returned no delay value. Always record the measurement window alongside delay scores, because a cumulative episode counter and a single-decision interval produce very different learning signals.

## Change the SUMO reward

Install the simulator extra with `python -m pip install -e ".[sumo]"`. Both `SingleCross` and its Gymnasium adapter `SingleCrossEnv` accept a `reward_fn` callable that receives the four post-decision approach queue counts `(N, E, S, W)` and returns a single float. The default callable is `queue_sum`.

```python
from junctionrl.sumo import Observation, SingleCross

def peak_cost(queues):
    return -float(sum(queues) + 2 * max(queues))

def request(obs):
    n, e, s, w = obs.queues
    peaks = (max(n, s), max(e, w))
    other = 1 - obs.stage
    return other if peaks[other] >= peaks[obs.stage] + 2 else obs.stage

assert request(Observation(queues=(2, 4, 2, 0), stage=0)) == 1
assert peak_cost((2, 4, 2, 0)) == -16
rewards = []
with SingleCross(seed=1001, duration=120, reward_fn=peak_cost) as env:
    obs = env.observe()
    while True:
        outcome = env.step(request(obs))
        obs = outcome.observation
        assert outcome.reward == peak_cost(obs.queues)
        rewards.append(outcome.reward)
        if outcome.done:
            break
assert min(rewards) < 0
print(len(rewards), sum(value < 0 for value in rewards))
```

The rule switches when the longest opposing queue exceeds the longest active queue by at least two vehicles. The reward counts each waiting vehicle once, then adds twice the length of the longest queue to the cost. These choices are independent. You can change the weight on the longest queue while keeping the rule fixed.

The first few decisions can all score zero on an empty road. The last assertion checks that the example actually encountered a queue. With SUMO 1.29.0 on Windows the two counts were 37 decisions and five negative rewards.

Notice the difference in sampling between the two SUMO interfaces. `SingleCross` evaluates `reward_fn` once at the end of each decision on the four approach totals. `JunctionEnv` evaluates `reward_fn` once every simulated second on the individual incoming lane counts and sums those readings across the `decision_s` seconds, clamping the final decision to the remaining episode duration. Passing `queue_sum` to `JunctionEnv` therefore produces the exact same value as the offline `queue_integral` score over the same decision.

To test a custom objective in Python, pass any callable taking the queue tuple, such as `def worst_queue(queues): return -max(queues)`, as `reward_fn`. A scalar delay function requires a separate delay reading, so it cannot be passed directly in place of a queue callable. In YAML experiment configurations, `environment.reward` accepts named catalogue rewards validated by `validate_online_reward`, which rejects `total_delay` because SUMO produces explicit readings on every tick. When comparing policies trained under different rewards, judge performance on shared traffic measurements such as mean queue, arrivals and completed trips, because reward scales differ across objectives.

The four snapshot formulas reproduce the `Queues`, `Queues_squared`, `Queues_with_incentive` and `Delay` options from the original signal controller.

## Score a saved decision record

The reward catalogue applies identical scoring code to live simulation decisions and saved JSON records. Each `RewardMeasurements` record carries schema `version` 1, the actual positive decision length in `duration_seconds`, the post-decision `queues` tuple and any additional simulator measurements collected during that window. Absent measurements are omitted from the JSON representation, while an observed zero is stored explicitly as zero so that missing sensors never impersonate empty roads.

```python
import json
from junctionrl.reward_catalog import RewardMeasurements, score_reward

measured = RewardMeasurements(
    duration_seconds=5, queues=(4, 0), previous_queues=(5, 2),
    queue_seconds=25, normalized_speed_sum=1.5, vehicle_count=3,
)
saved = json.loads(json.dumps(measured.to_dict()))
assert score_reward("delta_queue", saved) == 3
assert score_reward("queue_mean", saved) == -5
assert score_reward("average_speed", saved) == 0.5
```

Every catalogue entry in `REWARD_CATALOG[name]` documents its source paper, equation reference, required measurement fields and parameter bounds. Calling `validate_reward(name, available_fields, **parameters)` verifies those constraints against either a live simulator profile or a saved dataset before any scoring run starts. Most rewards raise a `ValueError` when a required measurement is absent, leaving `total_delay` as the sole entry that keeps its missing-reading fallback. Keep detector scope, time windows and parameters identical when comparing scores across runs. Rescoring a saved trajectory tells you how another objective judges those recorded decisions. Training a policy to optimise that new objective requires a separate experiment. For runnable expressions covering every catalogue entry, inspect the generated [reward reference](reward-reference.md).

## Published vehicle rewards

The table below summarises the single-mode vehicle objectives reproduced from the vehicle reward study and accompanying thesis.

| Catalogue names | Measurement and formula |
| --- | --- |
| `queue_length`, `queue_total_squared`, `delta_queue` | Negative sum of ending queues, negative square of that sum, and previous minus current sum. |
| `wait_time`, `delta_wait_time`, `wait_time_ad` | Negative vehicle-seconds stopped, previous minus current stopped seconds, and negative stopped seconds divided by estimated demand. |
| `time_lost`, `delta_time_lost`, `time_lost_ad` | Negative integrated fractional speed deficit, previous minus current deficit, and negative deficit divided by estimated demand. |
| `average_speed`, `average_speed_ad` | Mean of the ending per-vehicle ratios of observed speed to maximum allowed speed, optionally multiplied by estimated demand. |
| `throughput` | Count of vehicles that clear the junction during the decision. |

Because individual vehicles can travel on lanes with different speed limits, each speed ratio is computed per vehicle before summing into `normalized_speed_sum` alongside the monitored `vehicle_count`. An empty monitored area returns zero. Integrated time loss accumulates `max(0.0, 1 - speed / allowed)` across tracked vehicles at every one-second tick, so speeds above the allowed reference contribute zero loss and the stored aggregate is nonnegative. In `JunctionEnv` wrapped by `MeasuredEnv`, stopped waiting time counts vehicle-seconds where speed falls below 0.1 m/s, and demand-adjusted formulas divide or multiply by `demand`, which `MeasuredEnv` populates from the configured exogenous demand bin in vehicles per hour at the last second of the decision. Any custom offline record may use another consistent positive demand unit, provided you never mix units inside one comparison and never divide by zero.

For the difference rewards, the previous aggregate comes from the preceding decision window and starts at zero after an episode reset. The vehicle article defines delta time lost across adjacent action windows. The thesis typesets an unclear lower limit in equation (6.10), while its accompanying text likewise describes a change between consecutive actions. Read the full source notes in [Vehicle study, §5](https://arxiv.org/abs/2008.11634) and [Thesis, §6.5](https://wrap.warwick.ac.uk/id/eprint/156566/1/WRAP_Theses_Cabrejas-Egea_2020.pdf#page=162).

## Published vehicle and pedestrian rewards

The multimodal rewards extend the vehicle families with waiting pedestrian queues, pedestrian waiting time in person-seconds and pedestrian crossings completed during the decision.

| Catalogue names | Measurement and formula |
| --- | --- |
| `modal_queue_length`, `modal_queue_total_squared`, `modal_delta_queue` | Sum the rewards for each mode, calculating each mode's queue total, squared total or queue improvement separately. |
| `modal_queue_pln`, `modal_delta_queue_pln` | Printed equations scale the vehicle queue term alone for the first, and divide pedestrian queue improvement minus vehicle queue improvement by duration for the second. |
| `modal_wait_time`, `modal_delta_wait_time`, `modal_wait_time_ad` | Weighted vehicle and pedestrian stopped time, its improvement since the preceding decision, and its penalty divided by estimated demand. |
| `modal_delay`, `modal_delta_delay`, `modal_delay_ad` | Weighted vehicle time loss and pedestrian waiting. Delay starts from sensor entry. Demand adjustment uses the current action window. The thesis delta compares the current window against the prior loss of the surviving cohort since sensor entry. |
| `modal_average_speed_wait`, `modal_average_speed_occupancy`, `modal_average_speed_ad_wait`, `modal_average_speed_ad_occupancy` | Average normalised vehicle speed plus the pedestrian waiting or occupancy ratio capped at one. AD variants multiply by estimated demand. Supply `max_wait_seconds` or `max_pedestrians` to set the reference denominator. |
| `modal_throughput` | Weighted counts of vehicles and pedestrians clearing the junction during the decision. |

Every weighted modal family combines vehicle value `x` and pedestrian value `y` using `(1 − w) × x + w × y`, where `pedestrian_weight` supplies `w` and defaults to `0.5`. The eight weighted families also expose `_p80` and `_p95` presets in `REWARD_CATALOG` that shift the default weight to `0.8` and `0.95`, giving pedestrians stronger influence without editing parameters. Because vehicles and pedestrians represent different populations, the resulting weighted sum is a unitless score, and published results should always state the weight used.

Read the source equations carefully before selecting one of these names. The printed phase-length-normalised equations apply duration scaling inconsistently and flip the sign of vehicle improvement in `modal_delta_queue_pln`. Choose `modal_queue_pln_all_modes` or `modal_delta_queue_pln_all_modes` when both modes should be divided by duration with consistent improvement signs. In the delay family, `modal_delta_delay` follows the thesis cohort formula comparing current entry-loss increments against prior cumulative entry loss for vehicles still on the incoming lanes. Its companion `modal_delta_delay_action_windows` follows the article formula comparing adjacent action windows. In the speed family, the multimodal average-speed variants add the positive capped pedestrian term exactly as printed in both sources. Full derivations appear in [Multimodal study, §§IV.E and V and table I](https://arxiv.org/abs/2010.08819) and [Thesis, §7.5](https://wrap.warwick.ac.uk/id/eprint/156566/1/WRAP_Theses_Cabrejas-Egea_2020.pdf#page=185).

## Further objectives and composites

Beyond the published single-mode and multimodal suites, the catalogue includes objectives for queue distribution, temporal exposure, signal switching, downstream congestion and weighted traveller classes.

| Objective | Catalogue names and measurements |
| --- | --- |
| Queue distribution | `max_queue`, `queue_imbalance` and `queue_variance` penalise the maximum, range or population variance of ending queues. `queue_pln` and `delta_queue_pln` divide the ending queue penalty or queue improvement by decision length. |
| Exposure over time | `queue_integral`, `queue_squared_integral` and `queue_total_squared_integral` penalise the integral of the total queue, the sum of squared queues, and the square of the total queue, respectively. `queue_mean` divides the queue integral by elapsed seconds. `queue_integral_with_incentive` adds the chosen bonus for each approach-second or lane-second at zero queue. |
| Vehicle and pedestrian waits | `max_wait`, `wait_variance`, `pedestrian_max_wait` and `pedestrian_delay` require measured individual wait summaries or aggregate pedestrian delay. |
| Network congestion | `pressure` penalises the absolute net queue difference. `movement_pressure` sums absolute differences over aligned movements. `network_pressure` takes the sum of absolute junction pressures. `downstream_occupancy` penalises summed occupancy fractions between zero and one. `spillback` uses total downstream lane-seconds at or beyond storage capacity. |
| Stops and signal timing | `stop_count` uses newly observed stops during the decision. `switch_penalty` and `queue_with_switch_penalty` charge for actual stage changes. `clearance_penalty` charges per second spent in intergreen. |
| People and vehicle classes | `person_delay` and `person_throughput` use observed person counts. `class_weighted_delay` and `class_weighted_throughput` score sums weighted at measurement time. Record the class weights alongside the run so those totals remain interpretable. |

Check measurement availability before committing to an experiment. `MeasuredEnv` supplies `network_pressure`, `downstream_occupancy` (the fraction of each outgoing lane occupied by vehicles, capped at 1.0) and `spillback_seconds`, alongside the vehicle, signal-timing and optional pedestrian aggregates. It omits `downstream_queues`, `fairness_deviation_abs`, `person_delay_seconds`, `person_throughput`, `class_weighted_delay_seconds` and `class_weighted_throughput`, so `pressure`, `movement_pressure`, `throughput_fairness`, person-based rewards and class-weighted rewards require an external producer or offline record supplying those fields. When using `movement_pressure` offline, `queues` and `downstream_queues` must have identical lengths in matching movement order, enforced with strict zipping.

Composite objectives combine any list of named rewards against the same decision record. Each tuple supplies a reward name, a nonnegative weight and a parameter mapping. With the `saved` record from earlier, `queue_mean` equals −5.0 and `average_speed` equals 0.5, so weighting them by 1 and 2 yields −4.0.

```python
from junctionrl.reward_catalog import score_composite

score = score_composite(saved, [
    ("queue_mean", 1, {}),
    ("average_speed", 2, {}),
])
assert score == -4
```

Keep component weights nonnegative and save them with your experiment configuration. Negative weights invert a reward's optimisation direction silently and make diagnostic curves hard to interpret later.

## Fairness and momentum

Aggregate queue penalties can leave one low-volume side street waiting for minutes while keeping the mean low. Two formulations in [Raeis and Leon-Garcia, equations 4, 9 and 10](https://arxiv.org/pdf/2107.10146#page=4) address unequal service directly. `delay_fairness` scores the vehicles stopped at the sampling instant using `−Q − alpha × (2 × A − Q)`, where `Q` is the stopped vehicle count and `A` (`stopped_age_sum_s`) sums each vehicle's consecutive stopped age in seconds, starting at age one during the first stopped second. Setting `Q = 4`, `A = 20` and `alpha = 1.0` returns −40. Setting `alpha = 0` recovers the linear queue penalty of −4. Because `MeasuredEnv` snapshots the final second of the decision, the paper's exact cumulative waiting-time interpretation applies when you score every second. The companion reward `throughput_fairness` scores `−Q − beta × abs(delta)`, requiring an externally supplied `fairness_deviation_abs` tracking the cumulative imbalance between two competing streams during simultaneous demand. That choice depends on a defined pair of flows and target shares, so the generic SUMO collector leaves it to the researcher.

A third objective from [Mundane, Manoharan and Singh, equation 2](https://arxiv.org/pdf/2605.29693#page=2) rewards moving vehicle flow directly. `mean_momentum` divides `momentum_kg_m_s` (the sum of mass times speed over monitored incoming-lane vehicles) by `vehicle_count`, returning kg m/s. SUMO supplies vehicle mass in kilograms and speed in m/s, so a heavier vehicle contributes more momentum than a passenger car moving at the same speed. Its sibling `unit_mass_speed` assigns unit mass and returns mean physical speed in m/s. Both functions return zero when the monitored area contains no vehicles, and neither measures tailpipe emissions directly. When recording training runs, the research profile retains these aggregate momentum and stopped-age totals while discarding individual vehicle speeds and identities at the end of each episode.

From here, browse all 82 executable examples in the generated [reward reference](reward-reference.md), configure `environment.reward` and `environment.reward_parameters` using the [training configuration guide](experiments-runner.md), or inspect and rescore recorded runs with [offline evaluation](offline.md).
