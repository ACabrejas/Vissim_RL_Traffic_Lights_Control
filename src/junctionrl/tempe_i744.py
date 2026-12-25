"""Pinned SUMO assets and fixed demand windows for Sim2Signal Tempe i744."""

from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from types import MappingProxyType
from xml.etree import ElementTree as ET

from .junction_builder import JunctionNetwork
from .stages import StageTiming


SCENARIO = "tempe_i744"
TLS_ID = "744"
SOURCE_REVISION = "3d191f1a2b30b8dd8965544d9705895d64d210d5"
SOURCE_URL = (
    f"https://github.com/DaRL-LibSignal/Sim2Signal/tree/{SOURCE_REVISION}/data/raw_data/tempe/i744"
)
LICENSE = "CC BY 4.0"
NET_SHA256 = "da83fb33f65cd76b88f247dba565053c6c64fc99b4d71efecd4e96364d5f7945"
ROUTES_SHA256 = "0698a478e663d71af2a673d682007fc79ab324d216bc9de59ba2ce3f3528c022"
CONFIG_SHA256 = "ba92aabd12f062e0eacdb4b8331304a85c1fc0964d5a6d200d407590143b5aa8"

MAX_DURATION_S = 1200
CYCLE = (0, 1, 2, 3)
APPROACH_COUNT = 4
TIMING = StageTiming(minimum_green_s=9, amber_s=5, all_red_s=2, maximum_green_s=50)

_ARMS = {"118": "N", "152": "E", "495": "S", "77": "W"}
_STAGE_NAMES = (
    "East–west through and right", "East–west protected left and U-turn",
    "North–south through and right", "North–south protected left",
)
_GREENS = (
    "rrrrGGGGrrrrrrrGGGGrr",
    "rrrrrrrrGGrrrrrrrrrGG",
    "GGGrrrrrrrGGGGrrrrrrr",
    "rrrGrrrrrrrrrrGrrrrrr",
)


@dataclass(frozen=True)
class DemandWindow:
    role: str
    begin_s: int
    end_s: int
    scheduled: int


WINDOWS = MappingProxyType({
    30: DemandWindow("training", 27000, 28200, 1058),
    31: DemandWindow("training", 28200, 29400, 1054),
    40: DemandWindow("validation", 29400, 30600, 1051),
    50: DemandWindow("evaluation", 30600, 31800, 1052),
    51: DemandWindow("evaluation", 31800, 33000, 1052),
    52: DemandWindow("evaluation", 33000, 34200, 1046),
})


@dataclass(frozen=True)
class ControlledLink:
    index: int
    incoming_lane: str
    outgoing_lane: str
    origin: str
    destination: str
    direction: str


@lru_cache(maxsize=2)
def _asset(name, expected_sha256):
    resource = files("junctionrl").joinpath("data", name)
    contents = resource.read_bytes()
    if sha256(contents).hexdigest() != expected_sha256:
        raise ValueError(f"Tempe i744 source digest differs for {name}.")
    return contents


@lru_cache(maxsize=1)
def _geometry():
    source = _asset(f"{SCENARIO}.net.xml", NET_SHA256)
    root = ET.fromstring(source)
    junction = root.find(f"junction[@id='{TLS_ID}']")
    connections = sorted(root.findall(f"connection[@tl='{TLS_ID}']"),
                         key=lambda item: int(item.attrib["linkIndex"]))
    lanes = tuple(junction.attrib["incLanes"].split())
    links = tuple(ControlledLink(
        index=int(connection.attrib["linkIndex"]),
        incoming_lane=f"{connection.attrib['from']}_{connection.attrib['fromLane']}",
        outgoing_lane=f"{connection.attrib['to']}_{connection.attrib['toLane']}",
        origin=_ARMS[connection.attrib["from"].split("_")[0]],
        destination=_ARMS[connection.attrib["to"].split("_")[1]],
        direction=connection.attrib["dir"],
    ) for connection in connections)
    served_lanes = tuple(tuple(
        index for index, lane in enumerate(lanes)
        if all(green[link.index] == "G" for link in links if link.incoming_lane == lane)
    ) for green in _GREENS)
    # Native link 14 yields to links 1 and 2 during the N–S through phase and
    # stays permissive through its yellow. The protected plan serves it in stage 3.
    network = JunctionNetwork(source, TLS_ID, _GREENS, lanes, served_lanes, _STAGE_NAMES)
    return network, links


def build_network() -> JunctionNetwork:
    """Read verified geometry and expose the four protected stages to JunctionEnv."""
    return _geometry()[0]


def controlled_links() -> tuple[ControlledLink, ...]:
    """Return the incoming/outgoing lane and movement for each SUMO signal index."""
    return _geometry()[1]


def window(seed: int, duration: int) -> DemandWindow:
    """Resolve the source interval for a fixed Tempe run."""
    if type(seed) is not int or seed not in WINDOWS:
        raise ValueError(f"Tempe i744 requires a route seed from {tuple(WINDOWS)}.")
    if type(duration) is not int or not 1 <= duration <= MAX_DURATION_S:
        raise ValueError(f"Tempe i744 duration must be between 1 and {MAX_DURATION_S} seconds.")
    available = WINDOWS[seed]
    if duration == MAX_DURATION_S:
        return available
    begin_s = available.begin_s
    end_s = begin_s + duration
    source = _asset(f"{SCENARIO}.rou.xml", ROUTES_SHA256)
    scheduled = sum(begin_s <= Decimal(vehicle.attrib["depart"]) < end_s
                    for vehicle in ET.fromstring(source).findall("vehicle"))
    return DemandWindow(available.role, begin_s, end_s, scheduled)


def write_routes(path: Path, seed: int, duration: int) -> int:
    """Copy one source window into a zero-based SUMO route file."""
    selected = window(seed, duration)
    source = ET.fromstring(_asset(f"{SCENARIO}.rou.xml", ROUTES_SHA256))
    routes = ET.Element("routes")
    routes.extend(source.findall("vType"))
    scheduled = 0
    for vehicle in source.findall("vehicle"):
        depart = Decimal(vehicle.attrib["depart"])
        if selected.begin_s <= depart < selected.end_s:
            vehicle.set("depart", str(depart - selected.begin_s))
            routes.append(vehicle)
            scheduled += 1
    if scheduled != selected.scheduled:
        raise ValueError("Tempe i744 scheduled departures differ from the pinned window.")
    ET.ElementTree(routes).write(path, encoding="utf-8", xml_declaration=True)
    return scheduled


def route_provenance(seed: int, duration: int) -> dict:
    """Describe the authored route window using values safe to serialize in evidence."""
    selected = window(seed, duration)
    return {
        "scenario": SCENARIO,
        "source_url": SOURCE_URL,
        "source_revision": SOURCE_REVISION,
        "source_license": LICENSE,
        "source_net_sha256": NET_SHA256,
        "source_routes_sha256": ROUTES_SHA256,
        "source_config_sha256": CONFIG_SHA256,
        "source_trace_count": 1,
        "route_seed": seed,
        "window_role": selected.role,
        "source_begin_s": selected.begin_s,
        "source_end_s": selected.end_s,
        "scheduled": selected.scheduled,
    }
