from unittest.mock import Mock

import pytest

from examples.limited_observations import compare
from junctionrl.observations import with_queue_cap
from junctionrl.sumo import Observation


@pytest.mark.parametrize("cap, queues", [(3, (3, 0, 2, 3)), (1, (1, 0, 1, 1))])
def test_cap_changes_only_the_policy_queue_view(cap, queues):
    observation = Observation((7, 0, 2, 3), stage=1, green_age_s=12, time_s=31)
    policy = Mock(return_value=0)

    assert with_queue_cap(policy, cap=cap)(observation) == 0
    policy.assert_called_once_with(Observation(queues, stage=1, green_age_s=12, time_s=31))
    assert observation.queues == (7, 0, 2, 3)


@pytest.mark.parametrize("cap", [0, -1, 1.5, True])
def test_invalid_cap(cap):
    with pytest.raises(ValueError, match="positive integer"):
        with_queue_cap(Mock(), cap=cap)


def test_invalid_policy():
    with pytest.raises(TypeError, match="callable"):
        with_queue_cap(None, cap=1)


@pytest.mark.parametrize("queues", [(1, 0, 1), (1, 0, -1, 0), (1, 0, False, 0)])
def test_invalid_queue_counts(queues):
    policy = Mock()
    with pytest.raises(ValueError, match="four nonnegative integer counts"):
        with_queue_cap(policy, cap=1)(Observation(queues, stage=0))
    policy.assert_not_called()


def test_comparison_matches_scenario_and_reports_unfiltered_metrics():
    pytest.importorskip("sumo")
    result = compare()
    assert result["seed"] == 1001
    assert result["demand"] == "near_saturation"
    results = result["results"]
    assert set(results) == {"full_count", "capped_count", "binary_queue"}
    assert {metrics["scheduled"] for metrics in results.values()} == {516}
    assert all(0 < metrics["arrived"] <= metrics["scheduled"] for metrics in results.values())
    # Binary reports four flags, but congestion is measured from actual queues.
    assert results["binary_queue"]["mean_queue_vehicles"] > 4
