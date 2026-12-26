# Reward reference

Use this catalogue to check how a reward scores one completed signal decision. Each of the 66 base definitions and 16 weight presets has a worked example with the measurements, parameters and resulting score.

**Check the aggregation.** The catalogue scorer for `queue_sum` uses the supplied queue snapshot. Native `queue_sum` in the junction training example scores every second and sums the scores over the decision. For queue totals 2, 3 and 4 in successive seconds, native accumulation gives −9 vehicle-seconds. Scoring only the last snapshot gives −4 vehicles. The separate `queue_pln` catalogue reward divides the negative final queue by the duration, giving −4/3 vehicles per second.

**Check the direction of the incentive.** A controller tries to maximise its return. In all four `modal_average_speed_*` formulas, pedestrian waiting time or queue size adds to the score. At a fixed vehicle speed ratio and fixed positive demand, longer waits or larger queues earn more reward until the pedestrian term reaches its cap. For example, with `max_wait_seconds=10`, increasing pedestrian waiting from 2 to 6 person-seconds raises `modal_average_speed_wait` by 0.4. Check pedestrian outcomes separately when comparing controllers.

## Notation and timing

- **Queues.** The vector q gives the final halted counts for each monitored lane or approach. Q is their sum, P is the total pedestrian queue and d gives the downstream vehicle counts. T is the decision duration in seconds. SUMO samples each queue once per second for the integrals.
- **Interval totals.** W counts stopped vehicle-seconds and H counts waiting pedestrian-seconds. L sums fractional speed loss across vehicles and seconds. A vehicle travelling at half its allowed speed for one second contributes 0.5 seconds to L.
- **Changes between decisions.** Δ means the previous value minus the current value. SUMO starts previous readings at zero after a reset.
- **Loss since entry.** E sums the loss accumulated since entry by vehicles still on the monitored approaches at the end of the decision. E_previous includes only the earlier loss of vehicles that stayed on the same monitored road throughout the decision. SUMO drops a vehicle's earlier loss when it leaves or changes roads. New arrivals contribute to E alone.
- **Speed and flow.** N counts vehicles present at the end of the decision. S is the mean of their individual speed ratios relative to allowed speed. When N is zero the speed and momentum means are zero. F counts departures during the decision. D is the configured vehicle demand in vehicles per hour for the final second. Formulas that divide by D require positive demand.
- **Weights.** M(x, y) = (1 − w)x + wy combines the vehicle value x and the pedestrian value y. The parameter `pedestrian_weight` sets w. The `_p80` and `_p95` presets set its default to 0.8 and 0.95. Record the weights when reporting a combined score.
- **Variance.** Divide the sum of squared deviations from the mean by the number of observations.

## Use a worked example

After installing the core package, run this import once and then copy any example into the same Python session.

```python
from junctionrl.reward_catalog import score_reward
```

The examples use synthetic records. Each record includes `version`, `duration_seconds` and `queues`. The inputs listed for each formula identify the fields it uses, including any of those common fields. The comment after each call gives the expected score rounded to six significant figures.

For online training, the SUMO eligibility line tells you whether the built-in recorder can supply the measurements and whether pedestrians must be enabled. Set `environment.reward` to the reward name, such as `queue_integral`, and put any parameters in `environment.reward_parameters`. See [reward selection](rewards.md) for the sampling conventions of the native queue rewards.

For offline scoring, choose the indicated collection profile before recording a run. A minimal dataset omits many of these fields. Check `OfflineData.available_rewards()` before relabelling. Entries marked **External measurements** need fields from a custom producer.

## delay_fairness

**−Q − alpha × (2A − Q)** · weighted count

A sums the current uninterrupted stop durations of all halted vehicles. Increasing alpha gives longer stops more weight.

- Inputs — `queues`, `stopped_age_sum_s`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — alpha (default 1.0, nonnegative).
- Source — Raeis and Leon-Garcia (2021), arXiv:2107.10146, (4), stopped vehicles at the sampling instant.

```python
score_reward('delay_fairness', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'stopped_age_sum_s': 20}, alpha=1.0)  # -40
```

## throughput_fairness

**−Q − beta × B** · weighted count

B is the absolute value of the running service imbalance. Record its initial value and how you update it after each decision.

- Inputs — `fairness_deviation_abs`, `queues`.
- SUMO eligibility — External measurements. Supply the measurements from a custom producer.
- Parameters — beta (default 1.0, nonnegative).
- Source — Raeis and Leon-Garcia (2021), arXiv:2107.10146, (10), supply the running imbalance from (9).

```python
score_reward('throughput_fairness', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'fairness_deviation_abs': 1}, beta=1.0)  # -5
```

## mean_momentum

**Σ mass × speed / N** · kg m/s

