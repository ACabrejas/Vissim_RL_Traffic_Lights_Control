import os
import shutil
from importlib.resources import files
from importlib.util import find_spec
from xml.etree import ElementTree as ET

import pytest

from examples.build_network import validate_signals
from junctionrl.control import TwoStageTiming
from junctionrl.demand import APPROACHES, DemandProfile, iter_departures
from junctionrl.experiment import evaluate
from junctionrl.scenarios import SCENARIOS
from junctionrl.sumo import AXES, SingleCross, _write_routes


EMPTY = DemandProfile(((0,),) * 4)
FULL = DemandProfile(((3600,),) * 4)
GEOMETRY = {
    "single_cross": (1000, (1, 1, 1, 1)),
    "short_blocks": (150, (1, 1, 1, 1)),
    "right_turns": (1000, (1, 1, 1, 1)),
    "arterial_lanes": (1000, (2, 1, 2, 1)),
}
GREEN_STATES = {
    "single_cross": ("GrGr", "rGrG"),
    "short_blocks": ("GrGr", "rGrG"),
    "right_turns": ("GGrrGGrr", "rrGGrrGG"),
    "arterial_lanes": ("GGrGGr", "rrGrrG"),
}
requires_sumo = pytest.mark.skipif(
    find_spec("traci") is None
    or (find_spec("sumo") is None and shutil.which("sumo") is None)
    or (os.getenv("RL_TSC_BACKEND", "libsumo" if os.name == "nt" else "traci") == "libsumo"
        and find_spec("libsumo") is None),
    reason="install the optional SUMO extra to run real-simulator tests",
)


@pytest.mark.parametrize("name", SCENARIOS)
def test_packaged_geometry_and_nonconflicting_signal_links(name):
    scenario = SCENARIOS[name]
    resource = files("junctionrl").joinpath("data", scenario.network_filename)
    with resource.open("rb") as stream:
        network = ET.parse(stream)
    validate_signals(network, scenario)
    assert scenario.signals["green"] == GREEN_STATES[name]
    length, counts = GEOMETRY[name]
    cross = network.find("junction[@id='cross']")
    x, y = float(cross.attrib["x"]), float(cross.attrib["y"])
    offsets = [(0, length), (length, 0), (0, -length), (-length, 0)]
    for approach, (dx, dy), count in zip(APPROACHES, offsets, counts, strict=True):
        junction = network.find(f"junction[@id='{approach}']")
        assert (float(junction.attrib["x"]), float(junction.attrib["y"])) == (x + dx, y + dy)
        for direction in "io":
            assert len(network.findall(f"edge[@id='{direction}{approach}']/lane")) == count


def test_departures_and_turn_selection_are_paired(tmp_path):
    seed, duration = 103, 1000
    departures = list(iter_departures(FULL, seed, duration))
    for name, scenario in SCENARIOS.items():
        path = tmp_path / f"{name}.rou.xml"
        assert _write_routes(path, seed, duration, FULL, scenario) == (2000, 2000)
        routes = ET.parse(path)
        edges = {route.attrib["id"]: route.attrib["edges"].split() for route in routes.findall("route")}
        vehicles = routes.findall("vehicle")
        actual = [(int(vehicle.attrib["depart"]), edges[vehicle.attrib["route"]][0][1:])
                  for vehicle in vehicles]
        assert actual == departures
        assert [vehicle.attrib["id"] for vehicle in vehicles] == [f"v{i}" for i in range(len(departures))]
        through = {"N": "S", "E": "W", "S": "N", "W": "E"}
        right = {"N": "W", "E": "N", "S": "E", "W": "S"}
        for approach in APPROACHES:
            assert edges[approach] == [f"i{approach}", f"o{through[approach]}"]
            if name == "right_turns":
                assert edges[f"{approach}_right"] == [f"i{approach}", f"o{right[approach]}"]
        turns = [vehicle for vehicle in vehicles if vehicle.attrib["route"].endswith("_right")]
        if name == "right_turns":
            assert len(turns) / len(departures) == pytest.approx(0.25, abs=0.025)
            duplicate = tmp_path / "repeated.rou.xml"
            _write_routes(duplicate, seed, duration, FULL, scenario)
            assert duplicate.read_bytes() == path.read_bytes()
        else:
            assert not turns


