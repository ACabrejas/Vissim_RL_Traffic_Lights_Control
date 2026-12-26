"""Build and check the worked reward index. Run from the repository root."""
import argparse
import json
from pathlib import Path

from junctionrl.reward_catalog import REWARD_CATALOG, score_reward
from junctionrl.measurements import validate_online_reward

# key | calculation | units | operational interpretation or caveat
FORMULAS = """
delay_fairness|−Q − alpha × (2A − Q)|weighted count|A sums the current uninterrupted stop durations of all halted vehicles. Increasing alpha gives longer stops more weight.
throughput_fairness|−Q − beta × B|weighted count|B is the absolute value of the running service imbalance. Record its initial value and how you update it after each decision.
mean_momentum|Σ mass × speed / N|kg m/s|At the same speed, a vehicle with twice the mass contributes twice as much to the sum.
unit_mass_speed|Σ speed / N|m/s|This mean uses speed in metres per second, so vehicles on faster roads can contribute more.
queue_sum|−Q|vehicles|One additional halted vehicle costs one unit regardless of lane.
queue_squared|−Σ qᵢ²|vehicles²|Concentration in a single lane costs more at the same total queue.
queue_with_incentive|−Q + bonus × empty queues|score|With queues of 4 and 0, the empty approach earns 10 and the four waiting vehicles cost 4. The score is +6.
total_delay|−native delay|native units|The legacy helper maps a missing value to zero. Require a real delay field when relabelling.
queue_length|−Q|vehicles|This formula gives the same score as `queue_sum` when both use the final queue reading.
queue_total_squared|−Q²|vehicles²|Two different lane allocations with the same total cost the same.
delta_queue|ΔQ|vehicles|Rewards net queue reduction. A growing queue can give a negative score despite many departures.
wait_time|−W|vehicle s|Count stopped vehicle-seconds during this interval. Longer intervals accumulate more.
delta_wait_time|ΔW|vehicle s|Compare adjacent sums. Changes of interval length affect the result.
wait_time_ad|−W / D|vehicle s per demand unit|High demand reduces the magnitude of a given wait. D must exceed zero.
time_lost|−L|vehicle s|Charges fractional speed loss across the interval, including slow moving traffic.
delta_time_lost|ΔL|vehicle s|Rewards reductions between action windows.
time_lost_ad|−L / D|vehicle s per demand unit|Normalises loss by positive demand in the final demand bin.
average_speed|S|ratio|Averages speed relative to each vehicle's allowed speed. Empty samples score zero.
average_speed_ad|S × D|vehicles/h|Higher demand increases the weight of the speed ratio.
throughput|F|vehicles|Counts departures from the sensed area. Verify the detector boundary.
modal_queue_length|−Q − P|combined count|One waiting pedestrian and one halted vehicle receive equal weight.
modal_queue_total_squared|−Q² − P²|combined count²|Each mode is squared separately. There is no cross term.
modal_queue_pln|−Q / T − P|mixed score|The printed formula divides only the vehicle term by duration.
modal_delta_queue|ΔQ + ΔP|combined count|Rewards a net reduction across both modes.
modal_delta_queue_pln|(ΔP − ΔQ) / T|combined count/s|In the printed equation, reducing the vehicle queue lowers the score if the pedestrian queue stays fixed. In `modal_delta_queue_pln_all_modes`, reducing either queue raises the score.
modal_wait_time|−M(W, H)|weighted s|Trades stopped vehicle-seconds against waiting pedestrian-seconds.
modal_delta_wait_time|M(ΔW, ΔH)|weighted s|Compare changes in adjacent waiting totals for the two modes.
modal_wait_time_ad|−M(W, H) / D|weighted s per demand unit|Both waits share a positive vehicle demand denominator.
modal_delay|−M(E, H)|weighted s|Uses vehicle losses since sensor entry and pedestrian waiting.
modal_delta_delay|M(2E_previous − E, ΔH)|weighted s|With 20 seconds of prior loss for vehicles still present and 22 seconds of current loss, the vehicle term is 20 − (22 − 20) = 18. Use `modal_delta_delay_action_windows` to compare adjacent intervals.
modal_delta_delay_action_windows|M(ΔL, ΔH)|weighted s|Uses consecutive action windows for both populations.
modal_delay_ad|−M(L, H) / D|weighted s per demand unit|Uses action loss and waiting, divided by positive vehicle demand.
modal_average_speed_wait|S + min(H / max_wait_seconds, 1)|score|At fixed speed, each extra pedestrian-second of waiting increases the score until H reaches max_wait_seconds.
modal_average_speed_occupancy|S + min(P / max_pedestrians, 1)|score|A larger pedestrian queue raises the score until the cap.
modal_average_speed_ad_wait|D × (S + min(H / max_wait_seconds, 1))|demand-weighted score|At fixed speed and positive demand, longer pedestrian waits increase the score up to the cap. Demand scales the whole score.
modal_average_speed_ad_occupancy|D × (S + min(P / max_pedestrians, 1))|demand-weighted score|At fixed speed and positive demand, a larger pedestrian queue increases the score up to the cap. Demand scales the whole score.
modal_throughput|M(F, pedestrian exits)|weighted count|Assign a weight to each mode's discharge.
queue_pln|−Q / T|vehicles/s|Divides the final queue by duration. Interpret separately from a mean queue.
delta_queue_pln|ΔQ / T|vehicles/s|Rate of net queue reduction.
queue_integral|−Σₜ Qₜ × dt|vehicle s|Captures waiting within the interval even when the endpoint clears.
queue_squared_integral|−Σₜ Σᵢ qᵢₜ² × dt|vehicles² s|Accumulates lane-specific concentration every second.
queue_total_squared_integral|−Σₜ Qₜ² × dt|vehicles² s|Squares the simultaneous total before accumulating.
queue_mean|−Σₜ Qₜ × dt / T|vehicles|Time-weighted mean queue over the interval.
queue_integral_with_incentive|−Σₜ Qₜ × dt + bonus × empty queue-seconds|weighted s|For three successive readings of [3, 1], [3, 1] and [4, 0], the queues cost 12 vehicle-seconds. One approach stays empty for one second, earning 10 and bringing the score to −2.
queue_with_switch_penalty|−Q − penalty × switches|score|Charges for actual signal changes. A rejected request need not incur a cost.
switch_penalty|−penalty × switches|score|Penalises changing stage. Used alone it offers no reward for serving traffic.
pressure|−abs(Q − Σ dᵢ)|vehicles|Requires downstream queues. Opposing imbalances can cancel before the absolute value.
movement_pressure|−Σ abs(qᵢ − dᵢ)|vehicles|Pair upstream and downstream readings in the same movement order.
max_queue|−max(q)|vehicles|Reduces the longest queue. Several high queues can tie.
queue_imbalance|min(q) − max(q)|vehicles|Uniformly long queues receive the same score as uniformly short ones.
queue_variance|−Var(q)|vehicles²|Uses population variance and ignores the mean.
max_wait|−max individual wait|s|Sensitive to the longest observed wait at the boundary.
wait_variance|−Var(individual wait)|s²|Penalises unequal waits even when the average is low.
network_pressure|−Σ junction absolute pressures|vehicles|Inspect network boundaries and downstream storage before interpreting this score.
downstream_occupancy|−Σ occupied fractions|sum of fractions|The upper magnitude depends on the number of monitored lanes.
spillback|−spillback_seconds|lane s|Charges time at the storage limit under the declared detection rule.
stop_count|−new stops|events|Repeated stopping can count more than once per journey.
clearance_penalty|−penalty × clearance_seconds|weighted s|Long intergreens cost more even if the number of changes is unchanged.
pedestrian_delay|−pedestrian delay|person s|In the SUMO recorder this accumulates pedestrian waiting during the interval.
pedestrian_max_wait|−maximum pedestrian wait|s|Penalises the longest individual wait observed in the window.
person_delay|−passenger-weighted delay|person s|Requires passenger counts. Specify the occupancy model.
person_throughput|people discharged|people|Use the number of people crossing the boundary, including passengers as defined by the producer.
class_weighted_delay|−Σ class weight × delay|weighted s|Supply a preweighted measurement and retain the class weights with the dataset.
class_weighted_throughput|Σ class weight × exits|weighted count|Supply the preweighted total and retain class definitions.
modal_queue_pln_all_modes|−(Q + P) / T|combined count/s|Apply the duration divisor to both populations.
modal_delta_queue_pln_all_modes|(ΔQ + ΔP) / T|combined count/s|Both queue improvements enter positively with a common duration.
"""

