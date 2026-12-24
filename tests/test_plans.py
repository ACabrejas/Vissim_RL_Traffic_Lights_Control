"""Simulator-independent tests of corridor signal policies."""

import pytest

from junctionrl.plans import Plan, SignalBank


EMPTY = ((0, 0, 0, 0),)


def test_signal_bank_commits_clearance_and_restarts_minimum_green():
    bank = SignalBank(2)
    assert (bank.stages, bank.green_seconds, bank.amber_left, bank.all_red_left) == (
        (0, 0), (0, 0), (0, 0), (0, 0),
    )
    for age in range(1, 7):
        assert bank.step((1, 0)) == ("G0", "G0")
        assert bank.green_seconds == (age, age)
    assert bank.step((1, 0)) == ("Y0", "G0")
    assert bank.amber_left == (3, 0)
    assert bank.green_seconds == (0, 7)

    # Reversing the first request cannot interrupt its committed changeover.
    assert bank.step((0, 1)) == ("Y0", "Y0")
    assert bank.amber_left == (2, 3)
    assert bank.step((0, 0)) == ("Y0", "Y0")
    assert bank.amber_left == (1, 2)
    assert bank.step((0, 0)) == ("R", "Y0")
    assert bank.amber_left == (0, 1)
    assert bank.all_red_left == (2, 0)
    assert bank.step((0, 0)) == ("R", "R")
    assert bank.all_red_left == (1, 2)
    assert bank.stages == (0, 0)
    assert bank.step((0, 0)) == ("G1", "R")
    assert bank.all_red_left == (0, 1)
    assert bank.stages == (1, 0)
    assert bank.step((0, 0)) == ("G1", "G1")
    assert bank.stages == (1, 1)
    assert bank.green_seconds == (2, 1)

    assert [bank.step((0, 0)) for _ in range(4)] == [("G1", "G1")] * 4
    assert bank.step((0, 0)) == ("Y1", "G1")
    assert bank.step((0, 0)) == ("Y1", "Y1")


@pytest.mark.parametrize("policy", ["actuated", "pressure"])
def test_adaptive_forces_changeover_at_maximum_even_with_no_demand(policy):
    plan = Plan(policy, 1, 0)
    assert plan.offsets == (0,)
    assert plan.green_lengths is None
    assert plan.cycle_lengths is None
    cycle = ["G0"] * 45 + ["Y0"] * 3 + ["R"] * 2 + ["G1"] * 45 + ["Y1"] * 3 + ["R"] * 2
    assert [plan.step(EMPTY, EMPTY)[0] for _ in range(200)] == cycle * 2


def test_actuated_gap_requires_an_empty_served_axis_and_opposing_demand():
    plan = Plan("actuated", 1, 0)
    # North is absent. A single queued south vehicle keeps the served axis active.
    both = ((0, 3, 1, 1),)
    assert [plan.step(both, EMPTY) for _ in range(10)] == [("G0",)] * 10
    assert plan.step(EMPTY, EMPTY) == ("G0",)
    assert plan.step(((0, 0, 0, 1),), EMPTY) == ("Y0",)


def test_pressure_subtracts_corresponding_outgoing_queues_and_preserves_ties():
    plan = Plan("pressure", 2, 180)
    queues = ((9, 3, 3, 1), (0, 1, 7, 2))
    downstream = ((0, 0, 9, 0), (0, 1, 5, 0))
    # At junction 0 pressure is (3, 4), even with three times the NS incoming queue.
    # At junction 1 it is (2, 2), so the initial NS stage holds.
    assert [plan.step(queues, downstream) for _ in range(6)] == [("G0", "G0")] * 6
    assert plan.step(queues, downstream) == ("Y0", "G0")


def test_fixed_plans_emit_simultaneous_green_and_full_clearance():
    plan = Plan("fixed", 3, 180)
    empty = EMPTY * 3
    assert plan.offsets == (0, 0, 0)
    assert plan.green_lengths == ((25, 25),) * 3
    assert plan.cycle_lengths == (60,) * 3
    cycle = ["G0"] * 25 + ["Y0"] * 3 + ["R"] * 2 + ["G1"] * 25 + ["Y1"] * 3 + ["R"] * 2
    assert [plan.step(empty, empty) for _ in range(120)] == [(phase,) * 3 for phase in cycle * 2]


@pytest.mark.parametrize(
    "spacing, offsets, expected",
    [(180, None, (0, 15, 30)), (90, None, (0, 8, 15)), (180, (60, -1, 17), (60, -1, 17))],
)
def test_coordinated_offsets_shift_the_entire_cycle(spacing, offsets, expected):
    coordinated = Plan("coordinated", 3, spacing, offsets=offsets)
    fixed = Plan("fixed", 1, spacing)
    cycle = [fixed.step(EMPTY, EMPTY)[0] for _ in range(60)]
    assert coordinated.offsets == expected
    for second in range(120):
        assert coordinated.step(EMPTY * 3, EMPTY * 3) == tuple(
            cycle[(second - delay) % len(cycle)] for delay in expected
        )


def test_webster_uses_critical_approaches_and_bounds_cycle_and_both_splits():
    plan = Plan("webster", 3, 180, rates=(
        (0, 180, 900, 180),
        (0, 288, 0, 144),
        (0, 900, 1800, 900),
    ))
    assert Plan("webster", 1, 0).green_lengths == ((6, 6),)
    assert plan.green_lengths == ((33, 7), (6, 8), (45, 45))
    assert plan.cycle_lengths == (50, 24, 100)
    phases = [plan.step(EMPTY * 3, EMPTY * 3) for _ in range(101)]
    for junction, (main_green, side_green) in enumerate(plan.green_lengths):
        cycle = (
            ["G0"] * main_green + ["Y0"] * 3 + ["R"] * 2
            + ["G1"] * side_green + ["Y1"] * 3 + ["R"] * 2
        )
        assert [row[junction] for row in phases] == [
            cycle[second % len(cycle)] for second in range(len(phases))
        ]


@pytest.mark.parametrize("count", [0, 4, 1.0, True])
def test_rejects_unsupported_junction_counts(count):
    with pytest.raises(ValueError, match="count"):
        SignalBank(count)
    with pytest.raises(ValueError, match="count"):
        Plan("fixed", count, 180)


def test_rejected_steps_do_not_advance_any_signal():
    bank = SignalBank(2)
    with pytest.raises(ValueError, match="actions"):
        bank.step((1, 3))
    assert bank.green_seconds == (0, 0)
    plan = Plan("coordinated", 1, 0, offsets=(1,))
    with pytest.raises(ValueError, match="downstream"):
        plan.step(EMPTY, ((0, -1, 0, 0),))
    assert plan.step(EMPTY, EMPTY) == ("R",)
    assert plan.step(EMPTY, EMPTY) == ("G0",)


def test_plan_validates_parameters_used_to_build_schedules():
    with pytest.raises(ValueError, match="spacing"):
        Plan("coordinated", 1, float("inf"))
    with pytest.raises(ValueError, match="offsets"):
        Plan("coordinated", 2, 180, offsets=(1,))
    with pytest.raises(ValueError, match="offsets"):
        Plan("fixed", 1, 180, offsets=(1,))
    with pytest.raises(ValueError, match="rates"):
        Plan("webster", 1, 180, rates=((float("nan"), 0, 0, 0),))
    with pytest.raises(ValueError, match="policy"):
        Plan("other", 1, 180)