@requires_sumo
@pytest.mark.parametrize("name", SCENARIOS)
@pytest.mark.parametrize("duration", [4, 6])
def test_observed_signals_and_partial_clearance(name, duration):
    samples = []

    def record(sample):
        state = episode._connection.trafficlight.getRedYellowGreenState("cross")
        samples.append((sample.stage, sample.indication, state))

    timing = TwoStageTiming(amber_s=2, all_red_s=3)
    with SingleCross(seed=1, duration=duration, scenario=name, timing=timing,
                     demand=EMPTY, on_sample=record) as episode:
        assert episode.step(1).done
        metrics = episode.metrics(detailed=True)

    north_south, east_west = GREEN_STATES[name]
    amber = north_south.replace("G", "y")
    all_red = "r" * len(north_south)
    expected = [(0, "amber", amber)] * 2 + [(0, "all_red", all_red)] * 3
    expected.append((1, "green", east_west))
    assert samples == expected[:duration]
    assert metrics["green_seconds_by_axis"] == dict(zip(AXES, (0, int(duration == 6)), strict=True))
    assert metrics["arrived"] == metrics["inserted"] == metrics["scheduled"] == 0
    assert metrics["mean_queue_vehicles"] == 0
    assert metrics["mean_arrival_time_loss_s"] is None


@requires_sumo
@pytest.mark.parametrize("name", SCENARIOS)
def test_queues_lanes_and_horizon_metrics_reconcile(name):
    duration = 250
    lanes = SCENARIOS[name].lanes_by_approach
    queued_seconds = [0] * 4
    halting_lanes = set()

    def record(sample):
        halting = {lane: episode._connection.lane.getLastStepHaltingNumber(lane)
                   for approach in lanes for lane in approach}
        assert sample.queues == tuple(sum(halting[lane] for lane in approach) for approach in lanes)
        halting_lanes.update(lane for lane, count in halting.items() if count)
        for index, count in enumerate(sample.queues):
            queued_seconds[index] += count

    with SingleCross(seed=7, duration=duration, scenario=name, demand=FULL, on_sample=record) as episode:
        while not episode.step(1).done:
            pass
        metrics = episode.metrics(detailed=True)
        trips = ET.parse(episode._tripinfo).findall("tripinfo")

    assert metrics["scheduled"] == duration * 4
    assert metrics["arrived"] < metrics["inserted"] < metrics["scheduled"]
    if name == "arterial_lanes":
        assert {"iN_1", "iS_1"} <= halting_lanes
        assert {"iN_1", "iS_1"} <= {trip.attrib["departLane"] for trip in trips}
    for offset, axis in enumerate(AXES):
        result = metrics["by_axis"][axis]
        assert result["scheduled"] == duration * 2
        assert result["mean_queue_vehicles"] == sum(queued_seconds[offset::2]) / duration
        departed = {lane for approach in lanes[offset::2] for lane in approach}
        assert result["inserted"] == sum(trip.attrib["departLane"] in departed for trip in trips)
    for key in ("scheduled", "arrived", "inserted", "mean_queue_vehicles", "vehicle_wait_s",
                "vehicle_time_loss_s"):
        assert sum(axis[key] for axis in metrics["by_axis"].values()) == pytest.approx(metrics[key])


@requires_sumo
def test_gymnasium_forwards_scenario():
    pytest.importorskip("gymnasium")
    from junctionrl.gymnasium_env import SingleCrossEnv

    parameters = dict(duration=100, scenario="short_blocks", demand=FULL, detailed=True)
    env = SingleCrossEnv(**parameters)
    try:
        env.reset(options={"sumo_seed": 7})
        done = False
        while not done:
            _, _, done, _, info = env.step(0)
    finally:
        env.close()
    expected = evaluate(lambda observation: 0, seed=7, **parameters)
    assert expected["arrived"] > 0
    assert info["traffic_metrics"] == expected


def test_invalid_scenario_is_rejected_before_start():
    with pytest.raises(ValueError, match="scenario must be one of"):
        SingleCross(seed=1, scenario="missing")