EXAMPLE = dict(duration_seconds=3, queues=[3, 1], previous_queues=[4, 2],
               pedestrian_queues=[2], previous_pedestrian_queues=[3], downstream_queues=[1, 2],
               downstream_occupancy=[0.3, 0.5], demand=600, vehicle_count=6, normalized_speed_sum=2,
               speed_sum=20, momentum_kg_m_s=30000, wait_seconds=12, previous_wait_seconds=15,
               queue_seconds=12, queue_squared_seconds=30, queue_total_squared_seconds=48,
               time_loss_seconds=13, previous_time_loss_seconds=14, stopped_age_sum_s=20,
               pedestrian_wait_seconds=6, previous_pedestrian_wait_seconds=9,
               entry_time_loss_seconds=22, previous_entry_time_loss_seconds=20, empty_seconds=1)


def eligibility(name, params):
    for count in (0, 10):
        try:
            validate_online_reward(name, count, params)
        except ValueError:
            continue
        return "Pedestrians enabled" if count else "Vehicle or mixed"
    return "External measurements"


def entries():
    formulas = {k: (f, u, n) for k, f, u, n in (line.split("|") for line in FORMULAS.strip().splitlines())}
    for key, spec in REWARD_CATALOG.items():
        base = key.removesuffix("_p80").removesuffix("_p95")
        formula, unit, note = formulas[base]
        fields = sorted(spec.required_fields | ({"delay"} if key == "total_delay" else set()))
        record = {"version": 1, "duration_seconds": 3, "queues": [3, 1]}
        record.update({field: EXAMPLE.get(field, 1) for field in fields})
        if key in {"queue_with_incentive", "queue_integral_with_incentive"}:
            record["queues"] = [4, 0]
        params = {k: v.default if v.default is not None else 10 for k, v in spec.parameters.items()}
        bounds = []
        for k, p in spec.parameters.items():
            default = "required" if p.default is None else "default " + str(p.default)
            rule = "positive" if p.positive else "0–1" if p.maximum == 1 else "nonnegative"
            bounds.append(f"{k} ({default}, {rule})")
        online = eligibility(key, params)
        profile = ("producer" if online.startswith("External") else
                   "diagnostic" if spec.required_fields & {"network_pressure", "downstream_occupancy",
                                                          "spillback_seconds"} else "research")
        yield dict(key=key, base=base, equation=formula, unit=unit, note=note, fields=fields,
                   source=spec.source, reference=spec.equation, online=online, profile=profile,
                   parameters=", ".join(bounds) or "none", sample=record, options=params,
                   score=score_reward(key, record, **params))


def markdown(items):
    parts = ["""# Reward reference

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
"""]
    for x in items:
        fields = ", ".join(f"`{name}`" for name in x["fields"])
        offline = ("Supply the measurements from a custom producer." if x["profile"] == "producer"
                   else f"Use the `{x['profile']}` profile for offline scoring.")
        options = "".join(f", {name}={value!r}" for name, value in x["options"].items())
        call = f"score_reward('{x['key']}', {x['sample']!r}{options})"
        parts.append(f"""## {x['key']}

**{x['equation']}** · {x['unit']}

{x['note']}

- Inputs — {fields}.
- SUMO eligibility — {x['online']}. {offline}
- Parameters — {x['parameters']}.
- Source — {x['source']}, {x['reference']}.

```python
{call}  # {x['score']:.6g}
```
""")
    return "\n".join(parts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    records = list(entries())
    path = Path("docs/reward-reference.md")
    content = markdown(records)
    if args.check:
        if path.read_text(encoding="utf-8") != content:
            raise SystemExit("Rebuild the reward reference with python examples/reward_reference.py")
    else:
        path.write_text(content, encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
