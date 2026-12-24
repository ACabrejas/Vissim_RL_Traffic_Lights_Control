import random

import pytest

from junctionrl.control import TwoStageTiming
from junctionrl.demand import DEMAND, PROFILES, DemandProfile, iter_departures
from junctionrl.experiment import actuated, evaluate
from junctionrl.sumo import AXES, Observation, SingleCross


def test_balanced_keeps_the_legacy_arrival_stream():
    seed, duration = 103, 359
    rng = random.Random(seed)
    expected = [
        (second, approach)
        for second in range(duration)
        for approach in ("N", "E", "S", "W")
        if rng.random() < DEMAND[second * len(DEMAND) // duration] / 3600
    ]
    assert list(iter_departures(PROFILES["balanced"], seed, duration)) == expected


def test_demand_resolves_bins_and_approaches():
    profile = DemandProfile(((3600, 0), (0, 3600), (0, 0), (3600, 3600)))
    assert list(iter_departures(profile, 7, 3)) == [
        (0, "N"), (0, "W"), (1, "N"), (1, "W"), (2, "E"), (2, "W"),
    ]


def test_green_limit_truncates_an_extension_and_then_switches():
    timing = TwoStageTiming(minimum_green_s=6, extension_s=4, maximum_green_s=8)
    assert timing.adaptive(0, 0, green_age_s=6)[0].seconds == 2
    assert [(i.stage, i.indication, i.seconds) for i in timing.adaptive(0, 0, green_age_s=8)] == [
        (0, "amber", 3), (1, "green", 6),
    ]
    with pytest.raises(ValueError, match="maximum_green_s"):
        TwoStageTiming(minimum_green_s=6, maximum_green_s=5)


def test_actuated_yields_to_demand_after_discharge_or_extended_green():
    assert actuated(Observation((0, 1, 0, 0), 0, 6)) == 1
    assert actuated(Observation((1, 4, 0, 0), 0, 6)) == 0
    assert actuated(Observation((1, 4, 0, 0), 0, 15)) == 1
    assert actuated(Observation((0, 0, 0, 0), 1, 20)) == 1


def test_detailed_metrics_reconcile_with_samples_and_aggregate():
    pytest.importorskip("traci")
    samples = []
    with SingleCross(
        seed=7, duration=120, demand=PROFILES["arterial"],
        timing=TwoStageTiming(maximum_green_s=8, all_red_s=2), on_sample=samples.append,
    ) as env:
        while not env.step(env.stage).done:
            pass
        metrics = env.metrics(detailed=True)
        compact = env.metrics()
    assert {key: metrics[key] for key in compact} == compact
    for key in ("scheduled", "arrived", "inserted", "mean_queue_vehicles", "vehicle_wait_s"):
        assert sum(axis[key] for axis in metrics["by_axis"].values()) == pytest.approx(metrics[key])
    green_stages = [sample.stage for sample in samples if sample.indication == "green"]
    assert metrics["stage_switches"] == sum(a != b for a, b in zip(green_stages, green_stages[1:]))
    for index, axis in enumerate(AXES):
        assert metrics["green_seconds_by_axis"][axis] == green_stages.count(index)
        assert metrics["max_occupied_red_s_by_axis"][axis] <= 18


def test_evaluate_passes_named_profile_and_metrics_mode():
    pytest.importorskip("traci")
    metrics = evaluate(actuated, seed=10, duration=35, demand=PROFILES["overnight"], detailed=True)
    assert metrics["scheduled"] == len(list(iter_departures(PROFILES["overnight"], 10, 35)))
    assert set(metrics["by_axis"]) == set(AXES)
