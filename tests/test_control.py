import math

import pytest

from junctionrl.control import SignalInterval, TwoStageTiming, discount_factor


def test_initial_green_extension_and_switch():
    timing = TwoStageTiming()
    assert timing.adaptive(0, 0, first=True) == (SignalInterval(0, "green", 6),)
    assert timing.adaptive(0, 0) == (SignalInterval(0, "green", 3),)
    assert timing.adaptive(0, 1) == (
        SignalInterval(0, "amber", 3),
        SignalInterval(1, "green", 6),
    )
    assert timing.fixed(1) == (
        SignalInterval(1, "green", 25),
        SignalInterval(1, "amber", 3),
    )


def test_nondefault_timing():
    timing = TwoStageTiming(minimum_green_s=8, extension_s=2, amber_s=4, fixed_green_s=20)
    assert timing.adaptive(0, 0)[0].seconds == 2
    assert timing.adaptive(1, 0, first=True) == (
        SignalInterval(1, "amber", 4),
        SignalInterval(0, "green", 8),
    )
    assert sum(interval.seconds for interval in timing.fixed(1)) == 24


@pytest.mark.parametrize("invalid", [0, -1, 2.5, True])
def test_invalid_duration(invalid):
    with pytest.raises(ValueError, match="amber_s"):
        TwoStageTiming(amber_s=invalid)


def test_invalid_stage_or_action():
    timing = TwoStageTiming()
    with pytest.raises(ValueError, match="stage"):
        timing.fixed(-1)
    with pytest.raises(ValueError, match="action"):
        timing.adaptive(0, 2)


def test_discount_depends_on_elapsed_time_across_decision_boundaries():
    assert discount_factor(0, half_life_s=60) == 1
    assert discount_factor(60, half_life_s=60) == 0.5
    assert discount_factor(120, half_life_s=60) == 0.25
    split = discount_factor(3, half_life_s=60) * discount_factor(6, half_life_s=60)
    assert split == pytest.approx(discount_factor(9, half_life_s=60))


@pytest.mark.parametrize("invalid", [-1, math.nan, math.inf])
def test_invalid_discount_time(invalid):
    with pytest.raises(ValueError, match="elapsed_s"):
        discount_factor(invalid, half_life_s=60)
    with pytest.raises(ValueError, match="half_life_s"):
        discount_factor(1, half_life_s=invalid)
    with pytest.raises(ValueError, match="half_life_s"):
        discount_factor(1, half_life_s=0)


def test_episode_can_end_during_amber():
    pytest.importorskip("traci")
    pytest.importorskip("sumo")
    from junctionrl.sumo import SingleCross

    with SingleCross(seed=3, duration=5, timing=TwoStageTiming(amber_s=6)) as env:
        outcome = env.step(1)
        assert outcome.done
        assert outcome.observation.stage == 0
        assert outcome.seconds == outcome.time == 5


def test_clearance_only_on_handover():
    timing = TwoStageTiming(all_red_s=2)
    clearance = (SignalInterval(1, "amber", 3), SignalInterval(1, "all_red", 2))
    assert timing.fixed(1)[1:] == clearance
    assert timing.adaptive(1, 0) == (*clearance, SignalInterval(0, "green", 6))
    assert timing.adaptive(1, 1) == (SignalInterval(1, "green", 3),)
    for invalid in [-1, False, 1.5]:
        with pytest.raises(ValueError, match="all_red_s"):
            TwoStageTiming(all_red_s=invalid)


def test_discounted_interval_credits_second_ends_and_composes():
    from junctionrl.control import discounted_interval

    first, weight = discounted_interval(iter([-4, -2]), half_life_s=1)
    assert (first, weight) == (-2.5, 0.25)
    last, final_weight = discounted_interval([-6], half_life_s=1)
    assert discounted_interval([-4, -2, -6], half_life_s=1) == (
        first + weight * last, weight * final_weight
    )
    for invalid in [[], [math.nan], [math.inf]]:
        with pytest.raises(ValueError):
            discounted_interval(invalid, half_life_s=1)
