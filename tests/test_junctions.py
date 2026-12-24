from itertools import combinations
from xml.etree import ElementTree as ET

import pytest

from junctionrl.demand import PROFILES, iter_departures
from junctionrl.junctions import JUNCTIONS, build_junction, write_routes
from junctionrl.sumo import _start_connection, _sumo_binary


def test_layout_progression_and_eight_stage_position():
    assert tuple(JUNCTIONS) == ("urban_t", "arterial_cross", "protected_cross", "skewed_arterial", "five_leg")
    pytest.importorskip("sumo")
    networks = [build_junction(name) for name in JUNCTIONS]
    assert [len(network.greens) for network in networks] == [3, 4, 8, 10, 12]
    assert [len(network.lanes) for network in networks] == [5, 8, 14, 18, 18]
    assert [len(network.greens[0]) for network in networks] == [6, 14, 14, 18, 22]
    for network in networks:
        choices = [{index for index, indication in enumerate(green) if indication == "G"}
                   for green in network.greens]
        assert all(not (first <= second or second <= first) for first, second in combinations(choices, 2))


@pytest.mark.parametrize("scenario", JUNCTIONS)
def test_stages_match_sumo_conflicts_and_cover_every_lane_connection(scenario):
    pytest.importorskip("sumo")
    network = build_junction(scenario)
    assert build_junction(scenario) is network
    root = ET.fromstring(network.xml)
    connections = {int(link.attrib["linkIndex"]): link.attrib
                   for link in root.findall(f"connection[@tl='{network.tls}']")}
    node = root.find(f"junction[@id='{network.tls}']")
    incoming = node.attrib["incLanes"].split()
    internal = node.attrib["intLanes"].split()
    requests = {int(req.attrib["index"]): req.attrib["foes"][::-1] for req in node.findall("request")}
    assert set(incoming) == set(network.lanes)
    assert sorted(connections) == list(range(len(requests)))
    assert len(network.stage_names) == len(set(network.stage_names)) == len(network.greens)
    served = set()
    for green, lane_indices in zip(network.greens, network.served_lanes, strict=True):
        assert set(green) == {"G", "r"}
        active = [connections[index] for index, indication in enumerate(green) if indication == "G"]
        request_indices = [internal.index(link["via"]) for link in active]
        for first, second in combinations(request_indices, 2):
            assert requests[first][second] == requests[second][first] == "0"
        red_lanes = {f"{link['from']}_{link['fromLane']}" for index, link in connections.items() if green[index] == "r"}
        served_lanes = set(network.lanes) - red_lanes
        assert tuple(lane_indices) == tuple(i for i, lane in enumerate(network.lanes) if lane in served_lanes)
        served.update(request_indices)
    assert served == set(range(len(requests)))
    assert {index for lane_indices in network.served_lanes for index in lane_indices} == set(range(len(network.lanes)))

    phases = root.findall(f"tlLogic[@id='{network.tls}']/phase")
    states = [phase.attrib["state"] for phase in phases]
    assert [phase.attrib["duration"] for phase in phases] == ["24", "3", "3"] * (len(phases) // 3)
    assert set(states[::3]) <= set(network.greens)
    assert all("G" in indications for indications in zip(*states[::3], strict=True))
    assert {lane for stage in states[::3] for lane in network.served_lanes[network.greens.index(stage)]} == set(
        range(len(network.lanes))
    )
    assert states[1::3] == [green.replace("G", "y") for green in states[::3]]
    assert states[2::3] == ["r" * len(connections)] * len(states[::3])


@pytest.mark.parametrize("scenario", JUNCTIONS)
def test_seeded_routes_preserve_cardinal_departures_and_cover_movements(tmp_path, scenario):
    junction = JUNCTIONS[scenario]
    names = {arm.name for arm in junction.approaches}
    demand = PROFILES["balanced"]
    path, repeat = tmp_path / "routes.xml", tmp_path / "repeat.xml"
    count = write_routes(path, scenario, demand, 23, 1200)
    assert write_routes(repeat, scenario, demand, 23, 1200) == count
    assert repeat.read_bytes() == path.read_bytes()
    root = ET.parse(path).getroot()
    routes = {route.attrib["id"]: route.attrib["edges"] for route in root.findall("route")}
    assert routes == {f"{arm.name}_{move.destination}": f"i{arm.name} o{move.destination}"
                      for arm in junction.approaches for move in arm.movements}
    vehicles = root.findall("vehicle")
    assert count == len(vehicles)
    assert {vehicle.attrib["route"] for vehicle in vehicles} == set(routes)
    departures = [(int(vehicle.attrib["depart"]), vehicle.attrib["route"].split("_")[0])
                  for vehicle in vehicles]
    assert [second for second, _ in departures] == sorted(second for second, _ in departures)
    assert [(second, name) for second, name in departures if name != "NE"] == [
        (second, name) for second, name in iter_departures(demand, 23, 1200) if name in names
    ]
    if "NE" in names:
        assert any(name == "NE" for _, name in departures)


@pytest.mark.parametrize("scenario", JUNCTIONS)
def test_every_route_completes_in_sumo(tmp_path, monkeypatch, scenario):
    pytest.importorskip("sumo")
    pytest.importorskip("libsumo")
    monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")
    network = tmp_path / "network.net.xml"
    network.write_bytes(build_junction(scenario).xml)
    routes = tmp_path / "demand.rou.xml"
    scheduled = write_routes(routes, scenario, PROFILES["balanced"], seed=23, duration=1200)
    connection = _start_connection([
        _sumo_binary(), "--net-file", str(network), "--route-files", str(routes),
        "--no-step-log", "true", "--time-to-teleport", "-1", "--seed", "23",
    ])
    arrived = 0
    try:
        for _ in range(2400):
            connection.simulationStep()
            assert connection.simulation.getCollidingVehiclesNumber() == 0
            arrived += connection.simulation.getArrivedNumber()
            if connection.simulation.getMinExpectedNumber() == 0:
                break
        assert arrived == scheduled
    finally:
        connection.close()
