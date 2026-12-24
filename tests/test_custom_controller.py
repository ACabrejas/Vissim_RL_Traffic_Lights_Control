import shutil
from importlib.util import find_spec

import pytest

from examples.custom_controller import compare, threshold_queue
from junctionrl.sumo import Observation


def test_threshold_policy_holds_and_switches_by_axis_total():
    assert threshold_queue(Observation((2, 3, 1, 2), stage=0), margin=2) == 0
    assert threshold_queue(Observation((2, 3, 1, 2), stage=0), margin=1) == 1
    assert threshold_queue(Observation((2, 3, 1, 2), stage=1), margin=1) == 1


@pytest.mark.parametrize("margin", [-1, 1.5, True])
def test_threshold_policy_rejects_invalid_margin(margin):
    with pytest.raises(ValueError, match="nonnegative integer"):
        threshold_queue(Observation((0, 0, 0, 0), stage=0), margin=margin)


@pytest.mark.skipif(
    find_spec("traci") is None or find_spec("sumo") is None,
    reason="install the SUMO extra to compare policies",
)
def test_matched_comparison_reports_real_traffic_metrics():
    result = compare(seed=1001, duration=120, margin=2)
    assert result["seed"] == 1001
    assert result["duration_s"] == 120
    assert result["baseline_longest_queue"]["scheduled"] == result["custom_threshold_queue"]["scheduled"]
    assert result["baseline_longest_queue"]["mean_queue_vehicles"] >= 0
    assert "vehicle_time_loss_s" in result["custom_minus_baseline"]
