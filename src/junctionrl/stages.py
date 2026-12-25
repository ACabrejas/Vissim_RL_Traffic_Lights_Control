"""One-second timing for mutually exclusive signal stages in any simulator."""

from copy import copy
from dataclasses import dataclass
from numbers import Integral

from .control import SignalInterval


@dataclass(frozen=True)
class StageTiming:
    """Durations in simulated seconds. Every stage change clears all movements."""

    minimum_green_s: int = 6
    amber_s: int = 3
    all_red_s: int = 2
    maximum_green_s: int | None = None

    def __post_init__(self):
        for name in ("minimum_green_s", "amber_s", "all_red_s"):
            value = getattr(self, name)
            if type(value) is not int or value < (0 if name == "all_red_s" else 1):
                raise ValueError(f"Invalid duration for {name}")
        maximum = self.maximum_green_s
        if maximum is not None and (type(maximum) is not int or maximum < self.minimum_green_s):
            raise ValueError("maximum_green_s must be at least minimum_green_s")


JUNCTION_STAGE_TIMING = StageTiming(all_red_s=3, maximum_green_s=45)
JUNCTION_FIXED_GREEN_S = 24


class StageClock:
    """Request a stage each second. Once amber starts, the target is committed.

    During clearance, stage identifies the outgoing green and target_stage the
    next green. clearance_left_s excludes the second just emitted. At a hard
    maximum, a request to stay advances to the next stage in cyclic order.
    """

    def __init__(self, count: int, timing: StageTiming = StageTiming(), initial_stage=0):
        if type(count) is not int or count < 2:
            raise ValueError("At least two stages are required")
        self.count = count
        self.timing = timing
        self.stage = self.target_stage = self._check(initial_stage)
        self.green_age_s = self.clearance_left_s = 0

    def _check(self, stage):
        if isinstance(stage, bool) or not isinstance(stage, Integral) or not 0 <= stage < self.count:
            raise ValueError(f"Stage must be an integer from 0 to {self.count - 1}")
        return int(stage)

    def step(self, requested_stage: int) -> SignalInterval:
        request = self._check(requested_stage)
        timing = self.timing
        if not self.clearance_left_s:
            self.stage = self.target_stage
            if self.green_age_s == timing.maximum_green_s and request == self.stage:
                request = (self.stage + 1) % self.count
            if request == self.stage or self.green_age_s < timing.minimum_green_s:
                self.green_age_s += 1
                return SignalInterval(self.stage, "green", 1)
            self.target_stage = request
            self.green_age_s = 0
            self.clearance_left_s = timing.amber_s + timing.all_red_s

        self.clearance_left_s -= 1
        colour = "amber" if self.clearance_left_s >= timing.all_red_s else "all_red"
        return SignalInterval(self.stage, colour, 1)

    def constraints(self) -> dict:
        """Report the active stage, committed target and immediately feasible stages."""
        stage = self.target_stage
        if self.clearance_left_s or self.green_age_s < self.timing.minimum_green_s:
            choices = [stage]
        else:
            choices = list(range(self.count))
            maximum = self.timing.maximum_green_s
            if maximum is not None and self.green_age_s >= maximum:
                choices.remove(stage)
        return dict(stage=self.stage, target=stage, green=self.green_age_s,
                    clearance=self.clearance_left_s, feasible_stages=choices)


def stage_mask(clock: StageClock, seconds: int) -> list[bool]:
    """Keep one request per distinct indication and committed target over a hold."""
    if seconds < 1:
        raise ValueError("Expected a positive hold")
    target = clock.target_stage
    alternatives = [stage for stage in range(clock.count) if stage != target]
    # At a hard maximum, prefer an explicit transition to the cyclic fallback.
    order = [*alternatives, target] if clock.green_age_s == clock.timing.maximum_green_s else [target, *alternatives]
    mask = [False] * clock.count
    seen = set()
    for request in order:
        trial = copy(clock)
        trace = tuple((trial.step(request), trial.target_stage) for _ in range(seconds))
        if trace not in seen:
            seen.add(trace)
            mask[request] = True
    return mask