At the same speed, a vehicle with twice the mass contributes twice as much to the sum.

- Inputs — `momentum_kg_m_s`, `vehicle_count`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Mundane, Manoharan and Singh (2026), arXiv:2605.29693, (2), class masses in kg.

```python
score_reward('mean_momentum', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'momentum_kg_m_s': 30000, 'vehicle_count': 6})  # 5000
```

## unit_mass_speed

**Σ speed / N** · m/s

This mean uses speed in metres per second, so vehicles on faster roads can contribute more.

- Inputs — `speed_sum`, `vehicle_count`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Mundane, Manoharan and Singh (2026), arXiv:2605.29693, (2), unit mass.

```python
score_reward('unit_mass_speed', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'speed_sum': 20, 'vehicle_count': 6})  # 3.33333
```

## queue_sum

**−Q** · vehicles

One additional halted vehicle costs one unit regardless of lane.

- Inputs — `queues`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Archived VISSIM controller, Negative sum of approach queues.

```python
score_reward('queue_sum', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1]})  # -4
```

## queue_squared

**−Σ qᵢ²** · vehicles²

Concentration in a single lane costs more at the same total queue.

- Inputs — `queues`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Archived VISSIM controller, Negative sum of squared approach queues.

```python
score_reward('queue_squared', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1]})  # -10
```

## queue_with_incentive

**−Q + bonus × empty queues** · score

With queues of 4 and 0, the empty approach earns 10 and the four waiting vehicles cost 4. The score is +6.

- Inputs — `queues`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — bonus (default 10.0, nonnegative).
- Source — Archived VISSIM controller, Negative queues plus bonus per empty approach.

```python
score_reward('queue_with_incentive', {'version': 1, 'duration_seconds': 3, 'queues': [4, 0]}, bonus=10.0)  # 6
```

## total_delay

**−native delay** · native units

The legacy helper maps a missing value to zero. Require a real delay field when relabelling.

- Inputs — `delay`.
- SUMO eligibility — External measurements. Supply the measurements from a custom producer.
- Parameters — none.
- Source — Archived VISSIM controller, Negative native delay with missing readings scoring zero.

```python
score_reward('total_delay', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'delay': 1})  # -1
```

## queue_length

**−Q** · vehicles

This formula gives the same score as `queue_sum` when both use the final queue reading.

- Inputs — `queues`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (3), thesis (6.3).

```python
score_reward('queue_length', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1]})  # -4
```

## queue_total_squared

**−Q²** · vehicles²

Two different lane allocations with the same total cost the same.

- Inputs — `queues`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (4), thesis (6.4).

```python
score_reward('queue_total_squared', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1]})  # -16
```

## delta_queue

**ΔQ** · vehicles

Rewards net queue reduction. A growing queue can give a negative score despite many departures.

- Inputs — `previous_queues`, `queues`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (5), thesis (6.5).

```python
score_reward('delta_queue', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'previous_queues': [4, 2]})  # 2
```

## wait_time

**−W** · vehicle s

Count stopped vehicle-seconds during this interval. Longer intervals accumulate more.

- Inputs — `wait_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (6), thesis (6.6).

```python
score_reward('wait_time', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'wait_seconds': 12})  # -12
```

## delta_wait_time

**ΔW** · vehicle s

Compare adjacent sums. Changes of interval length affect the result.

- Inputs — `previous_wait_seconds`, `wait_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (7), thesis (6.7).

```python
score_reward('delta_wait_time', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'previous_wait_seconds': 15, 'wait_seconds': 12})  # 3
```

## wait_time_ad

**−W / D** · vehicle s per demand unit

High demand reduces the magnitude of a given wait. D must exceed zero.

- Inputs — `demand`, `wait_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (8), thesis (6.8).

```python
score_reward('wait_time_ad', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'demand': 600, 'wait_seconds': 12})  # -0.02
```

## time_lost

**−L** · vehicle s

Charges fractional speed loss across the interval, including slow moving traffic.

- Inputs — `time_loss_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (9), thesis (6.9).

```python
score_reward('time_lost', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'time_loss_seconds': 13})  # -13
```

## delta_time_lost

**ΔL** · vehicle s

Rewards reductions between action windows.

- Inputs — `previous_time_loss_seconds`, `time_loss_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (10), thesis (6.10).

```python
score_reward('delta_time_lost', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'previous_time_loss_seconds': 14, 'time_loss_seconds': 13})  # 1
```

## time_lost_ad

**−L / D** · vehicle s per demand unit

Normalises loss by positive demand in the final demand bin.

- Inputs — `demand`, `time_loss_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (11), thesis (6.11).

```python
score_reward('time_lost_ad', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'demand': 600, 'time_loss_seconds': 13})  # -0.0216667
```

