from itertools import permutations

import pytest

from junctionrl.stages import StageClock, StageTiming


@pytest.mark.parametrize("count", [3, 4, 8, 10, 12])
def test_all_transitions_are_committed_and_clear_all_movements(count):
    for origin, target in permutations(range(count), 2):
        clock = StageClock(count, initial_stage=origin)
        trace = [clock.step(target) for _ in range(7)]
        assert clock.target_stage == target and clock.clearance_left_s == 4
        trace.extend(clock.step(origin) for _ in range(10))
        assert [(step.stage, step.indication) for step in trace] == (
            [(origin, "green")] * 6 + [(origin, "amber")] * 3
            + [(origin, "all_red")] * 2 + [(target, "green")] * 6
        )


def test_hard_max_wraps_and_rejected_request_cannot_advance_clock():
    clock = StageClock(8, StageTiming(2, 1, 0, 2), initial_stage=7)
    clock.step(7)
    for invalid in (-1, 8, 0.25, True):
        with pytest.raises(ValueError):
            clock.step(invalid)
    assert clock.green_age_s == 1
    assert clock.step(7).indication == "green"
    assert clock.step(7).indication == "amber"
    assert clock.step(7).stage == 0


@pytest.mark.parametrize("args", [(0,), (1, 0), (2, 1, -1), (10, 2, 1, 3), (True,)])
def test_invalid_timing(args):
    with pytest.raises(ValueError):
        StageTiming(*args)
