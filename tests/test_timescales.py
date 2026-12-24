from dataclasses import replace

import pytest

from examples.timescales import correlation, response, rollout


def test_repeating_signal_and_constant_trace():
    assert correlation([0, 2] * 4, 2) == pytest.approx(0.75)
    assert correlation([4] * 10, 1) is None
    with pytest.raises(ValueError):
        correlation([1, 2], 2)


def test_switch_delayed_once_then_clock_restored():
    pytest.importorskip("sumo")
    pytest.importorskip("traci")
    a, b = rollout(1001), rollout(1001, delay_at=267)
    assert [s.indication for s in a[267:273]] == ["amber"] * 3 + ["green"] * 3
    assert [s.indication for s in b[267:273]] == ["green"] * 3 + ["amber"] * 3
    assert [(s.stage, s.indication) for s in a[273:]] == [
        (s.stage, s.indication) for s in b[273:]
    ]
    result = response(a, b, 267)
    assert sum(result["delta_vehicle_seconds_by_30s"]) == sum(
        sum(y.queues) - sum(x.queues) for x, y in zip(a[267:387], b[267:387])
    )
    b[-1] = replace(b[-1], stage=1 - b[-1].stage)
    with pytest.raises(ValueError, match="realign"):
        response(a, b, 267)