## average_speed

**S** · ratio

Averages speed relative to each vehicle's allowed speed. Empty samples score zero.

- Inputs — `normalized_speed_sum`, `vehicle_count`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (12), thesis (6.12).

```python
score_reward('average_speed', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'normalized_speed_sum': 2, 'vehicle_count': 6})  # 0.333333
```

## average_speed_ad

**S × D** · vehicles/h

Higher demand increases the weight of the speed ratio.

- Inputs — `demand`, `normalized_speed_sum`, `vehicle_count`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (13), thesis (6.13).

```python
score_reward('average_speed_ad', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'demand': 600, 'normalized_speed_sum': 2, 'vehicle_count': 6})  # 200
```

## throughput

**F** · vehicles

Counts departures from the sensed area. Verify the detector boundary.

- Inputs — `throughput`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea et al. (2020), arXiv:2008.11634, (14), thesis (6.14).

```python
score_reward('throughput', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'throughput': 1})  # 1
```

## modal_queue_length

**−Q − P** · combined count

One waiting pedestrian and one halted vehicle receive equal weight.

- Inputs — `pedestrian_queues`, `queues`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (8), thesis (7.7).

```python
score_reward('modal_queue_length', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_queues': [2]})  # -6
```

## modal_queue_total_squared

**−Q² − P²** · combined count²

Each mode is squared separately. There is no cross term.

- Inputs — `pedestrian_queues`, `queues`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (9), thesis (7.8).

```python
score_reward('modal_queue_total_squared', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_queues': [2]})  # -20
```

## modal_queue_pln

**−Q / T − P** · mixed score

The printed formula divides only the vehicle term by duration.

- Inputs — `duration_seconds`, `pedestrian_queues`, `queues`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (10), thesis (7.9), printed equation.

```python
score_reward('modal_queue_pln', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_queues': [2]})  # -3.33333
```

## modal_delta_queue

**ΔQ + ΔP** · combined count

Rewards a net reduction across both modes.

- Inputs — `pedestrian_queues`, `previous_pedestrian_queues`, `previous_queues`, `queues`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (11), thesis (7.10).

```python
score_reward('modal_delta_queue', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_queues': [2], 'previous_pedestrian_queues': [3], 'previous_queues': [4, 2]})  # 3
```

## modal_delta_queue_pln

**(ΔP − ΔQ) / T** · combined count/s

In the printed equation, reducing the vehicle queue lowers the score if the pedestrian queue stays fixed. In `modal_delta_queue_pln_all_modes`, reducing either queue raises the score.

- Inputs — `duration_seconds`, `pedestrian_queues`, `previous_pedestrian_queues`, `previous_queues`, `queues`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (12), thesis (7.11), printed equation.

```python
score_reward('modal_delta_queue_pln', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_queues': [2], 'previous_pedestrian_queues': [3], 'previous_queues': [4, 2]})  # -0.333333
```

## modal_wait_time

**−M(W, H)** · weighted s

Trades stopped vehicle-seconds against waiting pedestrian-seconds.

- Inputs — `pedestrian_wait_seconds`, `wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.5, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (13), thesis (7.12).

```python
score_reward('modal_wait_time', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_wait_seconds': 6, 'wait_seconds': 12}, pedestrian_weight=0.5)  # -9
```

## modal_delta_wait_time

**M(ΔW, ΔH)** · weighted s

Compare changes in adjacent waiting totals for the two modes.

- Inputs — `pedestrian_wait_seconds`, `previous_pedestrian_wait_seconds`, `previous_wait_seconds`, `wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.5, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (14), thesis (7.13).

```python
score_reward('modal_delta_wait_time', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_wait_seconds': 6, 'previous_pedestrian_wait_seconds': 9, 'previous_wait_seconds': 15, 'wait_seconds': 12}, pedestrian_weight=0.5)  # 3
```

## modal_wait_time_ad

**−M(W, H) / D** · weighted s per demand unit

Both waits share a positive vehicle demand denominator.

- Inputs — `demand`, `pedestrian_wait_seconds`, `wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.5, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (15), thesis (7.14).

```python
score_reward('modal_wait_time_ad', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'demand': 600, 'pedestrian_wait_seconds': 6, 'wait_seconds': 12}, pedestrian_weight=0.5)  # -0.015
```

## modal_delay

**−M(E, H)** · weighted s

Uses vehicle losses since sensor entry and pedestrian waiting.

- Inputs — `entry_time_loss_seconds`, `pedestrian_wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.5, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (16), thesis (7.15).

```python
score_reward('modal_delay', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'entry_time_loss_seconds': 22, 'pedestrian_wait_seconds': 6}, pedestrian_weight=0.5)  # -14
```

