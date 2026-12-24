"""Queue measurements and policy inputs shared across simulators."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from .stages import StageClock


@dataclass(frozen=True)
class Observation:
    queues: tuple[int, int, int, int]
    stage: int
    green_age_s: int = 0
    time_s: int = 0


@dataclass(frozen=True)
class Sample:
    """One simulated second, including the indication active during that second."""

    time: int
    stage: int
    indication: str
    queues: tuple[int, int, int, int]


Policy = Callable[[Observation], int]


def with_queue_cap(policy: Policy, *, cap: int) -> Policy:
    """Cap each reported queue in vehicles. A cap of one reports queue presence."""
    if not callable(policy):
        raise TypeError("policy must be callable")
    if type(cap) is not int or cap < 1:
        raise ValueError("cap must be a positive integer")

    def limited_policy(observation: Observation) -> int:
        queues = observation.queues
        if len(queues) != 4 or any(type(count) is not int or count < 0 for count in queues):
            raise ValueError("queues must contain four nonnegative integer counts")
        return policy(replace(observation, queues=tuple(min(count, cap) for count in queues)))

    return limited_policy


def stage_observation(queues, clock: StageClock, elapsed_s: int, duration_s: int) -> tuple:
    """Queue counts, signal state, and fraction of the episode remaining."""
    return (*queues, clock.stage, clock.green_age_s, clock.clearance_left_s,
            clock.target_stage, (duration_s - elapsed_s) / duration_s)
