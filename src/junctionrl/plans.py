"""One-second signal controls for up to three junctions."""

from collections.abc import Iterable
from math import isfinite
from numbers import Integral, Real

from .control import TwoStageTiming
from .stages import StageClock, StageTiming, stage_mask


POLICIES = ("fixed", "coordinated", "actuated", "pressure", "webster")
TIMING = TwoStageTiming(all_red_s=2, maximum_green_s=45)

_NOMINAL_SPEED_MPS = 12
_SATURATION_VPH = 1800
_GREEN = ("G0", "G1")
_CLEARANCE = tuple(
    (f"Y{stage}",) * TIMING.amber_s + ("R",) * TIMING.all_red_s for stage in (0, 1)
)
_CLEARANCE_S = len(_CLEARANCE[0])


def _check_count(count: int) -> None:
    if type(count) is not int or not 1 <= count <= 3:
        raise ValueError("count must be an integer from 1 through 3")


def _rows(values: Iterable[Iterable], count: int, name: str) -> tuple[tuple, ...]:
    try:
        rows = tuple(tuple(row) for row in values)
    except TypeError as error:
        raise ValueError(f"{name} must provide one NESW row per junction") from error
    if len(rows) != count or any(len(row) != 4 for row in rows):
        raise ValueError(f"{name} must provide one NESW row per junction")
    return rows


def _queue_rows(values: Iterable[Iterable[int]], count: int, name: str) -> tuple[tuple, ...]:
    rows = _rows(values, count, name)
    for row in rows:
        for value in row:
            if type(value) is int and value >= 0:
                continue
            if not isinstance(value, Integral) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must contain nonnegative integer counts")
    return rows


def _nonnegative_number(value: float, name: str) -> float:
    if not isinstance(value, Real) or isinstance(value, bool):
        raise ValueError(f"{name} must be finite and nonnegative")
    try:
        number = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} must be finite and nonnegative") from error
    if not isfinite(number) or number < 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return number


class SignalBank:
    """Apply per-junction stage requests under the same timing rules each second."""

    def __init__(self, count: int):
        _check_count(count)
        timing = StageTiming(TIMING.minimum_green_s, TIMING.amber_s, TIMING.all_red_s, TIMING.maximum_green_s)
        self._signals = tuple(StageClock(2, timing) for _ in range(count))

    def constraints(self) -> list[dict]:
        """Return active signal constraints in junction order."""
        return [signal.constraints() for signal in self._signals]

    def request_mask(self, seconds: int) -> list[bool]:
        """Flatten the request masks in junction order."""
        return [allowed for signal in self._signals for allowed in stage_mask(signal, seconds)]

    @property
    def stages(self) -> tuple[int, ...]:
        """Stage of the emitted second, retaining the outgoing stage in clearance."""
        return tuple(signal.stage for signal in self._signals)

    @property
    def green_seconds(self) -> tuple[int, ...]:
        """Elapsed green including the emitted second, or zero during clearance."""
        return tuple(signal.green_age_s for signal in self._signals)

    @property
    def amber_left(self) -> tuple[int, ...]:
        """Seconds of amber left, including the emitted second if it was amber."""
        return tuple(
            max(0, signal.clearance_left_s + 1 - TIMING.all_red_s) if signal.stage != signal.target_stage else 0
            for signal in self._signals
        )

    @property
    def all_red_left(self) -> tuple[int, ...]:
        """Seconds of all-red left, including the emitted second if it was all-red."""
        return tuple(
            signal.clearance_left_s + 1
            if signal.stage != signal.target_stage and signal.clearance_left_s < TIMING.all_red_s else 0
            for signal in self._signals
        )

    def step(self, actions: Iterable[int]) -> tuple[str, ...]:
        """Return the next second's indications for absolute stage requests 0 or 1."""
        actions = tuple(actions)
        if len(actions) != len(self._signals) or any(
            not isinstance(action, Integral) or isinstance(action, bool) or action not in (0, 1)
            for action in actions
        ):
            raise ValueError("actions must provide one integer stage (0 or 1) per junction")
        indications = []
        for signal, action in zip(self._signals, actions, strict=True):
            interval = signal.step(action)
            prefix = {"green": "G", "amber": "Y", "all_red": "R"}[interval.indication]
            indications.append("R" if prefix == "R" else f"{prefix}{interval.stage}")
        return tuple(indications)