## modal_delta_delay

**M(2E_previous − E, ΔH)** · weighted s

With 20 seconds of prior loss for vehicles still present and 22 seconds of current loss, the vehicle term is 20 − (22 − 20) = 18. Use `modal_delta_delay_action_windows` to compare adjacent intervals.

- Inputs — `entry_time_loss_seconds`, `pedestrian_wait_seconds`, `previous_entry_time_loss_seconds`, `previous_pedestrian_wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.5, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (17), thesis (7.16) sensor-entry window.

```python
score_reward('modal_delta_delay', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'entry_time_loss_seconds': 22, 'pedestrian_wait_seconds': 6, 'previous_entry_time_loss_seconds': 20, 'previous_pedestrian_wait_seconds': 9}, pedestrian_weight=0.5)  # 10.5
```

## modal_delta_delay_action_windows

**M(ΔL, ΔH)** · weighted s

Uses consecutive action windows for both populations.

- Inputs — `pedestrian_wait_seconds`, `previous_pedestrian_wait_seconds`, `previous_time_loss_seconds`, `time_loss_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.5, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (17) action windows.

```python
score_reward('modal_delta_delay_action_windows', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_wait_seconds': 6, 'previous_pedestrian_wait_seconds': 9, 'previous_time_loss_seconds': 14, 'time_loss_seconds': 13}, pedestrian_weight=0.5)  # 2
```

## modal_delay_ad

**−M(L, H) / D** · weighted s per demand unit

Uses action loss and waiting, divided by positive vehicle demand.

- Inputs — `demand`, `pedestrian_wait_seconds`, `time_loss_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.5, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (18), thesis (7.17).

```python
score_reward('modal_delay_ad', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'demand': 600, 'pedestrian_wait_seconds': 6, 'time_loss_seconds': 13}, pedestrian_weight=0.5)  # -0.0158333
```

## modal_average_speed_wait

**S + min(H / max_wait_seconds, 1)** · score

At fixed speed, each extra pedestrian-second of waiting increases the score until H reaches max_wait_seconds.

- Inputs — `normalized_speed_sum`, `pedestrian_wait_seconds`, `vehicle_count`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — max_wait_seconds (required, positive).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (19), thesis (7.18).

```python
score_reward('modal_average_speed_wait', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'normalized_speed_sum': 2, 'pedestrian_wait_seconds': 6, 'vehicle_count': 6}, max_wait_seconds=10)  # 0.933333
```

## modal_average_speed_occupancy

**S + min(P / max_pedestrians, 1)** · score

A larger pedestrian queue raises the score until the cap.

- Inputs — `normalized_speed_sum`, `pedestrian_queues`, `vehicle_count`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — max_pedestrians (required, positive).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (20), thesis (7.19).

```python
score_reward('modal_average_speed_occupancy', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'normalized_speed_sum': 2, 'pedestrian_queues': [2], 'vehicle_count': 6}, max_pedestrians=10)  # 0.533333
```

## modal_average_speed_ad_wait

**D × (S + min(H / max_wait_seconds, 1))** · demand-weighted score

At fixed speed and positive demand, longer pedestrian waits increase the score up to the cap. Demand scales the whole score.

- Inputs — `demand`, `normalized_speed_sum`, `pedestrian_wait_seconds`, `vehicle_count`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — max_wait_seconds (required, positive).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, Sec. V.D.3, thesis Sec. 7.5.4.3.

```python
score_reward('modal_average_speed_ad_wait', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'demand': 600, 'normalized_speed_sum': 2, 'pedestrian_wait_seconds': 6, 'vehicle_count': 6}, max_wait_seconds=10)  # 560
```

## modal_average_speed_ad_occupancy

**D × (S + min(P / max_pedestrians, 1))** · demand-weighted score

At fixed speed and positive demand, a larger pedestrian queue increases the score up to the cap. Demand scales the whole score.

- Inputs — `demand`, `normalized_speed_sum`, `pedestrian_queues`, `vehicle_count`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — max_pedestrians (required, positive).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, Sec. V.D.3, thesis Sec. 7.5.4.3.

```python
score_reward('modal_average_speed_ad_occupancy', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'demand': 600, 'normalized_speed_sum': 2, 'pedestrian_queues': [2], 'vehicle_count': 6}, max_pedestrians=10)  # 320
```

## modal_throughput

**M(F, pedestrian exits)** · weighted count

Assign a weight to each mode's discharge.

- Inputs — `pedestrian_throughput`, `throughput`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.5, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (21), thesis (7.20).

```python
score_reward('modal_throughput', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_throughput': 1, 'throughput': 1}, pedestrian_weight=0.5)  # 1
```

## queue_pln

**−Q / T** · vehicles/s

Divides the final queue by duration. Interpret separately from a mean queue.

- Inputs — `duration_seconds`, `queues`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative ending queue divided by decision duration.

```python
score_reward('queue_pln', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1]})  # -1.33333
```

## delta_queue_pln

**ΔQ / T** · vehicles/s

Rate of net queue reduction.

- Inputs — `duration_seconds`, `previous_queues`, `queues`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Ending queue improvement divided by decision duration.

```python
score_reward('delta_queue_pln', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'previous_queues': [4, 2]})  # 0.666667
```

## queue_integral

**−Σₜ Qₜ × dt** · vehicle s

Captures waiting within the interval even when the endpoint clears.

- Inputs — `queue_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative integral of total queue.

