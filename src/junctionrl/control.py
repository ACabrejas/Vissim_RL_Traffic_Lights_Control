"""Two-stage signal plans and discounting in simulated seconds."""

from collections.abc import Iterable
from dataclasses import dataclass
from math import fsum, isfinite
from typing import Literal


@dataclass(frozen=True)
class SignalInterval:
    """One uninterrupted indication for a stage. The opposing stage is red."""

    stage: int
    indication: Literal["green", "amber", "all_red"]
    seconds: int


@dataclass(frozen=True)
class TwoStageTiming:
    """Timing for two mutually exclusive stages with an amber changeover."""

    minimum_green_s: int = 6
    extension_s: int = 3
    amber_s: int = 3
    fixed_green_s: int = 25
    all_red_s: int = 0
    maximum_green_s: int | None = None

    def __post_init__(self):
        for name, seconds in vars(self).items():
            if name == "maximum_green_s":
                if seconds is not None and (
                    type(seconds) is not int or seconds < self.minimum_green_s
                ):
                    raise ValueError("maximum_green_s must be at least minimum_green_s seconds")
                continue
            minimum = 0 if name == "all_red_s" else 1
            if type(seconds) is not int or seconds < minimum:
                raise ValueError(f"{name} must be an integer of at least {minimum} seconds")

    def _clearance(self, stage: int) -> tuple[SignalInterval, ...]:
        amber = SignalInterval(stage, "amber", self.amber_s)
        if self.all_red_s:
            return amber, SignalInterval(stage, "all_red", self.all_red_s)
        return (amber,)

    def adaptive(
        self, stage: int, action: int, *, first: bool = False, green_age_s: int = 0,
    ) -> tuple[SignalInterval, ...]:
        """Choose a starting green, extend the current green or change stages."""
        if stage not in (0, 1) or action not in (0, 1):
            raise ValueError("stage and action must each be 0 or 1")
        if stage == action:
            seconds = self.minimum_green_s if first else self.extension_s
            if self.maximum_green_s is None:
                return (SignalInterval(stage, "green", seconds),)
            remaining = self.maximum_green_s - green_age_s
            if remaining > 0:
                return (SignalInterval(stage, "green", min(remaining, seconds)),)
            action = 1 - stage
        return (
            *self._clearance(stage),
            SignalInterval(action, "green", self.minimum_green_s),
        )

    def fixed(self, stage: int) -> tuple[SignalInterval, ...]:
        """Serve one fixed green and its clearance before handing over to the other stage."""
        if stage not in (0, 1):
            raise ValueError("stage must be 0 or 1")
        return (
            SignalInterval(stage, "green", self.fixed_green_s),
            *self._clearance(stage),
        )


def discount_factor(elapsed_s: float, *, half_life_s: float) -> float:
    """Weight a future value after elapsed_s simulated seconds."""
    if not isfinite(elapsed_s) or elapsed_s < 0:
        raise ValueError("elapsed_s must be finite and nonnegative")
    if not isfinite(half_life_s) or half_life_s <= 0:
        raise ValueError("half_life_s must be finite and positive")
    return 0.5 ** (elapsed_s / half_life_s)


def discounted_interval(rewards: Iterable[float], *, half_life_s: float) -> tuple[float, float]:
    """Return discounted reward and continuation weight for one-second samples.

    Each reward is credited at the end of its second. Omit the continuation
    term when the episode ends.
    """
    terms = []
    for second, reward in enumerate(rewards, start=1):
        if not isfinite(reward):
            raise ValueError("rewards must be finite")
        terms.append(reward * discount_factor(second, half_life_s=half_life_s))
    if not terms:
        raise ValueError("provide at least one second of rewards")
    return fsum(terms), discount_factor(len(terms), half_life_s=half_life_s)
