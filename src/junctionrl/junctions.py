"""Lane geometry, protected signal stages and seeded demand for isolated junctions."""

from dataclasses import dataclass
from heapq import merge
from pathlib import Path
import random
from xml.etree import ElementTree as ET

from .demand import DemandProfile, iter_departures
from .junction_builder import JunctionNetwork, build_network


@dataclass(frozen=True)
class Movement:
    destination: str
    share: int
    lanes: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Approach:
    name: str
    endpoint_m: tuple[int, int]
    speed_m_s: float
    receiving_lanes: int
    movements: tuple[Movement, ...]


@dataclass(frozen=True)
class Stage:
    name: str
    movements: tuple[str, ...]


@dataclass(frozen=True)
class Junction:
    approaches: tuple[Approach, ...]
    stages: tuple[Stage, ...]
    cycle: tuple[int, ...]


def _movement(destination: str, share: int, *lanes: tuple[int, int]) -> Movement:
    return Movement(destination, share, lanes)


def _stage(name: str, *movements: str) -> Stage:
    return Stage(name, movements)


def _split(*approaches: Approach) -> tuple[Stage, ...]:
    return tuple(
        Stage(f"{arm.name} split", tuple(f"{arm.name}>{move.destination}" for move in arm.movements))
        for arm in approaches
    )


_T = (
    Approach("E", (150, 0), 11.1, 1, (
        _movement("W", 82, (0, 0)), _movement("S", 18, (1, 0)),
    )),
    Approach("S", (0, -125), 8.3, 1, (
        _movement("E", 58, (0, 0)), _movement("W", 42, (1, 0)),
    )),
    Approach("W", (-160, 0), 11.1, 1, (
        _movement("S", 16, (0, 0)), _movement("E", 84, (0, 0)),
    )),
)

_ARTERIAL = (
    Approach("N", (0, 220), 13.9, 2, (
        _movement("W", 12, (0, 0)), _movement("S", 68, (0, 0), (1, 1)),
        _movement("E", 20, (2, 0)),
    )),
    Approach("E", (155, 0), 8.3, 1, (
        _movement("N", 32, (0, 0)), _movement("W", 34, (0, 0)), _movement("S", 34, (0, 1)),
    )),
    Approach("S", (0, -200), 13.9, 2, (
        _movement("E", 10, (0, 0)), _movement("N", 74, (0, 0), (1, 1)),
        _movement("W", 16, (2, 0)),
    )),
    Approach("W", (-145, 0), 8.3, 1, (
        _movement("S", 30, (0, 0)), _movement("E", 42, (0, 0)), _movement("N", 28, (0, 1)),
    )),
)

_PROTECTED = (
    Approach("N", (0, 220), 11.1, 2, (
        _movement("W", 12, (0, 0)), _movement("S", 65, (1, 0), (2, 1)),
        _movement("E", 23, (3, 0)),
    )),
    Approach("E", (180, 0), 11.1, 1, (
        _movement("N", 17, (0, 0)), _movement("W", 61, (1, 0)), _movement("S", 22, (2, 1)),
    )),
    Approach("S", (0, -200), 11.1, 2, (
        _movement("E", 16, (0, 0)), _movement("N", 65, (1, 0), (2, 1)),
        _movement("W", 19, (3, 0)),
    )),
    Approach("W", (-185, 0), 11.1, 1, (
        _movement("S", 16, (0, 0)), _movement("E", 62, (1, 0)), _movement("N", 22, (2, 1)),
    )),
)

_SKEWED = (
    Approach("N", (52, 260), 13.9, 2, (
        _movement("W", 12, (0, 0)), _movement("S", 54, (1, 0), (2, 1)),
        _movement("E", 34, (3, 0), (4, 1)),
    )),
    Approach("E", (240, 80), 11.1, 2, (
        _movement("N", 17, (0, 0)), _movement("W", 62, (1, 0), (2, 1)),
        _movement("S", 21, (3, 1)),
    )),
    Approach("S", (-50, -250), 13.9, 2, (
        _movement("E", 13, (0, 0)), _movement("N", 57, (1, 0), (2, 1)),
        _movement("W", 30, (3, 0), (4, 1)),
    )),
    Approach("W", (-225, -75), 11.1, 2, (
        _movement("S", 16, (0, 0)), _movement("E", 61, (1, 0), (2, 1)),
        _movement("N", 23, (3, 1)),
    )),
)

_FIVE_LEG = (
    Approach("N", (0, 230), 11.1, 2, (
        _movement("W", 12, (0, 0)), _movement("S", 63, (1, 0), (2, 1)),
        _movement("E", 25, (3, 1)),
    )),
    Approach("E", (250, -46), 13.9, 2, (
        _movement("NE", 13, (0, 0)), _movement("N", 12, (0, 0)),
        _movement("W", 55, (1, 0), (2, 1)), _movement("S", 20, (3, 1)),
    )),
    Approach("S", (-24, -225), 11.1, 2, (
        _movement("E", 14, (0, 0)), _movement("NE", 9, (0, 0)),
        _movement("N", 59, (1, 0), (2, 1)), _movement("W", 18, (3, 1)),
    )),
    Approach("W", (-225, 41), 13.9, 2, (
        _movement("S", 13, (0, 0)), _movement("E", 63, (1, 0), (2, 1)),
        _movement("NE", 10, (3, 0)), _movement("N", 14, (3, 1)),
    )),
    Approach("NE", (120, 100), 8.3, 1, (
        _movement("N", 30, (0, 0)), _movement("W", 52, (0, 0)), _movement("S", 18, (1, 1)),
    )),
)

