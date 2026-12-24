import os
import shutil
from importlib.util import find_spec
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from junctionrl.corridor import Corridor, SCENARIOS, SPEED_M_S, _write_routes, mean_rates
from junctionrl.demand import PROFILES, DemandProfile, iter_departures


@pytest.fixture(params=("default", "libsumo") if os.name != "nt" else ("default",))
def sumo_backend(request, monkeypatch):
    traci = pytest.importorskip("traci")
    if find_spec("sumo") is None and shutil.which("netconvert") is None:
        pytest.skip("Install the SUMO extra to run corridor simulations.")
    if request.param == "libsumo" or os.name == "nt":
        pytest.importorskip("libsumo")
        monkeypatch.setattr(traci, "start", lambda *a, **kw: pytest.fail("started TraCI"))
    if request.param == "default":
        monkeypatch.delenv("RL_TSC_BACKEND", raising=False)
    else:
        monkeypatch.setenv("RL_TSC_BACKEND", request.param)


def test_departure_schedules_pair_seeds_and_preserve_existing_boundary_streams(tmp_path):
    def schedule(path, count, seed):
        streams = ("N", "S", *(f"{side}{j}" for j in range(count) for side in ("E", "W")))
        _write_routes(path, tuple((stream, ("in", "out")) for stream in streams),
                      PROFILES["tidal"], seed, 600, count)
        entries = ET.parse(path).getroot().findall("vehicle")
        return {stream: tuple(int(entry.attrib["depart"]) for entry in entries
                              if entry.attrib["route"] == stream) for stream in streams}

    pair = schedule(tmp_path / "pair.xml", 2, 1001)
    assert pair == schedule(tmp_path / "repeat.xml", 2, 1001)
    assert pair != schedule(tmp_path / "different-seed.xml", 2, 1002)
    arterial = schedule(tmp_path / "arterial.xml", 3, 1001)
    assert {key: arterial[key] for key in pair} == pair
    assert pair["E0"] != pair["E1"]
    assert pair["W0"] != pair["W1"]
    for approach in ("N", "S"):
        expected = tuple(second for second, direction in iter_departures(PROFILES["tidal"], 1001, 600)
                         if direction == approach)
        assert pair[approach] == expected


def test_rates_and_input_validation():
    assert mean_rates("tee", "arterial") == ((0, 156, 624, 156),)
    assert mean_rates("arterial3", "arterial") == ((624, 156, 624, 156),) * 3
    for values in ({"scenario": "unknown"}, {"demand": "unknown"}, {"duration": 0},
                   {"spacing": 24}, {"spacing": float("inf")}, {"seed": -1},
                   {"scenario": "tee", "spacing": 180}):
        with pytest.raises(ValueError):
            Corridor(**values)


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_layouts_apply_safe_signals_and_serve_every_approach(sumo_backend, scenario):
    cycle = ("G0",) * 25 + ("Y0",) * 3 + ("R",) * 2 + ("G1",) * 25 + ("Y1",) * 3 + ("R",) * 2
    expected = dict(zip(
        ("G0", "Y0", "G1", "Y1", "R"),
        ("rGr", "ryr", "GrG", "yry", "rrr") if scenario == "tee" else
        ("GrGr", "yryr", "rGrG", "ryry", "rrrr"),
    ))
    counts = {"tee": 37, "pair": 90, "arterial3": 105, "short_pair": 90}
    with Corridor(scenario=scenario, duration=180) as env:
        with pytest.raises(ValueError, match="indications"):
            env.advance(("invalid",) * env.count)
        assert env.time == 0
        for second in range(env.duration):
            indication = cycle[second % len(cycle)]
            env.advance((indication,) * env.count)
            assert env.time == second + 1
            for junction in env._network.junctions:
                assert env._connection.trafficlight.getRedYellowGreenState(junction) == expected[indication]
        for north, east, south, west in env._network.incoming:
            for lane in (north, east, south, west):
                if lane is not None:
                    assert env._connection.lane.getMaxSpeed(lane) == SPEED_M_S
        if scenario == "tee":
            assert env.queues[0][0] == env.downstream[0][0] == 0
            assert env.spacing == 0
            assert env.positions() == {}
            assert env.stop_lines == ()
        else:
            assert env.stop_lines == pytest.approx(tuple(172.8 + j * env.spacing for j in range(env.count)))
            assert all(vehicle.startswith("N.") and 0 <= distance <= 2 * 180 + (env.count - 1) * env.spacing
                       for vehicle, distance in env.positions().items())
        metrics = env.metrics()
        assert metrics["scheduled"] == counts[scenario]
        assert 0 < metrics["arrived"] <= metrics["inserted"] <= metrics["scheduled"]
        assert all(metrics["arrived_by_stream"].values())
        assert metrics["teleports"] == 0
        assert metrics["stops"] > 0
        assert metrics["mean_arrival_travel_time_s"] > 0


def test_short_link_reports_receiving_queue_and_spillback(sumo_backend):
    demand = DemandProfile(((3600,), (0,), (0,), (0,)))
    with Corridor(scenario="short_pair", demand=demand, duration=140) as env:
        queue_seconds = 0
        samples = []
        for _ in range(env.duration):
            env.advance(("G0", "R"))
            assert env.downstream[0][0] == env.queues[1][0]
            assert env.downstream[1][2] == env.queues[0][2] == 0
            queue_seconds += sum(map(sum, env.queues))
            samples.append(env.positions())
        observed = {vehicle for sample in samples for vehicle in sample}
        assert observed and any(distance > env.stop_lines[0]
                                for sample in samples for distance in sample.values())
        for vehicle in observed:
            track = [sample[vehicle] for sample in samples if vehicle in sample]
            assert track == sorted(track)
        with pytest.raises(RuntimeError, match="final second"):
            env.advance(("G0", "R"))
        metrics = env.metrics()
        assert metrics["mean_queue_vehicles"] == queue_seconds / env.duration
        assert metrics["scheduled"] == 140
        assert metrics["inserted"] < 140
        assert metrics["mean_side_queue_vehicles"] == metrics["arrived"] == metrics["teleports"] == 0
        assert 0 < metrics["blocked_internal_link_seconds"] <= env.duration


def test_custom_spacing_and_cleanup_after_exception(sumo_backend, monkeypatch):
    env = Corridor(spacing=95.5, duration=2)
    with pytest.raises(ValueError, match="body failed"):
        with env:
            assert env.stop_lines == pytest.approx((172.8, 268.3))
            with pytest.raises(RuntimeError, match="final second"):
                env.metrics()
            raise ValueError("body failed")
    assert not Path(env._directory.name).exists()

    failed = Corridor(duration=1)

    def fail_initial_signal(_signals):
        assert failed._connection is not None
        raise RuntimeError("setup failed")

    monkeypatch.setattr(failed, "_set_signals", fail_initial_signal)
    with pytest.raises(RuntimeError, match="setup failed"):
        with failed:
            pytest.fail("entered a broken episode")
    assert not Path(failed._directory.name).exists()

    with Corridor(duration=1) as next_env:
        next_env.advance(("R", "R"))
        assert next_env.metrics()["teleports"] == 0
