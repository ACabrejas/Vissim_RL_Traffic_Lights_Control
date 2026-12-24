"""Synthetic per-approach arrival demand in equal-duration bins."""

import random
from collections.abc import Iterator
from dataclasses import dataclass


APPROACHES = ("N", "E", "S", "W")
DEMAND = (180, 330, 600, 430, 240, 240, 430, 600, 330, 180)


@dataclass(frozen=True)
class DemandProfile:
    """Four equally long hourly-rate sequences in north, east, south, west order."""

    rates: tuple[tuple[int, ...], ...]

    def __post_init__(self):
        rates = tuple(tuple(series) for series in self.rates)
        if len(rates) != len(APPROACHES) or not rates[0] or any(
            len(series) != len(rates[0]) for series in rates
        ):
            raise ValueError("Provide the same positive number of bins for all four approaches.")
        if any(type(rate) is not int or not 0 <= rate <= 3600 for series in rates for rate in series):
            raise ValueError("Hourly arrival rates must be integers from 0 to 3600.")
        object.__setattr__(self, "rates", rates)

    @property
    def hourly_rates_by_approach(self) -> dict[str, tuple[int, ...]]:
        return dict(zip(APPROACHES, self.rates, strict=True))


_ARTERIAL = (420, 600, 840, 720, 540)
_SIDE_STREET = (120, 150, 210, 180, 120)
_TIDAL = (900, 780, 480, 270, 180)


PROFILES = {
    "balanced": DemandProfile((DEMAND,) * 4),
    "arterial": DemandProfile((_ARTERIAL, _SIDE_STREET, _ARTERIAL, _SIDE_STREET)),
    "tidal": DemandProfile((_TIDAL, (240,) * 5, _TIDAL[::-1], (240,) * 5)),
    "near_saturation": DemandProfile(((720, 750, 780, 780, 750),) * 4),
    "overnight": DemandProfile(((45, 30, 30, 45, 60),) * 4),
}


def iter_departures(demand: DemandProfile, seed: int, duration: int) -> Iterator[tuple[int, str]]:
    """Yield scheduled departures using one Bernoulli trial per second and approach."""
    rng = random.Random(seed)
    bins = len(demand.rates[0])
    for second in range(duration):
        bin_index = second * bins // duration
        for direction, rates in zip(APPROACHES, demand.rates, strict=True):
            if rng.random() < rates[bin_index] / 3600:
                yield second, direction