```python
score_reward('queue_integral', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'queue_seconds': 12})  # -12
```

## queue_squared_integral

**−Σₜ Σᵢ qᵢₜ² × dt** · vehicles² s

Accumulates lane-specific concentration every second.

- Inputs — `queue_squared_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative integral of the sum of squared approach queues.

```python
score_reward('queue_squared_integral', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'queue_squared_seconds': 30})  # -30
```

## queue_total_squared_integral

**−Σₜ Qₜ² × dt** · vehicles² s

Squares the simultaneous total before accumulating.

- Inputs — `queue_total_squared_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative integral of the squared total queue.

```python
score_reward('queue_total_squared_integral', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'queue_total_squared_seconds': 48})  # -48
```

## queue_mean

**−Σₜ Qₜ × dt / T** · vehicles

Time-weighted mean queue over the interval.

- Inputs — `duration_seconds`, `queue_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative time-weighted mean total queue.

```python
score_reward('queue_mean', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'queue_seconds': 12})  # -4
```

## queue_integral_with_incentive

**−Σₜ Qₜ × dt + bonus × empty queue-seconds** · weighted s

For three successive readings of [3, 1], [3, 1] and [4, 0], the queues cost 12 vehicle-seconds. One approach stays empty for one second, earning 10 and bringing the score to −2.

- Inputs — `empty_seconds`, `queue_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — bonus (default 10.0, nonnegative).
- Source — Project reward variant, Negative queue integral plus bonus per empty approach-second.

```python
score_reward('queue_integral_with_incentive', {'version': 1, 'duration_seconds': 3, 'queues': [4, 0], 'empty_seconds': 1, 'queue_seconds': 12}, bonus=10.0)  # -2
```

## queue_with_switch_penalty

**−Q − penalty × switches** · score

Charges for actual signal changes. A rejected request need not incur a cost.

- Inputs — `queues`, `switches`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — penalty (default 1.0, nonnegative).
- Source — Project reward variant, Negative ending queue plus a cost per actual switch.

```python
score_reward('queue_with_switch_penalty', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'switches': 1}, penalty=1.0)  # -5
```

## switch_penalty

**−penalty × switches** · score

Penalises changing stage. Used alone it offers no reward for serving traffic.

- Inputs — `switches`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — penalty (default 1.0, nonnegative).
- Source — Project reward variant, Negative cost per actual switch.

```python
score_reward('switch_penalty', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'switches': 1}, penalty=1.0)  # -1
```

## pressure

**−abs(Q − Σ dᵢ)** · vehicles

Requires downstream queues. Opposing imbalances can cancel before the absolute value.

- Inputs — `downstream_queues`, `queues`.
- SUMO eligibility — External measurements. Supply the measurements from a custom producer.
- Parameters — none.
- Source — Project reward variant, Negative absolute aggregate incoming-outgoing queue imbalance.

```python
score_reward('pressure', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'downstream_queues': [1, 2]})  # -1
```

## movement_pressure

**−Σ abs(qᵢ − dᵢ)** · vehicles

Pair upstream and downstream readings in the same movement order.

- Inputs — `downstream_queues`, `queues`.
- SUMO eligibility — External measurements. Supply the measurements from a custom producer.
- Parameters — none.
- Source — Project reward variant, Negative sum of absolute movement queue imbalances.

```python
score_reward('movement_pressure', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'downstream_queues': [1, 2]})  # -3
```

## max_queue

**−max(q)** · vehicles

Reduces the longest queue. Several high queues can tie.

- Inputs — `queues`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative longest queue.

```python
score_reward('max_queue', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1]})  # -3
```

## queue_imbalance

**min(q) − max(q)** · vehicles

Uniformly long queues receive the same score as uniformly short ones.

- Inputs — `queues`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative longest-minus-shortest queue.

```python
score_reward('queue_imbalance', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1]})  # -2
```

## queue_variance

**−Var(q)** · vehicles²

Uses population variance and ignores the mean.

- Inputs — `queues`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative population variance of queues.

