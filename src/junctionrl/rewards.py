"""Traffic signal rewards calculated from a single post-decision measurement."""

from collections.abc import Iterable
from math import fsum, isfinite


def _nonnegative(value: float, name: str) -> float:
    if not isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return float(value)


def queue_sum(queues: Iterable[float]) -> float:
    """Penalize total queue length across all approaches, in the input units."""
    return -fsum(_nonnegative(queue, "queue length") for queue in queues)


def queue_squared(queues: Iterable[float]) -> float:
    """Penalize each queue quadratically before summing across approaches."""
    return -fsum(_nonnegative(queue, "queue length") ** 2 for queue in queues)


def queue_with_incentive(queues: Iterable[float], *, bonus: float = 10.0) -> float:
    """Award a bonus for each empty approach and penalize other queues linearly."""
    bonus = _nonnegative(bonus, "bonus")
    return fsum(
        bonus if queue == 0 else -_nonnegative(queue, "queue length")
        for queue in queues
    )


def total_delay(delay: float | None) -> float:
    """Negate aggregate vehicle delay. A missing VISSIM reading scores zero."""
    return 0.0 if delay is None else -_nonnegative(delay, "delay")
