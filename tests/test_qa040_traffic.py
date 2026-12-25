"""Independent traffic arithmetic and SUMO TripInfo fixtures."""
from xml.etree import ElementTree as ET

import pytest

from junctionrl.sumo import _traffic_metrics


def _trips(extra=""):
    return list(ET.fromstring(f"""<tripinfos>
      <tripinfo id="completed" depart="8" arrival="40" departDelay="8"
                duration="32" waitingTime="5" timeLoss="12"/>
      <tripinfo id="unfinished" depart="25" arrival="-1" departDelay="5"
                duration="35" waitingTime="7" timeLoss="15"/>
      {extra}
    </tripinfos>"""))


def test_delay_wait_and_loss_are_distinct():
    result = _traffic_metrics(_trips(), scheduled=3, queue_seconds=150, duration=60)
    assert (result["scheduled"], result["inserted"], result["arrived"]) == (3, 2, 1)
    assert result["vehicle_time_loss_s"] == 27
    assert result["mean_arrival_time_loss_s"] == 12
    assert result["vehicle_wait_s"] == 12
    assert result["mean_arrival_wait_s"] == 5
    assert result["mean_queue_vehicles"] == 2.5


def test_undeparted_tripinfo_does_not_count_as_admitted():
    trips = _trips('<tripinfo id="pending" depart="-1" arrival="-1" departDelay="30" '
                   'duration="-1" waitingTime="-1" timeLoss="-1"/>')
    result = _traffic_metrics(trips, scheduled=3, queue_seconds=150, duration=60)
    assert (result["inserted"], result["arrived"]) == (2, 1)
    assert result["vehicle_time_loss_s"] == 27
    assert result["vehicle_wait_s"] == 12


def test_candidate_fixed_window_system_time(tmp_path):
    accounting = pytest.importorskip("junctionrl.traffic_accounting")
    routes = tmp_path / "due.rou.xml"
    routes.write_text('<routes><vehicle id="completed" depart="0"/>'
                      '<vehicle id="unfinished" depart="20"/>'
                      '<vehicle id="pending" depart="30"/>'
                      '<vehicle id="at_cutoff" depart="60"/>'
                      '<vehicle id="future" depart="61"/></routes>', encoding="ascii")
    due = accounting.due_vehicles(routes, 60)
    assert due == {"completed": 0, "unfinished": 20, "pending": 30}
    pending = ('<tripinfo id="pending" depart="-1" arrival="-1" departDelay="30" '
               'duration="-1" waitingTime="-1" timeLoss="-1"/>')
    result = _traffic_metrics(_trips(pending), 3, 150, 60, due=due)
    counts = result
    assert counts["not_inserted"] == 1
    assert counts["inserted_without_arrival"] == 1
    assert counts["scheduled_without_arrival"] == 2
    assert counts["inserted_departure_delay_vehicle_seconds"] == 13
    assert counts["pending_departure_delay_vehicle_seconds"] == 30
    assert counts["accrued_system_time_vehicle_seconds"] == 110
    assert counts["accrued_system_time_per_scheduled_vehicle_seconds"] == pytest.approx(110 / 3)
    assert result["vehicle_time_loss_s"] == 27

    missing = _traffic_metrics(_trips(), 3, 150, 60, due=due)
    assert missing["not_inserted"] == 1
    assert missing["pending_departure_delay_vehicle_seconds"] is None
    assert missing["accrued_system_time_vehicle_seconds"] is None