```python
score_reward('queue_variance', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1]})  # -1
```

## max_wait

**−max individual wait** · s

Sensitive to the longest observed wait at the boundary.

- Inputs — `max_wait_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative maximum individual vehicle wait.

```python
score_reward('max_wait', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'max_wait_seconds': 1})  # -1
```

## wait_variance

**−Var(individual wait)** · s²

Penalises unequal waits even when the average is low.

- Inputs — `wait_variance_seconds_squared`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative population variance of individual vehicle waits.

```python
score_reward('wait_variance', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'wait_variance_seconds_squared': 1})  # -1
```

## network_pressure

**−Σ junction absolute pressures** · vehicles

Inspect network boundaries and downstream storage before interpreting this score.

- Inputs — `network_pressure`.
- SUMO eligibility — Vehicle or mixed. Use the `diagnostic` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative sum of junction absolute pressures.

```python
score_reward('network_pressure', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'network_pressure': 1})  # -1
```

## downstream_occupancy

**−Σ occupied fractions** · sum of fractions

The upper magnitude depends on the number of monitored lanes.

- Inputs — `downstream_occupancy`.
- SUMO eligibility — Vehicle or mixed. Use the `diagnostic` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative summed downstream occupancy fractions.

```python
score_reward('downstream_occupancy', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'downstream_occupancy': [0.3, 0.5]})  # -0.8
```

## spillback

**−spillback_seconds** · lane s

Charges time at the storage limit under the declared detection rule.

- Inputs — `spillback_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `diagnostic` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative downstream seconds at or beyond storage capacity.

```python
score_reward('spillback', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'spillback_seconds': 1})  # -1
```

## stop_count

**−new stops** · events

Repeated stopping can count more than once per journey.

- Inputs — `stops`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative number of new vehicle stops.

```python
score_reward('stop_count', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'stops': 1})  # -1
```

## clearance_penalty

**−penalty × clearance_seconds** · weighted s

Long intergreens cost more even if the number of changes is unchanged.

- Inputs — `clearance_seconds`.
- SUMO eligibility — Vehicle or mixed. Use the `research` profile for offline scoring.
- Parameters — penalty (default 1.0, nonnegative).
- Source — Project reward variant, Negative cost per second in intergreen.

```python
score_reward('clearance_penalty', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'clearance_seconds': 1}, penalty=1.0)  # -1
```

## pedestrian_delay

**−pedestrian delay** · person s

In the SUMO recorder this accumulates pedestrian waiting during the interval.

