"""Core checks for reconciling the new time accounting with legacy metrics."""
from xml.etree import ElementTree

import pytest

from junctionrl.sumo import _traffic_metrics
from junctionrl.traffic_accounting import admission_counts, due_vehicles


def test_accrued_time_reconciles_due_cohort(tmp_path):
    path = tmp_path / "routes.xml"
    path.write_text('<routes><vehicle id="a" depart="0"/><vehicle id="b" depart="1"/>'
                    '<vehicle id="c" depart="3"/><vehicle id="future" depart="12"/></routes>')
    trips = list(ElementTree.fromstring(
        '<tripinfos><tripinfo id="a" depart="2" arrival="7" duration="5" departDelay="2" '
        'timeLoss="1" waitingTime="0"/><tripinfo id="b" depart="4" arrival="-1" duration="6" '
        'departDelay="3" timeLoss="2" waitingTime="1" vaporized="end"/>'
        '<tripinfo id="c" depart="-1" arrival="-1"/>'
        '</tripinfos>'))
    due = due_vehicles(path, 10)
    result = _traffic_metrics(trips, 3, 20, 10, due=due)
    evidence = result
    assert (result["scheduled"], result["inserted"], result["arrived"]) == (3, 2, 1)
    assert result["vehicle_time_loss_s"] == 3
    assert evidence["inserted_departure_delay_vehicle_seconds"] == 5
    assert evidence["pending_departure_delay_vehicle_seconds"] == 7
    assert evidence["accrued_system_time_vehicle_seconds"] == 23
    assert evidence["accrued_system_time_per_scheduled_vehicle_seconds"] == 23 / 3
    incomplete = _traffic_metrics(trips[:2], 3, 20, 10, due=due)
    assert incomplete["not_inserted"] == 1
    assert incomplete["accrued_system_time_vehicle_seconds"] is None
    trips[1].set("vaporized", "collision")
    removed = _traffic_metrics(trips, 3, 20, 10, due=due)
    assert removed["recorded_removals_without_arrival"] == 1
    assert removed["accrued_system_time_vehicle_seconds"] is None
    with pytest.raises(ValueError, match="Duplicate"):
        _traffic_metrics(trips + trips[:1], 3, 20, 10, due=due)


@pytest.mark.parametrize("counts", [(True, 1, 1), (2, 1.0, 1), (2, 1, 2), (1, 2, 0), (0, 0, -1)])
def test_reject_inconsistent_or_noninteger_counts(counts):
    with pytest.raises(ValueError, match="Vehicle counts"):
        admission_counts(*counts)