def _axis_totals(row: tuple[int, ...]) -> tuple[int, int]:
    return int(row[0]) + int(row[2]), int(row[1]) + int(row[3])


def _webster_lengths(rates: tuple[float, ...]) -> tuple[int, int]:
    north, east, south, west = rates
    ns = max(north, south) / _SATURATION_VPH
    ew = max(east, west) / _SATURATION_VPH
    total = ns + ew
    lost = 2 * _CLEARANCE_S
    minimum = TIMING.minimum_green_s
    maximum = TIMING.maximum_green_s
    longest_cycle = 2 * maximum + lost
    cycle = longest_cycle if total >= 1 else round((1.5 * lost + 5) / (1 - total))
    available = min(2 * maximum, max(2 * minimum, cycle - lost))
    ns_share = ns / total if total else 0.5
    ns_green = max(minimum, available - maximum, round(available * ns_share))
    ns_green = min(maximum, available - minimum, ns_green)
    return ns_green, available - ns_green


def _fixed_cycle(greens: tuple[int, int]) -> tuple[str, ...]:
    return (
        (_GREEN[0],) * greens[0] + _CLEARANCE[0]
        + (_GREEN[1],) * greens[1] + _CLEARANCE[1]
    )


class Plan:
    """Run a fixed or adaptive two-stage plan in north-to-south junction order."""

    def __init__(
        self,
        policy: str,
        count: int,
        spacing: float,
        rates: Iterable[Iterable[float]] | None = None,
        offsets: Iterable[int] | None = None,
    ):
        if policy not in POLICIES:
            raise ValueError(f"policy must be one of {', '.join(POLICIES)}")
        _check_count(count)
        spacing = _nonnegative_number(spacing, "spacing")
        if policy == "coordinated":
            if offsets is None:
                offsets = tuple(round(index * (spacing / _NOMINAL_SPEED_MPS)) for index in range(count))
            else:
                offsets = tuple(offsets)
                if len(offsets) != count or any(
                    not isinstance(offset, Integral) or isinstance(offset, bool) for offset in offsets
                ):
                    raise ValueError("offsets must provide one integer second value per junction")
        elif offsets is not None:
            raise ValueError("offsets are only supported by the coordinated policy")
        else:
            offsets = (0,) * count

        self.policy = policy
        self.offsets = tuple(map(int, offsets))
        self._count = count
        self._time = 0

        if policy == "webster":
            rows = ((0.0,) * 4,) * count if rates is None else _rows(rates, count, "rates")
            self.green_lengths = tuple(
                _webster_lengths(tuple(_nonnegative_number(rate, "rates") for rate in row))
                for row in rows
            )
        elif policy in ("fixed", "coordinated"):
            self.green_lengths = ((TIMING.fixed_green_s,) * 2,) * count
        else:
            self.green_lengths = None

        if self.green_lengths is None:
            self._bank = SignalBank(count)
            self.cycle_lengths = None
        else:
            self._cycles = tuple(_fixed_cycle(greens) for greens in self.green_lengths)
            self.cycle_lengths = tuple(map(len, self._cycles))

    def step(
        self, queues: Iterable[Iterable[int]], downstream: Iterable[Iterable[int]],
    ) -> tuple[str, ...]:
        """Return indications for this second, starting at time zero."""
        incoming_rows = _queue_rows(queues, self._count, "queues")
        outgoing_rows = _queue_rows(downstream, self._count, "downstream")
        if self.cycle_lengths is not None:
            indications = tuple(
                cycle[(self._time - offset) % len(cycle)]
                for cycle, offset in zip(self._cycles, self.offsets, strict=True)
            )
            self._time += 1
            return indications

        actions = []
        for stage, incoming, outgoing in zip(self._bank.stages, incoming_rows, outgoing_rows, strict=True):
            opposing = 1 - stage
            totals = _axis_totals(incoming)
            if self.policy == "pressure":
                downstream_ns, downstream_ew = _axis_totals(outgoing)
                scores = totals[0] - downstream_ns, totals[1] - downstream_ew
                switch = scores[opposing] > scores[stage]
            else:
                switch = totals[stage] == 0 and totals[opposing] > 0
            actions.append(opposing if switch else stage)
        return self._bank.step(actions)