- Inputs — `pedestrian_delay_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative pedestrian delay.

```python
score_reward('pedestrian_delay', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_delay_seconds': 1})  # -1
```

## pedestrian_max_wait

**−maximum pedestrian wait** · s

Penalises the longest individual wait observed in the window.

- Inputs — `pedestrian_max_wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Negative maximum individual pedestrian wait.

```python
score_reward('pedestrian_max_wait', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_max_wait_seconds': 1})  # -1
```

## person_delay

**−passenger-weighted delay** · person s

Requires passenger counts. Specify the occupancy model.

- Inputs — `person_delay_seconds`.
- SUMO eligibility — External measurements. Supply the measurements from a custom producer.
- Parameters — none.
- Source — Project reward variant, Negative aggregate delay weighted by counted passengers.

```python
score_reward('person_delay', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'person_delay_seconds': 1})  # -1
```

## person_throughput

**people discharged** · people

Use the number of people crossing the boundary, including passengers as defined by the producer.

- Inputs — `person_throughput`.
- SUMO eligibility — External measurements. Supply the measurements from a custom producer.
- Parameters — none.
- Source — Project reward variant, Number of people who cleared the intersection.

```python
score_reward('person_throughput', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'person_throughput': 1})  # 1
```

## class_weighted_delay

**−Σ class weight × delay** · weighted s

Supply a preweighted measurement and retain the class weights with the dataset.

- Inputs — `class_weighted_delay_seconds`.
- SUMO eligibility — External measurements. Supply the measurements from a custom producer.
- Parameters — none.
- Source — Project reward variant, Negative aggregate delay under declared class weights.

```python
score_reward('class_weighted_delay', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'class_weighted_delay_seconds': 1})  # -1
```

## class_weighted_throughput

**Σ class weight × exits** · weighted count

Supply the preweighted total and retain class definitions.

- Inputs — `class_weighted_throughput`.
- SUMO eligibility — External measurements. Supply the measurements from a custom producer.
- Parameters — none.
- Source — Project reward variant, Throughput under declared class weights.

```python
score_reward('class_weighted_throughput', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'class_weighted_throughput': 1})  # 1
```

## modal_queue_pln_all_modes

**−(Q + P) / T** · combined count/s

Apply the duration divisor to both populations.

- Inputs — `duration_seconds`, `pedestrian_queues`, `queues`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Both modal queue counts divided by duration.

```python
score_reward('modal_queue_pln_all_modes', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_queues': [2]})  # -2
```

## modal_delta_queue_pln_all_modes

**(ΔQ + ΔP) / T** · combined count/s

Both queue improvements enter positively with a common duration.

- Inputs — `duration_seconds`, `pedestrian_queues`, `previous_pedestrian_queues`, `previous_queues`, `queues`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — none.
- Source — Project reward variant, Both modal queue improvements divided by duration.

```python
score_reward('modal_delta_queue_pln_all_modes', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_queues': [2], 'previous_pedestrian_queues': [3], 'previous_queues': [4, 2]})  # 1
```

## modal_wait_time_p80

**−M(W, H)** · weighted s

Trades stopped vehicle-seconds against waiting pedestrian-seconds.

- Inputs — `pedestrian_wait_seconds`, `wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.8, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (13), thesis (7.12).

```python
score_reward('modal_wait_time_p80', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_wait_seconds': 6, 'wait_seconds': 12}, pedestrian_weight=0.8)  # -7.2
```

## modal_wait_time_p95

**−M(W, H)** · weighted s

Trades stopped vehicle-seconds against waiting pedestrian-seconds.

- Inputs — `pedestrian_wait_seconds`, `wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.95, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (13), thesis (7.12).

```python
score_reward('modal_wait_time_p95', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_wait_seconds': 6, 'wait_seconds': 12}, pedestrian_weight=0.95)  # -6.3
```

## modal_delta_wait_time_p80

**M(ΔW, ΔH)** · weighted s

Compare changes in adjacent waiting totals for the two modes.

- Inputs — `pedestrian_wait_seconds`, `previous_pedestrian_wait_seconds`, `previous_wait_seconds`, `wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.8, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (14), thesis (7.13).

```python
score_reward('modal_delta_wait_time_p80', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_wait_seconds': 6, 'previous_pedestrian_wait_seconds': 9, 'previous_wait_seconds': 15, 'wait_seconds': 12}, pedestrian_weight=0.8)  # 3
```

## modal_delta_wait_time_p95

**M(ΔW, ΔH)** · weighted s

Compare changes in adjacent waiting totals for the two modes.

- Inputs — `pedestrian_wait_seconds`, `previous_pedestrian_wait_seconds`, `previous_wait_seconds`, `wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.95, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (14), thesis (7.13).

```python
score_reward('modal_delta_wait_time_p95', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_wait_seconds': 6, 'previous_pedestrian_wait_seconds': 9, 'previous_wait_seconds': 15, 'wait_seconds': 12}, pedestrian_weight=0.95)  # 3
```

## modal_wait_time_ad_p80

**−M(W, H) / D** · weighted s per demand unit

Both waits share a positive vehicle demand denominator.

- Inputs — `demand`, `pedestrian_wait_seconds`, `wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.8, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (15), thesis (7.14).

```python
score_reward('modal_wait_time_ad_p80', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'demand': 600, 'pedestrian_wait_seconds': 6, 'wait_seconds': 12}, pedestrian_weight=0.8)  # -0.012
```

## modal_wait_time_ad_p95

**−M(W, H) / D** · weighted s per demand unit

Both waits share a positive vehicle demand denominator.

- Inputs — `demand`, `pedestrian_wait_seconds`, `wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.95, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (15), thesis (7.14).

```python
score_reward('modal_wait_time_ad_p95', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'demand': 600, 'pedestrian_wait_seconds': 6, 'wait_seconds': 12}, pedestrian_weight=0.95)  # -0.0105
```

## modal_delay_p80

**−M(E, H)** · weighted s

Uses vehicle losses since sensor entry and pedestrian waiting.

- Inputs — `entry_time_loss_seconds`, `pedestrian_wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.8, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (16), thesis (7.15).

```python
score_reward('modal_delay_p80', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'entry_time_loss_seconds': 22, 'pedestrian_wait_seconds': 6}, pedestrian_weight=0.8)  # -9.2
```

## modal_delay_p95

**−M(E, H)** · weighted s

Uses vehicle losses since sensor entry and pedestrian waiting.

- Inputs — `entry_time_loss_seconds`, `pedestrian_wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.95, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (16), thesis (7.15).

```python
score_reward('modal_delay_p95', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'entry_time_loss_seconds': 22, 'pedestrian_wait_seconds': 6}, pedestrian_weight=0.95)  # -6.8
```

## modal_delta_delay_p80

**M(2E_previous − E, ΔH)** · weighted s

With 20 seconds of prior loss for vehicles still present and 22 seconds of current loss, the vehicle term is 20 − (22 − 20) = 18. Use `modal_delta_delay_action_windows` to compare adjacent intervals.

- Inputs — `entry_time_loss_seconds`, `pedestrian_wait_seconds`, `previous_entry_time_loss_seconds`, `previous_pedestrian_wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.8, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (17), thesis (7.16) sensor-entry window.

```python
score_reward('modal_delta_delay_p80', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'entry_time_loss_seconds': 22, 'pedestrian_wait_seconds': 6, 'previous_entry_time_loss_seconds': 20, 'previous_pedestrian_wait_seconds': 9}, pedestrian_weight=0.8)  # 6
```

## modal_delta_delay_p95

**M(2E_previous − E, ΔH)** · weighted s

With 20 seconds of prior loss for vehicles still present and 22 seconds of current loss, the vehicle term is 20 − (22 − 20) = 18. Use `modal_delta_delay_action_windows` to compare adjacent intervals.

- Inputs — `entry_time_loss_seconds`, `pedestrian_wait_seconds`, `previous_entry_time_loss_seconds`, `previous_pedestrian_wait_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.95, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (17), thesis (7.16) sensor-entry window.

