import os
from dataclasses import replace

import pytest

from examples.switch_response import DEMAND, DURATION, response, rollout
from junctionrl.demand import iter_departures
from junctionrl.sumo import Sample


def _traces():
    baseline = [Sample(1, 0, "green", (0, 1, 0, 0))] + [
        Sample(t, 0 if t <= 4 else 1, "amber" if t <= 4 else "green", (0, 1, 0, 0))
        for t in range(2, 242)
    ]
    delayed = baseline.copy()
    delayed[1:4] = [replace(s, indication="green") for s in delayed[1:4]]
    delayed[4:7] = [replace(s, stage=0, indication="amber") for s in delayed[4:7]]
    return baseline, delayed


@pytest.mark.parametrize("last, censored", [(0, False), (180, False), (181, True), (240, True)])
def test_signed_net_and_absolute_response_separate_axes(last, censored):
    baseline, delayed = _traces()
    if last:
        delayed[last] = replace(delayed[last], queues=(1, 0, 0, 0))
    result = response(baseline, delayed, 1)
    assert result["last_observed_divergence_s"] == last
    assert result["right_censored"] is censored
    windows = result["windows"]
    assert [w["net_vehicle_seconds"] for w in windows] == [0] * 5
    assert [w["absolute_vehicle_seconds"] for w in windows] == [
        2 if start < last <= stop else 0
        for start, stop in ((0, 30), (30, 60), (60, 120), (120, 180), (180, 240))
    ]
    if last:
        active, = [window for window in windows if window["absolute_vehicle_seconds"]]
        assert active["signed_vehicle_seconds_by_axis"] == {"north_south": 1, "east_west": -1}
        assert active["absolute_vehicle_seconds_by_axis"] == {"north_south": 1, "east_west": 1}


@pytest.mark.parametrize("index, match", [
    (0, "pre-intervention"), (3, "did not deliver"), (7, "did not realign"),
])
def test_response_rejects_mismatched_signal_history(index, match):
    baseline, delayed = _traces()
    delayed[index] = replace(delayed[index], indication="all_red")
    with pytest.raises(ValueError, match=match):
        response(baseline, delayed, 1)


@pytest.mark.parametrize("scenario, switch_at, outgoing, axis", [
    ("short_blocks", 327, 0, "north_south"),
    ("arterial_lanes", 357, 1, "east_west"),
])
def test_replay_delivers_and_realigns_switch(scenario, switch_at, outgoing, axis):
    pytest.importorskip("sumo")
    pytest.importorskip("traci")
    default_backend = "libsumo" if os.name == "nt" else "traci"
    if os.environ.get("RL_TSC_BACKEND", default_backend) == "libsumo":
        pytest.importorskip("libsumo")
    seed = 3001
    baseline, base_counts = rollout(scenario, seed)
    delayed, delay_counts = rollout(scenario, seed, delay_at=switch_at)
    assert baseline[:switch_at] == delayed[:switch_at]
    original_signals = [(s.stage, s.indication) for s in baseline[switch_at:]]
    delayed_signals = [(s.stage, s.indication) for s in delayed[switch_at:]]
    assert original_signals[:33] == (
        [(outgoing, "amber")] * 3 + [(1 - outgoing, "green")] * 27
        + [(1 - outgoing, "amber")] * 3
    )
    assert delayed_signals[:6] == [(outgoing, "green")] * 3 + [(outgoing, "amber")] * 3
    assert original_signals[6:] == delayed_signals[6:]
    assert baseline[switch_at].time == delayed[switch_at].time == switch_at + 1
    scheduled = sum(1 for _ in iter_departures(DEMAND, seed, DURATION))
    assert base_counts["scheduled"] == delay_counts["scheduled"] == scheduled
    assert response(baseline, delayed, switch_at)["extended_axis"] == axis
