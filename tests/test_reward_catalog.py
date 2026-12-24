import json

import pytest

from junctionrl.reward_catalog import (
    REWARD_CATALOG, RewardMeasurements, score_composite, score_reward, validate_reward,
)


@pytest.fixture
def decision():
    return RewardMeasurements(
        4, (3, 1), previous_queues=(5, 2), queue_seconds=24,
        queue_squared_seconds=66, queue_total_squared_seconds=134, empty_seconds=2,
        wait_seconds=12, previous_wait_seconds=16, time_loss_seconds=20,
        previous_time_loss_seconds=25, normalized_speed_sum=1.5, vehicle_count=3,
        demand=2, throughput=5, delay=23, downstream_queues=(1, 2), switches=1,
        pedestrian_queues=(4, 0), previous_pedestrian_queues=(3, 0),
        pedestrian_wait_seconds=10, previous_pedestrian_wait_seconds=14,
        pedestrian_throughput=9, entry_time_loss_seconds=46, previous_entry_time_loss_seconds=28,
        downstream_occupancy=(0.2, 0.9), network_pressure=8, spillback_seconds=2,
        max_wait_seconds=22, wait_variance_seconds_squared=11, stops=2, clearance_seconds=3,
        pedestrian_delay_seconds=16, pedestrian_max_wait_seconds=12, person_delay_seconds=46,
        person_throughput=11, class_weighted_delay_seconds=32, class_weighted_throughput=7,
    )


@pytest.mark.parametrize(("name", "expected"), [
    ("queue_sum", -4), ("queue_squared", -10), ("queue_total_squared", -16),
    ("queue_with_incentive", -4), ("total_delay", -23), ("queue_length", -4),
    ("delta_queue", 3), ("wait_time", -12), ("delta_wait_time", 4), ("wait_time_ad", -6),
    ("time_lost", -20), ("delta_time_lost", 5), ("time_lost_ad", -10),
    ("average_speed", 0.5), ("average_speed_ad", 1), ("throughput", 5),
    ("modal_queue_length", -8), ("modal_queue_total_squared", -32),
    ("modal_queue_pln", -5), ("modal_delta_queue", 2), ("modal_delta_queue_pln", -1),
    ("modal_wait_time", -11), ("modal_wait_time_p80", -10.4), ("modal_wait_time_p95", -10.1),
    ("modal_delta_wait_time", 4), ("modal_wait_time_ad", -5.5),
    ("modal_delay", -28), ("modal_delta_delay", 7), ("modal_delta_delay_action_windows", 4.5),
    ("modal_delay_ad", -7.5), ("modal_throughput", 7), ("modal_throughput_p80", 8.2),
    ("queue_pln", -1), ("delta_queue_pln", 0.75), ("queue_integral", -24),
    ("queue_squared_integral", -66), ("queue_total_squared_integral", -134),
    ("queue_integral_with_incentive", -4), ("queue_mean", -6),
    ("queue_with_switch_penalty", -5), ("switch_penalty", -1), ("pressure", -1),
    ("movement_pressure", -3), ("max_queue", -3), ("queue_imbalance", -2),
    ("queue_variance", -1), ("max_wait", -22), ("wait_variance", -11),
    ("network_pressure", -8), ("downstream_occupancy", -1.1), ("spillback", -2),
    ("stop_count", -2), ("clearance_penalty", -3), ("pedestrian_delay", -16),
    ("pedestrian_max_wait", -12), ("person_delay", -46), ("person_throughput", 11),
    ("class_weighted_delay", -32), ("class_weighted_throughput", 7),
    ("modal_queue_pln_all_modes", -2), ("modal_delta_queue_pln_all_modes", 0.5),
])
def test_equations_and_json_replay(decision, name, expected):
    record = json.loads(json.dumps(decision.to_dict(), allow_nan=False))
    assert RewardMeasurements.from_dict(record) == decision
    assert score_reward(name, decision) == pytest.approx(expected)
    assert score_reward(name, record) == score_reward(name, decision)