```python
score_reward('modal_delta_delay_p95', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'entry_time_loss_seconds': 22, 'pedestrian_wait_seconds': 6, 'previous_entry_time_loss_seconds': 20, 'previous_pedestrian_wait_seconds': 9}, pedestrian_weight=0.95)  # 3.75
```

## modal_delta_delay_action_windows_p80

**M(ΔL, ΔH)** · weighted s

Uses consecutive action windows for both populations.

- Inputs — `pedestrian_wait_seconds`, `previous_pedestrian_wait_seconds`, `previous_time_loss_seconds`, `time_loss_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.8, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (17) action windows.

```python
score_reward('modal_delta_delay_action_windows_p80', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_wait_seconds': 6, 'previous_pedestrian_wait_seconds': 9, 'previous_time_loss_seconds': 14, 'time_loss_seconds': 13}, pedestrian_weight=0.8)  # 2.6
```

## modal_delta_delay_action_windows_p95

**M(ΔL, ΔH)** · weighted s

Uses consecutive action windows for both populations.

- Inputs — `pedestrian_wait_seconds`, `previous_pedestrian_wait_seconds`, `previous_time_loss_seconds`, `time_loss_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.95, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (17) action windows.

```python
score_reward('modal_delta_delay_action_windows_p95', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_wait_seconds': 6, 'previous_pedestrian_wait_seconds': 9, 'previous_time_loss_seconds': 14, 'time_loss_seconds': 13}, pedestrian_weight=0.95)  # 2.9
```

## modal_delay_ad_p80

**−M(L, H) / D** · weighted s per demand unit

Uses action loss and waiting, divided by positive vehicle demand.

- Inputs — `demand`, `pedestrian_wait_seconds`, `time_loss_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.8, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (18), thesis (7.17).

```python
score_reward('modal_delay_ad_p80', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'demand': 600, 'pedestrian_wait_seconds': 6, 'time_loss_seconds': 13}, pedestrian_weight=0.8)  # -0.0123333
```

## modal_delay_ad_p95

**−M(L, H) / D** · weighted s per demand unit

Uses action loss and waiting, divided by positive vehicle demand.

- Inputs — `demand`, `pedestrian_wait_seconds`, `time_loss_seconds`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.95, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (18), thesis (7.17).

```python
score_reward('modal_delay_ad_p95', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'demand': 600, 'pedestrian_wait_seconds': 6, 'time_loss_seconds': 13}, pedestrian_weight=0.95)  # -0.0105833
```

## modal_throughput_p80

**M(F, pedestrian exits)** · weighted count

Assign a weight to each mode's discharge.

- Inputs — `pedestrian_throughput`, `throughput`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.8, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (21), thesis (7.20).

```python
score_reward('modal_throughput_p80', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_throughput': 1, 'throughput': 1}, pedestrian_weight=0.8)  # 1
```

## modal_throughput_p95

**M(F, pedestrian exits)** · weighted count

Assign a weight to each mode's discharge.

- Inputs — `pedestrian_throughput`, `throughput`.
- SUMO eligibility — Pedestrians enabled. Use the `research` profile for offline scoring.
- Parameters — pedestrian_weight (default 0.95, 0–1).
- Source — Cabrejas Egea and Connaughton (2020), arXiv:2010.08819, (21), thesis (7.20).

```python
score_reward('modal_throughput_p95', {'version': 1, 'duration_seconds': 3, 'queues': [3, 1], 'pedestrian_throughput': 1, 'throughput': 1}, pedestrian_weight=0.95)  # 1
```
