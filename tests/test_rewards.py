import pytest

from junctionrl.rewards import queue_squared, queue_sum, queue_with_incentive, total_delay


def test_same_total_can_give_different_rewards():
    balanced = (2, 2)
    concentrated = (4, 0)
    assert queue_sum(balanced) == queue_sum(concentrated) == -4
    assert queue_squared(balanced) == -8
    assert queue_squared(concentrated) == -16
    assert queue_with_incentive(balanced) == -4
    assert queue_with_incentive(concentrated) == 6


def test_fractional_queues_and_exact_zero_bonus():
    queues = (0, 0, 0.5, 1)
    assert queue_sum(iter(queues)) == -1.5
    assert queue_squared(iter(queues)) == -1.25
    assert queue_with_incentive(iter(queues), bonus=2) == 2.5


def test_network_delay_preserves_missing_reading_convention():
    assert total_delay(45.25) == -45.25
    assert total_delay(None) == 0.0


@pytest.mark.parametrize("value", [-1, float("nan"), float("inf")])
def test_invalid_measurements_and_bonus(value):
    for reward in (queue_sum, queue_squared, queue_with_incentive):
        with pytest.raises(ValueError, match="queue length"):
            reward([1, value])
    with pytest.raises(ValueError, match="delay"):
        total_delay(value)
    with pytest.raises(ValueError, match="bonus"):
        queue_with_incentive([0], bonus=value)