@pytest.mark.parametrize(("name", "parameters", "expected"), [
    ("modal_average_speed_wait", {"max_wait_seconds": 5}, 1.5),
    ("modal_average_speed_occupancy", {"max_pedestrians": 8}, 1),
    ("modal_average_speed_ad_wait", {"max_wait_seconds": 20}, 2),
    ("modal_average_speed_ad_occupancy", {"max_pedestrians": 4}, 3),
    ("modal_throughput", {"pedestrian_weight": 0.3}, 6.2),
])
def test_parameterized_equations(decision, name, parameters, expected):
    spec = validate_reward(name, decision.available_fields, **parameters)
    assert REWARD_CATALOG[name] is spec
    assert score_reward(name, decision, **parameters) == pytest.approx(expected)


def test_missing_required_fields_and_parameters(decision):
    minimal = RewardMeasurements(4, (0, 0))
    assert score_reward("queue_with_incentive", minimal, bonus=3) == 6
    assert score_reward("total_delay", minimal) == 0
    with pytest.raises(ValueError, match="pedestrian_throughput"):
        score_reward("modal_throughput", RewardMeasurements(4, (), throughput=2))
    with pytest.raises(ValueError, match="max_wait_seconds"):
        score_reward("modal_average_speed_wait", decision)
    with pytest.raises(ValueError, match="Unknown parameters"):
        score_reward("queue_sum", decision, bonus=2)
    with pytest.raises(ValueError, match="allowed range"):
        score_reward("modal_wait_time", decision, pedestrian_weight=1.1)
    with pytest.raises(ValueError, match="Unknown reward"):
        score_reward("nonexistent", decision)


def test_empty_demand_and_first_decision():
    decision = RewardMeasurements(
        1, (), wait_seconds=0, previous_wait_seconds=0,
        time_loss_seconds=0, previous_time_loss_seconds=0,
        normalized_speed_sum=0, vehicle_count=0, demand=0,
    )
    assert score_reward("average_speed", decision) == 0
    assert score_reward("average_speed_ad", decision) == 0
    assert score_reward("delta_time_lost", decision) == 0
    with pytest.raises(ValueError, match="positive demand"):
        score_reward("wait_time_ad", decision)


def test_record_validation_and_compactness():
    record = RewardMeasurements(1, (0,)).to_dict()
    assert record == {"version": 1, "duration_seconds": 1, "queues": [0]}
    with pytest.raises(ValueError, match="version"):
        RewardMeasurements.from_dict({**record, "version": 2})
    with pytest.raises(ValueError, match="corresponding"):
        RewardMeasurements.from_dict({**record, "previous_queues": [0, 0]})
    with pytest.raises(ValueError, match="fractions"):
        RewardMeasurements.from_dict({**record, "downstream_occupancy": [1.1]})
    with pytest.raises(ValueError, match="finite"):
        RewardMeasurements.from_dict({**record, "queue_seconds": float("nan")})


def test_composite_scores_same_record(decision):
    components = [("throughput", 2, {}), ("clearance_penalty", 0.5, {"penalty": 4})]
    assert score_composite(decision.to_dict(), components) == 4


def test_fairness_and_momentum_equations():
    measured = RewardMeasurements(duration_seconds=3, queues=(1, 1),
                                  stopped_age_sum_s=7, speed_sum=12, vehicle_count=3,
                                  momentum_kg_m_s=18000, fairness_deviation_abs=4)
    assert score_reward("delay_fairness", measured, alpha=0) == -2
    assert score_reward("delay_fairness", measured, alpha=.5) == -8
    assert score_reward("throughput_fairness", measured, beta=2) == -10
    assert score_reward("mean_momentum", measured) == 6000
    assert score_reward("unit_mass_speed", measured) == 4
    empty = RewardMeasurements(duration_seconds=1, queues=(0,), vehicle_count=0, momentum_kg_m_s=0)
    assert score_reward("mean_momentum", empty) == 0
    with pytest.raises(ValueError, match="fairness_deviation_abs"):
        score_reward("throughput_fairness", empty)
