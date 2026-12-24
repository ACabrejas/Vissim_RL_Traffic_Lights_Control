"""Software checks on synthetic data and short, seeded SUMO runs."""

import pytest

from junctionrl.dataset import Dataset, DatasetWriter


def _row(i=0):
    return dict(time_s=i, duration_s=1, observation=[i], next_observation=[i+1],
                action=0, reward=-1.0, executed=[[1, ["Gr"]]], terminated=i == 1, truncated=False)


def test_atomic_resumption_and_corruption(tmp_path):
    writer = DatasetWriter(tmp_path, {"scenario": "test"})
    rows = [_row(), _row(1)]
    assert writer.write_episode("A", rows, seed=1)
    partial = tmp_path / ".episode.partial"
    partial.write_bytes(b"incomplete")
    assert Dataset(tmp_path).validate()["transitions"] == 2
    assert not writer.write_episode("A", rows, seed=1)
    assert writer.write_episode("B", rows, seed=2)
    assert not partial.exists()
    with pytest.raises(ValueError, match="Conflicting"):
        writer.write_episode("A", rows, seed=2)
    with pytest.raises(ValueError, match="metadata"):
        DatasetWriter(tmp_path, {"scenario": "different"})
    path = next(tmp_path.glob("*.episode"))
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(ValueError, match="Checksum"):
        Dataset(tmp_path).validate()


@pytest.mark.parametrize("key,value", [
    ("duration_s", 0), ("reward", float("nan")), ("time_s", -1),
    ("next_observation", [123]), ("terminated", True),
])
def test_invalid_trajectory(tmp_path, key, value):
    with pytest.raises(ValueError):
        DatasetWriter(tmp_path, {}).write_episode("A", [dict(_row(), **{key: value}), _row(1)], seed=5)
    assert not Dataset(tmp_path).ids()


def test_budget(tmp_path):
    import random
    writer = DatasetWriter(tmp_path, {}, byte_limit=65536)
    row = dict(_row(1), bulk=random.Random(0).randbytes(50000).hex())
    with pytest.raises(ValueError, match="limit"):
        writer.write_episode("A", [row], seed=5)
    assert not Dataset(tmp_path).ids()


@pytest.mark.parametrize("name", ["single_cross", "pair", "protected_cross"])
@pytest.mark.parametrize("controller", ["fixed", "queue", "random"])
def test_mixed_collection(tmp_path, name, controller):
    pytest.importorskip("gymnasium")
    pytest.importorskip("traci")
    from junctionrl.collection import collect
    from junctionrl.reward_catalog import score_reward

    args = dict(scenario=name, duration=121, composition="mixed_urban",
                pedestrians=240, controller=controller, profile="diagnostic")
    first = collect(tmp_path, **args)
    assert collect(tmp_path, **args) == first
    data = Dataset(tmp_path)
    header, rows = next(data.episodes())
    assert header["seed"] == 1001 and rows[-1]["terminated"]
    assert first["simulated_seconds"] == 121
    for row in rows:
        m = row["measurements"]
        assert m["queue_seconds"] == sum(map(sum, row["queue_trace"]))
        assert m["queue_total_squared_seconds"] == sum(sum(t)**2 for t in row["queue_trace"])
        assert m["queue_squared_seconds"] == sum(q*q for t in row["queue_trace"] for q in t)
        assert row["duration_s"] == sum(length for length, _ in row["executed"])
        assert score_reward(data.metadata["reward"], m) == pytest.approx(row["reward"])


@pytest.mark.parametrize(("scenario", "initial_stage", "expected_mask"), [
    ("single_cross", 0, [True, True]),
    ("protected_cross", 2, [False, False, True, False, False, False, False, False]),
    ("pair", 0, [True, False, True, False]),
])
def test_initial_decision_interfaces(scenario, initial_stage, expected_mask):
    pytest.importorskip("gymnasium")
    pytest.importorskip("traci")
    from junctionrl.collection import _constraints
    from junctionrl.experiments.traffic import queue_baseline
    from junctionrl.simulators.sumo import make_env

    with make_env(scenario, duration=7) as env:
        state, _ = env.reset(options={"sumo_seed": 7})
        constraints = env.decision_constraints()
        assert _constraints(env) == constraints
        assert len(constraints) == (2 if scenario == "pair" else 1)
        assert all(row["stage"] == initial_stage and row["green"] == 0 for row in constraints)
        assert env.request_mask() == expected_mask
        assert env.action_space.contains(queue_baseline(env, state))


