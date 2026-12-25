"""Signal evidence follows the applied indications without querying SUMO."""
from types import SimpleNamespace

import pytest

pytest.importorskip("gymnasium")
pytest.importorskip("numpy")
pytest.importorskip("traci")

from junctionrl import junction_env
from junctionrl.stages import StageTiming


def _environment(monkeypatch, *, duration):
    network = SimpleNamespace(
        greens=("Gr", "rG"), stage_names=("north", "east"), served_lanes=((0,), (1,)),
        lanes=("north", "east"), pedestrians=(), tls="test", xml=b"<net/>",
    )
    monkeypatch.setattr(junction_env, "build_junction", lambda *args: network)
    env = junction_env.JunctionEnv(
        duration=duration, decision_s=6, stage_indices=(0, 1),
        timing=StageTiming(minimum_green_s=6, amber_s=3, all_red_s=3, maximum_green_s=6),
    )
    actual = []
    signal = [None]

    def set_state(tls, state):
        assert tls == "test"
        signal[0] = state

    def connection(args):
        return SimpleNamespace(
            trafficlight=SimpleNamespace(setRedYellowGreenState=set_state),
            simulationStep=lambda: actual.append(signal[0]),
            lane=SimpleNamespace(subscribe=lambda *_: None,
                                 getAllSubscriptionResults=lambda: {"north": {20: 1}, "east": {20: 2}}),
            simulation=SimpleNamespace(getStartingTeleportNumber=lambda: 0, getCollidingVehiclesNumber=lambda: 0),
            close=lambda: None,
        )

    monkeypatch.setattr(junction_env, "_sumo_binary", lambda: "mock-sumo")
    monkeypatch.setattr(junction_env, "_start_connection", connection)
    env.reset(options={"sumo_seed": 17})
    env._halt = 20
    env._tripinfo.write_text("<tripinfos/>", encoding="utf-8")
    return env, actual


def _expand(execution):
    return [interval["state"] for interval in execution["intervals"]
            for _ in range(interval["duration_s"])]


def test_minimum_green_clearance_forced_change_and_short_hold(monkeypatch):
    env, actual = _environment(monkeypatch, duration=20)
    try:
        initial, switch, minimum, final = [env.step(action) for action in (1, 0, 0, 0)]
        starts = [value[4]["signal_execution"] for value in (initial, switch, minimum, final)]
        assert starts[0]["requested_stage"] == 1
        assert starts[0]["immediately_feasible_stages"] == [0]
        assert starts[0]["committed_stage"] == 0
        assert starts[1]["requested_stage"] == 0
        assert starts[1]["committed_stage"] == 1
        assert starts[1]["forced_changes"] == 1
        assert [row["phase"] for row in starts[1]["intervals"]] == ["amber", "all_red"]
        assert starts[2]["immediately_feasible_stages"] == [1]
        assert starts[2]["forced_changes"] == 0
        assert starts[3]["committed_stage"] == 0
        assert starts[3]["forced_changes"] == 0
        assert [state for info in starts for state in _expand(info)] == actual
        assert actual == ["Gr"] * 6 + ["yr"] * 3 + ["rr"] * 3 + ["rG"] * 6 + ["ry"] * 2
        assert final[1:4] == (-6.0, True, False)
        service = final[4]["traffic_metrics"]["signal_service"]
        assert service["observed_seconds"] == 20
        assert service["decisions"] == 4
        assert service["forced_changes"] == 1
        assert service["green_seconds_by_link"] == [6, 6]
        assert service["seconds_by_phase"] == {"green": 12, "amber": 5, "all_red": 3}
    finally:
        env.close()


def test_pedestrian_override_uses_applied_state_and_neutral_stage(monkeypatch):
    env, actual = _environment(monkeypatch, duration=12)
    try:
        service = SimpleNamespace(_phase="walk", _last_states={"test": "rr"}, sample=lambda _: None)

        def advance(conn):
            conn.trafficlight.setRedYellowGreenState("test", "rr")
            return True

        service.advance = advance
        env._pedestrian_service = service
        _, reward, done, _, info = env.step(1)
        execution = info["signal_execution"]
        assert execution["feasibility_scope"] == "vehicle_clock"
        assert execution["intervals"] == [dict(duration_s=6, phase="pedestrian_walk", stage=None, state="rr")]
        assert _expand(execution) == actual
        assert execution["forced_changes"] == 0
        assert env.clock.green_age_s == 0
        assert reward == -18 and not done
    finally:
        env.close()
