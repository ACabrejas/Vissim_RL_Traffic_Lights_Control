import pytest

from examples import corridor


def test_cycle_contains_both_clearances():
    expected = tuple(
        phase for stage in (0, 1)
        for phase in [(stage, "green")] * 25 + [(stage, "amber")] * 3 + [(stage, "all_red")] * 2
    )
    assert corridor.cycle_plan() == expected


def test_uxsim_runs_shifted_cycle_and_accounts_for_queues():
    pytest.importorskip("uxsim")
    duration = 125
    samples = []
    result = corridor.run(
        duration=duration, offset_s=corridor.TRAVEL_TIME_S,
        departures=corridor.departure_schedule(duration), on_sample=lambda *sample: samples.append(sample),
    )
    assert corridor.TRAVEL_TIME_S == corridor.LINK_LENGTH_M / corridor.SPEED_M_S == 15
    assert [second for second, _, _ in samples] == list(range(1, duration + 1))
    west_cycle = (0,) * 25 + (2,) * 5 + (1,) * 25 + (2,) * 5
    east_cycle = west_cycle[-15:] + west_cycle[:-15]
    for second, (west, east), _ in samples:
        assert west == west_cycle[(second - 1) % 60]
        assert east == east_cycle[(second - 1) % 60]
    assert result["queue_vehicle_seconds_by_approach"] == {
        approach: sum(queues[index] for _, _, queues in samples)
        for index, approach in enumerate(corridor.APPROACHES)
    }
    assert result["mean_queue_vehicles"] == sum(sum(queues) for _, _, queues in samples) / duration


def test_corridor_matches_demand_and_shows_a_downstream_tradeoff():
    pytest.importorskip("uxsim")
    result = corridor.compare()
    simultaneous = result["simultaneous"]
    coordinated = result["coordinated"]
    scheduled = {"through": 120, "west_cross": 67, "east_cross": 66}
    assert result["scheduled"] == sum(scheduled.values())
    for timing in (simultaneous, coordinated):
        assert {flow: counts["scheduled"] for flow, counts in timing["movements"].items()} == scheduled
        assert timing["arrived"] == sum(counts["arrived"] for counts in timing["movements"].values())
        assert 0 < timing["arrived"] <= result["scheduled"]
    before = simultaneous["queue_vehicle_seconds_by_approach"]
    after = coordinated["queue_vehicle_seconds_by_approach"]
    assert after["east_arterial"] < before["east_arterial"]
    assert after["east_cross"] > before["east_cross"]
    assert coordinated["arrived"] > simultaneous["arrived"]
