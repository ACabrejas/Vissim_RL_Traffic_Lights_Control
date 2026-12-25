"""Use synthetic decision measurements to exercise versioned online objectives."""

from copy import deepcopy

import pytest

from junctionrl.experiments.reward_combination import (
    combination_controls, measurement_fields, normalize_combination, score_combination,
)
from junctionrl.reward_catalog_measurements import RewardMeasurements


REQUEST = dict(version=1, terms=[
    dict(name="queue_integral", weight=0.5),
    dict(name="switch_penalty", weight=2),
    dict(name="spillback", weight=3, parameters={}),
])


def test_combination_resolves_order_and_parameters_on_one_measurement_window():
    request = deepcopy(REQUEST)
    config = normalize_combination(request)
    assert request == REQUEST
    assert normalize_combination(config) == config
    assert measurement_fields(config) == {"queue_seconds", "switches", "spillback_seconds"}
    terms = combination_controls(config)["terms"]
    assert [term["name"] for term in terms] == ["queue_integral", "switch_penalty", "spillback"]
    assert terms[1]["parameters"] == {"penalty": 1.0}
    readings = RewardMeasurements(duration_seconds=4, queues=(3, 1), queue_seconds=24,
                                  switches=2, spillback_seconds=1)
    assert score_combination(config, readings.to_dict()) == -19
    with pytest.raises(ValueError, match="requires measurements.*spillback_seconds"):
        score_combination(config, RewardMeasurements(duration_seconds=4, queues=(3, 1),
                                                    queue_seconds=24, switches=2))


@pytest.mark.parametrize("change, match", [
    ({"weight": True}, "weight must be positive and finite"),
    ({"weight": float("inf")}, "weight must be positive and finite"),
    ({"weight": 0}, "weight must be positive and finite"),
    ({"name": "queue_integral"}, "only once"),
    ({"name": "pedestrian_delay"}, "pedestrian_delay_seconds"),
    ({"name": "total_delay"}, "available SUMO measurement"),
    ({"parameters": {"penalty": -1}}, "nonnegative"),
])
def test_combination_rejects_invalid_or_unmeasured_terms_before_execution(change, match):
    request = deepcopy(REQUEST)
    request["terms"][1].update(change)
    with pytest.raises(ValueError, match=match):
        normalize_combination(request)
