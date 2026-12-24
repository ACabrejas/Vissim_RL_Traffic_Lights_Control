import pytest

from examples.uxsim_cross import run
from junctionrl.control import TwoStageTiming
from junctionrl.demand import PROFILES, iter_departures
from junctionrl.rewards import queue_sum


def test_uxsim_uses_real_halted_queues_and_shared_demand():
    pytest.importorskip("uxsim")
    samples = []
    seed, duration = 1001, 160
    demand = PROFILES["arterial"]
    metrics = run(seed=seed, duration=duration, demand=demand, on_sample=samples.append)
    assert metrics["scheduled"] == len(list(iter_departures(demand, seed, duration)))
    assert 0 < metrics["arrived"] <= metrics["scheduled"]
    assert [sample.time for sample in samples] == list(range(1, duration + 1))
    total_reward = sum(queue_sum(sample.queues) for sample in samples)
    assert total_reward < 0
    assert metrics["queue_reward_vehicle_seconds"] == total_reward
    assert metrics["mean_queue_vehicles"] == -total_reward / duration


def test_fixed_signal_plan_and_scheduled_count_match_sumo():
    pytest.importorskip("uxsim")
    pytest.importorskip("traci")
    from junctionrl.sumo import SingleCross

    uxsim_trace, sumo_trace = [], []
    seed, duration = 1001, 89
    demand = PROFILES["tidal"]
    timing = TwoStageTiming(fixed_green_s=14, amber_s=3, all_red_s=2)
    metrics = run(
        seed=seed, duration=duration, timing=timing, demand=demand, on_sample=uxsim_trace.append,
    )
    with SingleCross(
        seed=seed, duration=duration, timing=timing, demand=demand, on_sample=sumo_trace.append,
    ) as env:
        while not env.fixed_step().done:
            pass
        assert metrics["scheduled"] == env.metrics()["scheduled"]

    assert [(s.time, s.stage, s.indication) for s in uxsim_trace] == [
        (s.time, s.stage, s.indication) for s in sumo_trace
    ]