def test_parameterised_reward(tmp_path):
    pytest.importorskip("gymnasium")
    pytest.importorskip("traci")
    from junctionrl.collection import collect
    from junctionrl.reward_catalog import score_reward

    collect(tmp_path, scenario="protected_cross", duration=150, pedestrians=600,
            reward="modal_average_speed_wait", reward_parameters={"max_wait_seconds": 40})
    data = Dataset(tmp_path)
    _, rows = next(data.episodes())
    assert sum(r["measurements"]["pedestrian_throughput"] for r in rows) > 0
    for row in rows:
        assert row["reward"] == score_reward(data.metadata["reward"], row["measurements"],
                                             **data.metadata["reward_parameters"])


def test_vehicle_stream(tmp_path):
    from junctionrl.fleet import assign_fleet
    from xml.etree import ElementTree as ET
    route = tmp_path / "test.xml"
    vehicles = [{"id": str(i), "depart": str(i)} for i in range(200)]
    document = ET.Element("routes")
    for attributes in vehicles:
        ET.SubElement(document, "vehicle", attributes)
    xml = ET.tostring(document)
    route.write_bytes(xml)
    assign_fleet(route, "cars", 14)
    assert route.read_bytes() == xml
    assign_fleet(route, "mixed_urban", 14)
    result = ET.parse(route).findall("vehicle")
    assert {v.attrib.pop("type") for v in result} == {"delivery", "bus", "passenger", "truck"}
    assert [v.attrib for v in result] == vehicles
    for invalid in ({"bus": 1.1}, {"bus": False}, {"car": 1}, "unknown"):
        with pytest.raises(ValueError):
            assign_fleet(route, invalid, 1)


def test_archive_only_includes_committed_data(tmp_path):
    from zipfile import ZipFile
    from hashlib import sha256
    writer = DatasetWriter(tmp_path, {})
    writer.write_episode("E", [_row(), _row(1)], seed=1)
    (tmp_path / "unrelated.txt").write_text("ignore")
    data = Dataset(tmp_path)
    with pytest.raises(ValueError):
        data.archive(tmp_path / "small.zip", byte_limit=1)
    target = data.archive(tmp_path / "archive.zip")
    with ZipFile(target) as archive:
        assert len(archive.namelist()) == 3
        for line in archive.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split()
            assert sha256(archive.read(name)).hexdigest() == digest
    with pytest.raises(FileExistsError):
        data.archive(target)

def test_downstream_fraction_matches_occupied_length(monkeypatch):
    pytest.importorskip("gymnasium")
    sim = pytest.importorskip("libsumo")
    monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")
    from junctionrl.junction_env import JunctionEnv
    from junctionrl.measurements import MeasuredEnv

    with MeasuredEnv(JunctionEnv("protected_cross", duration=120, decision_s=1),
                     reward="downstream_occupancy") as env:
        env.reset(options={"sumo_seed": 40})
        for _ in range(120):
            _, reward, _, _, info = env.step(1)
            fractions = info["measurements"]["downstream_occupancy"]
            assert reward == pytest.approx(-sum(fractions))
            for lane, value in zip(env.outgoing, fractions, strict=True):
                vehicles = sim.lane.getLastStepVehicleIDs(lane)
                if len(vehicles) == 1:
                    car = vehicles[0]
                    length = sim.vehicle.getLength(car)
                    if sim.vehicle.getLanePosition(car) > length:
                        assert value == pytest.approx(length / sim.lane.getLength(lane))
                        return
    pytest.fail("No isolated vehicle reached an outgoing lane")


def test_legacy_occupancy_run_cannot_change_scale_on_resume(monkeypatch):
    pytest.importorskip("stable_baselines3")
    from junctionrl.experiments import runner

    config = {"training": {}, "environment": {"reward": "downstream_occupancy"}}
    legacy = {"runtime": {}, "config": config}
    monkeypatch.setattr(runner, "manifest", lambda run: legacy)
    with pytest.raises(ValueError, match="occupancy scale"):
        runner._continuation_config(None)
    config["environment"]["reward"] = "queue"
    assert runner._continuation_config(None) == config
    config["training"]["recording"] = {"profile": "diagnostic"}
    with pytest.raises(ValueError, match="occupancy scale"):
        runner._continuation_config(None)
    legacy["runtime"]["lane_occupancy_unit"] = "fraction"
    assert runner._continuation_config(None) == config