_NORTH_SOUTH = _stage("N–S through and right", "N>S", "N>W", "S>N", "S>E")
_EAST_WEST = _stage("E–W through and right", "E>W", "E>N", "W>E", "W>S")
_NORTH_SOUTH_LEFT = _stage("N–S protected left", "N>E", "S>W")
_EAST_WEST_LEFT = _stage("E–W protected left", "E>S", "W>N")

JUNCTIONS = {
    "urban_t": Junction(_T, (
        _stage("E–W main street", "E>W", "W>E", "W>S"),
        *_split(_T[0], _T[1]),
    ), (0, 1, 2)),
    "arterial_cross": Junction(_ARTERIAL, (
        _NORTH_SOUTH, _NORTH_SOUTH_LEFT, *_split(_ARTERIAL[1], _ARTERIAL[3]),
    ), (0, 1, 2, 3)),
    "protected_cross": Junction(_PROTECTED, (
        _NORTH_SOUTH, _EAST_WEST, _NORTH_SOUTH_LEFT, _EAST_WEST_LEFT, *_split(*_PROTECTED),
    ), (2, 0, 3, 1)),
    "skewed_arterial": Junction(_SKEWED, (
        _NORTH_SOUTH, _EAST_WEST,
        _stage("N–S dual left and side-street right", "N>E", "S>W", "E>N", "W>S"),
        _stage("E–W protected left and outer rights", "E>S", "W>N", "N>W", "E>N", "S>E", "W>S"),
        _stage("N split with east right", "N>W", "N>S", "N>E", "E>N"),
        _stage("E split with south and west right", "E>N", "E>W", "E>S", "S>E", "W>S"),
        _stage("S split with west right", "S>E", "S>N", "S>W", "W>S"),
        _stage("W split with north and east right", "W>S", "W>E", "W>N", "N>W", "E>N"),
        _stage("N through with outer rights", "N>S", "N>W", "E>N", "S>E"),
        _stage("S through with outer rights", "S>N", "N>W", "S>E", "W>S"),
    ), (2, 0, 3, 1)),
    "five_leg": Junction(_FIVE_LEG, (
        _stage("N split with perimeter turns", "N>W", "N>S", "N>E", "E>NE", "NE>N", "S>E"),
        _stage("E split with perimeter turns", "E>NE", "E>N", "E>W", "E>S", "S>E", "W>S"),
        _stage("S split with perimeter turns", "S>E", "S>NE", "S>N", "S>W", "N>W", "W>S"),
        _stage("W split with perimeter turns", "W>S", "W>E", "W>NE", "W>N", "N>W", "NE>N"),
        _stage("NE split with perimeter turns", "NE>N", "NE>W", "NE>S", "S>E", "S>NE", "W>S"),
        _stage("N–S through with perimeter turns", "N>S", "S>N", "N>W", "S>E", "E>NE"),
        _stage("E–W through with perimeter turns", "E>W", "W>E", "E>N", "E>NE", "W>S"),
        _stage("N–S protected left with perimeter turns", "N>E", "S>W", "E>NE", "N>W", "NE>N", "S>E", "W>S"),
        _stage("E–W protected left with perimeter turns", "E>S", "W>N", "N>W", "NE>N", "S>E", "W>NE", "W>S"),
        _stage("NE to S with west left", "NE>S", "W>N", "E>NE", "N>W", "NE>N", "S>E", "W>S"),
        _stage("South turns with northeast right", "S>E", "S>NE", "S>W", "N>W", "NE>N", "W>S"),
        _stage("West and northeast diagonal", "NE>W", "W>NE", "W>E", "NE>N", "W>S"),
    ), (0, 1, 2, 3, 4)),
}


def _get_junction(scenario: str) -> Junction:
    if not isinstance(scenario, str) or scenario not in JUNCTIONS:
        raise ValueError(f"scenario must be one of {', '.join(JUNCTIONS)}")
    return JUNCTIONS[scenario]


def _departures(junction, demand, seed, duration):
    names = {arm.name for arm in junction.approaches}
    departures = ((second, name) for second, name in iter_departures(demand, seed, duration)
                  if name in names)
    if "NE" not in names:
        yield from departures
        return

    rates = demand.hourly_rates_by_approach
    branch_rates = tuple(0.45 * (east + west) / 2 for east, west in zip(rates["E"], rates["W"], strict=True))
    branch_rng = random.Random(f"{seed}:northeast_arrivals")
    branch = ((second, "NE") for second in range(duration)
              if branch_rng.random() < branch_rates[second * len(branch_rates) // duration] / 3600)
    yield from merge(departures, branch, key=lambda departure: departure[0])


def write_routes(path: Path, scenario: str, demand: DemandProfile, seed: int, duration: int) -> int:
    """Write sorted vehicle departures and return the number scheduled."""
    junction = _get_junction(scenario)
    routes = ET.Element("routes")
    choices = {}
    for arm in junction.approaches:
        choices[arm.name] = (arm.movements, [movement.share for movement in arm.movements])
        for movement in arm.movements:
            destination = movement.destination
            ET.SubElement(routes, "route", id=f"{arm.name}_{destination}", edges=f"i{arm.name} o{destination}")
    movement_rngs = {name: random.Random(f"{seed}:junction_movements:{name}") for name in choices}
    count = 0
    for second, name in _departures(junction, demand, seed, duration):
        movements, weights = choices[name]
        movement = movement_rngs[name].choices(movements, weights=weights)[0]
        ET.SubElement(routes, "vehicle", id=f"v{count}", route=f"{name}_{movement.destination}",
                      depart=str(second), departLane="best")
        count += 1
    ET.ElementTree(routes).write(path, encoding="utf-8", xml_declaration=True)
    return count


def build_junction(scenario: str, pedestrians: bool = False) -> JunctionNetwork:
    """Return the cached SUMO network and its checked stage and lane metadata."""
    return build_network(scenario, _get_junction(scenario), pedestrians)
