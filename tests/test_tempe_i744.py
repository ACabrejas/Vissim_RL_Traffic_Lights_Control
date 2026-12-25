from itertools import combinations, pairwise
from xml.etree import ElementTree as ET

import pytest

from junctionrl.tempe_i744 import (
    CYCLE, MAX_DURATION_S, WINDOWS, build_network, controlled_links, route_provenance,
    write_routes,
)
from junctionrl.traffic_accounting import due_vehicles


def test_protected_stages_cover_all_controlled_links_without_foes():
    network = build_network()
    root = ET.fromstring(network.xml)
    junction = root.find("junction[@id='744']")
    request_lanes = junction.attrib["intLanes"].split()
    requests = {int(item.attrib["index"]): int(item.attrib["foes"], 2)
                for item in junction.findall("request")}
    controlled = root.findall("connection[@tl='744']")
    by_index = {int(connection.attrib["linkIndex"]): connection for connection in controlled}
    request_indices = {}
    for index, connection in by_index.items():
        via = connection.attrib["via"]
        if via not in request_lanes:
            edge, lane = via.rsplit("_", 1)
            continuation = root.find(f"connection[@from='{edge}'][@fromLane='{lane}']")
            via = continuation.attrib["via"]
        request_indices[index] = request_lanes.index(via)

    assert CYCLE == tuple(range(4))
    assert len(network.lanes) == 17
    assert tuple(link.index for link in controlled_links()) == tuple(range(21))
    assert all("G" in column for column in zip(*network.greens, strict=True))
    for green in network.greens:
        assert len(green) == 21 and set(green) == {"G", "r"}
        active = [request_indices[index] for index, indication in enumerate(green) if indication == "G"]
        assert all(not (requests[a] & (1 << b) or requests[b] & (1 << a))
                   for a, b in combinations(active, 2))
    assert network.greens[2][14] == "r" and network.greens[3][14] == "G"


def test_route_writer_rebases_authored_windows_and_preserves_vehicle_definitions(tmp_path):
    by_seed = (30, 31, 40, 50, 51, 52)
    assert tuple(WINDOWS) == by_seed
    assert sum(item.scheduled for item in WINDOWS.values()) == 6313
    assert all(WINDOWS[a].end_s == WINDOWS[b].begin_s for a, b in pairwise(by_seed))
    route = tmp_path / "window.rou.xml"
    assert write_routes(route, 50, 300) == 263
    original = route.read_bytes()
    due = due_vehicles(route, 300)
    assert len(due) == 263 and min(due.values()) == 0 and max(due.values()) < 300
    root = ET.fromstring(original)
    vehicle_type = root.find("vType")
    assert vehicle_type.attrib == {
        "id": "car", "accel": "2.6", "decel": "4.5", "maxSpeed": "13.39", "minGap": "2.5", "tau": "1.5",
    }
    assert all(vehicle.attrib["type"] == "car" and len(vehicle.find("route").attrib["edges"].split()) == 2
               for vehicle in root.findall("vehicle"))
    assert write_routes(route, 50, 300) == 263 and route.read_bytes() == original
    provenance = route_provenance(50, 300)
    assert provenance["source_trace_count"] == 1
    assert (provenance["source_begin_s"], provenance["source_end_s"]) == (30600, 30900)
    with pytest.raises(ValueError, match="route seed"):
        write_routes(route, 53, 300)
    with pytest.raises(ValueError, match="duration"):
        write_routes(route, 50, MAX_DURATION_S + 1)


def test_reviewed_tempe_controllers_share_one_sumo_window():
    pytest.importorskip("gymnasium")
    pytest.importorskip("sumo")
    from junctionrl.experiments.presets import get_preset
    from junctionrl.experiments.traffic import baseline_metrics

    config = get_preset("tempe_i744", {"environment": {"duration_s": 100},
                                     "evaluation": {"detector_dropout": {"start_s": 10, "end_s": 90}}})
    environment, evaluation = config["environment"], config["evaluation"]
    clean = {name: baseline_metrics(environment, 50, name, reference=settings)
             for name, settings in evaluation["reference_controllers"].items()}
    fault = baseline_metrics(environment, 50, "queue", dropout=evaluation["detector_dropout"])
    window = route_provenance(50, 100)
    assert len({row["routes_sha256"] for row in (*clean.values(), fault)}) == 1
    assert all(row["benchmark"] == window and row["scheduled"] == window["scheduled"]
               for row in (*clean.values(), fault))
    executed = clean["webster"]["reference_controller"]["intervals"]
    assert [row["duration_s"] for row in executed[:12]] == [19, 5, 2, 9, 5, 2, 11, 5, 2, 14, 5, 2]
    assert fault["detector_dropout"]["unavailable_decisions"] == 60
