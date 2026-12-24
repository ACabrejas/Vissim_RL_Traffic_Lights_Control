import pytest


def test_uxsim_replay_exposed_without_loading_the_optional_simulator():
    from junctionrl.simulators.uxsim import run
    from examples.uxsim_cross import run as example

    assert run is example


def test_unique_sumo_scenario_names_and_factory():
    pytest.importorskip("gymnasium")
    pytest.importorskip("sumo")
    from junctionrl.simulators.sumo import (
        CORRIDORS, CROSSROADS, JUNCTIONS, CorridorEnv, JunctionEnv, SingleCrossEnv, make_env,
    )

    assert len(set(CORRIDORS) | set(CROSSROADS) | set(JUNCTIONS)) == 13
    for name, cls in (("protected_cross", JunctionEnv), ("pair", CorridorEnv),
                      ("single_cross", SingleCrossEnv)):
        with make_env(name, duration=60) as env:
            assert isinstance(env, cls)
    with pytest.raises(ValueError, match="Unknown SUMO"):
        make_env("missing")
