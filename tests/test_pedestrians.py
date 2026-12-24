"""Exercise walking routes and exclusive signals with the running SUMO simulator."""

import pytest

pytest.importorskip("gymnasium")
np = pytest.importorskip("numpy")

from junctionrl.corridor_env import CorridorEnv
from junctionrl.corridor_network import SCENARIOS as CORRIDORS
from junctionrl.gymnasium_env import SingleCrossEnv
from junctionrl.junction_env import JunctionEnv
from junctionrl.junctions import JUNCTIONS
from junctionrl.scenarios import SCENARIOS


@pytest.mark.parametrize("composition", ("cars", "mixed_urban"))
@pytest.mark.parametrize("scenario", (*SCENARIOS, *JUNCTIONS, *CORRIDORS))
def test_people_cross_with_exclusive_signals(scenario, composition):
    pytest.importorskip("libsumo")
    settings = dict(scenario=scenario, duration=300, pedestrians=540, composition=composition)
    if scenario in SCENARIOS:
        env = SingleCrossEnv(**settings)
    elif scenario in JUNCTIONS:
        env = JunctionEnv(**settings)
    else:
        env = CorridorEnv(**settings)
    observed = {}
    with env:
        env.reset(options={"sumo_seed": 42})
        simulation = getattr(env, "_simulation", env)
        service = simulation._pedestrian_service

        def inspect(conn, _queues):
            people = conn.person.getIDList()
            for junction in service.junctions:
                state = conn.trafficlight.getRedYellowGreenState(junction.tls)
                vehicle_state = [
                    light for light, walk in zip(state, junction.walk_state, strict=True) if walk == "r"
                ]
                if any(light == "G" for light, walk in zip(state, junction.walk_state, strict=True)
                       if walk == "G"):
                    assert set(vehicle_state) == {"r"}
                for person in people:
                    edge = conn.person.getRoadID(person)
                    if any(edge == cross.edge for cross in junction.crossings):
                        assert set(vehicle_state) == {"r"}
                        assert not any(conn.lane.getLastStepOccupancy(lane) > 1e-9
                                       for lane in junction.internal_lanes)
                        observed[person] = edge

        simulation.on_second = inspect
        for decision in range(100):
            if scenario in JUNCTIONS:
                action = env.baseline("fixed")
            elif scenario in CORRIDORS:
                action = np.full(CORRIDORS[scenario], (decision // 8) % 2, dtype=np.int64)
            else:
                action = (decision // 2) % 2
            _, _, done, truncated, info = env.step(action)
            assert not truncated
            if done:
                break

    assert done
    traffic = info["traffic_metrics"]
    person = traffic["pedestrians"]
    assert traffic["arrived"] > 0
    assert person["scheduled"] >= person["departed"] >= len(observed)
    assert len(observed) == person["entered_crossing"] >= person["completed_crossing"] >= person["arrived"] > 0
    assert person["unfinished"] == person["scheduled"] - person["arrived"]
    assert person["walk_phases"] > 0
    assert person["vehicle_person_collisions"] == person["vehicle_collisions"] == 0
    assert set(observed.values()) == {
        crossing.edge for junction in service.junctions for crossing in junction.crossings
    }


def test_seeded_pedestrians_preserve_vehicle_arrivals(tmp_path):
    from xml.etree import ElementTree as ET

    from junctionrl.junctions import build_junction, write_routes
    from junctionrl.demand import PROFILES
    from junctionrl.pedestrians import PedestrianService

    network = build_junction("urban_t", pedestrians=True)
    path = tmp_path / "routes.xml"

    def write(seed):
        write_routes(path, "urban_t", PROFILES["balanced"], 97, 150)
        vehicle_departures = ET.parse(path).getroot().findall("vehicle")
        service = PedestrianService(network.pedestrians, 540, seed, 150)
        service.write_routes(path)
        root = ET.parse(path).getroot()
        assert [v.attrib for v in vehicle_departures] == [v.attrib for v in root.findall("vehicle")]
        assert [int(e.get("depart")) for e in root if e.get("depart")] == sorted(
            int(e.get("depart")) for e in root if e.get("depart")
        )
        return path.read_bytes()

    assert write(139) == write(139)
    assert write(140) != write(139)


@pytest.mark.parametrize("kind", ("single_cross", "junction", "corridor"))
def test_pedestrian_service_waits_for_green_minimum_and_pauses_controller(kind):
    pytest.importorskip("libsumo")
    from junctionrl.control import TwoStageTiming
    from junctionrl.stages import StageTiming

    settings = dict(duration=100, pedestrians=900)
    if kind == "single_cross":
        minimum = 29
        env = SingleCrossEnv(**settings, timing=TwoStageTiming(minimum_green_s=minimum))
    elif kind == "junction":
        minimum = 29
        env = JunctionEnv(**settings, timing=StageTiming(minimum_green_s=minimum))
    else:
        minimum = 6
        env = CorridorEnv(**settings, scenario="pair")
    with env:
        env.reset(options={"sumo_seed": 42})
        simulation = getattr(env, "_simulation", env)
        service = simulation._pedestrian_service
        frozen = []
        before_walk = []

        def inspect(conn, _queues):
            if service._phase == "vehicle" and not service.walk_phases:
                before_walk[:] = service._green_seconds.values()
            elif service._phase in ("walk", "walk_clearance"):
                if kind == "single_cross":
                    frozen.append((simulation.stage, simulation._green_age))
                elif kind == "junction":
                    clock = simulation.clock
                    frozen.append((clock.stage, clock.green_age_s, clock.clearance_left_s))
                else:
                    bank = env._signals
                    frozen.append((bank.stages, bank.green_seconds, bank.amber_left, bank.all_red_left))

        simulation.on_second = inspect
        while not service.walk_phases:
            if kind == "corridor":
                # Change stages just before pedestrian demand can first be admitted.
                action = np.full(2, int(simulation.time >= 18), dtype=np.int64)
            else:
                action = 0
            _, _, done, _, _ = env.step(action)
            assert not done
        assert before_walk == [minimum] * len(service.junctions)
        while service._phase != "vehicle":
            _, _, done, _, _ = env.step(action)
            assert not done
        assert len(frozen) >= 10
        assert len(set(frozen)) == 1


def test_walk_defers_while_vehicle_tail_occupies_junction():
    from types import SimpleNamespace

    from junctionrl.pedestrian_network import Crossing, PedestrianJunction
    from junctionrl.pedestrians import PedestrianService

    states = []
    occupied = True
    conn = SimpleNamespace(
        lane=SimpleNamespace(getLastStepOccupancy=lambda lane: 0.1 if occupied else 0),
        trafficlight=SimpleNamespace(setRedYellowGreenState=lambda tls, state: states.append(state)),
    )
    junction = PedestrianJunction("x", "rG", (Crossing(":x_c0", "iN", "oN"),), 10, (":x_0_0",))
    service = PedestrianService((junction,), 360, 42, 100)
    service._waiting = True
    for _ in range(55):
        if not service.advance(conn):
            service.apply_vehicle_states(conn, {"x": "Gr"})
    assert service.deferred_walk_phases == 1
    assert service.walk_phases == 0
    assert "rG" not in states

    occupied = False
    for _ in range(30):
        if not service.advance(conn):
            service.apply_vehicle_states(conn, {"x": "Gr"})
    assert service.walk_phases == 1
    assert "rG" in states
