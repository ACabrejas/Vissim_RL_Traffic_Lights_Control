"""Convert the plain junction descriptions to checked SUMO networks."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET

from .pedestrian_network import (
    NETCONVERT_OPTIONS, PedestrianJunction, describe_crossings, vehicle_links, write_exclusive_program,
)
from .sumo_tools import sumo_binary

if TYPE_CHECKING:
    from .junctions import Junction


_TLS = "junction"


@dataclass(frozen=True)
class JunctionNetwork:
    xml: bytes
    tls: str
    greens: tuple[str, ...]
    lanes: tuple[str, ...]
    served_lanes: tuple[tuple[int, ...], ...]
    stage_names: tuple[str, ...]
    pedestrians: tuple[PedestrianJunction, ...] = ()


def _convert(scenario, nodes, edges, connections, pedestrians):
    executable = sumo_binary("netconvert")
    with TemporaryDirectory(prefix="junctionrl-junction-") as temp:
        directory = Path(temp)
        for name, root in (("nodes", nodes), ("edges", edges), ("connections", connections)):
            ET.ElementTree(root).write(directory / f"{name}.xml", encoding="utf-8")
        result = subprocess.run(
            [executable, "--node-files", "nodes.xml", "--edge-files", "edges.xml",
             "--connection-files", "connections.xml", "--no-turnarounds",
             *(NETCONVERT_OPTIONS if pedestrians else ()),
             "--output-file", "network.xml"],
            cwd=directory, capture_output=True, text=True, check=False,
        )
        if result.returncode:
            raise RuntimeError(f"netconvert failed for {scenario}: {result.stderr.strip()}")
        return ET.parse(directory / "network.xml").getroot()


def _signal_data(root, expected, scenario):
    links = vehicle_links(root, _TLS)
    actual = [tuple(link.attrib[key] for key in ("from", "to", "fromLane", "toLane")) for link in links]
    if (len(actual) != len(expected) or set(actual) != set(expected)
            or [int(link.attrib["linkIndex"]) for link in links] != list(range(len(expected)))):
        raise ValueError(f"Unexpected signal connections for {scenario}.")
    junction = root.find(f"junction[@id='{_TLS}']")
    internal_lanes = junction.attrib["intLanes"].split()
    requests = [internal_lanes.index(link.attrib["via"]) for link in links]
    foes = {int(row.attrib["index"]): int(row.attrib["foes"], 2) for row in junction.findall("request")}
    return actual, requests, foes


def _configure_signal(root, junction, connections, lanes, scenario, pedestrians):
    actual, requests, foes = _signal_data(root, connections, scenario)
    link_movements = [connections[link] for link in actual]
    links_by_lane = {lane: set() for lane in lanes}
    for index, (origin, _, from_lane, _) in enumerate(actual):
        links_by_lane[f"{origin}_{from_lane}"].add(index)
    greens, served_lanes = [], []
    for stage in junction.stages:
        if not stage.movements or set(stage.movements) - set(link_movements):
            raise ValueError(f"Unknown or empty movements for {scenario} stage {stage.name}.")
        active = {index for index, movement in enumerate(link_movements) if movement in stage.movements}
        for a, b in combinations(sorted(active), 2):
            if foes[requests[a]] & (1 << requests[b]) or foes[requests[b]] & (1 << requests[a]):
                raise ValueError(f"Conflicting connections in {scenario} stage {stage.name}: "
                                 f"{actual[a]} and {actual[b]}.")
        greens.append("".join("G" if index in active else "r" for index in range(len(actual))))
        served_lanes.append(tuple(index for index, links in enumerate(links_by_lane.values()) if links <= active))

    if len(set(greens)) != len(greens) or len({stage.name for stage in junction.stages}) != len(greens):
        raise ValueError(f"Duplicate selectable stages for {scenario}.")
    if any(all(greens[stage][link] == "r" for stage in junction.cycle) for link in range(len(actual))):
        raise ValueError(f"Fixed cycle leaves unserved connections for {scenario}.")

    if pedestrians:
        greens = [green.ljust(len(pedestrians.walk_state), "r") for green in greens]
        write_exclusive_program(root, pedestrians, (greens[stage] for stage in junction.cycle))
        return tuple(greens), tuple(served_lanes)

    logic = root.find(f"tlLogic[@id='{_TLS}']")
    for phase in logic.findall("phase"):
        logic.remove(phase)
    for stage in junction.cycle:
        green = greens[stage]
        ET.SubElement(logic, "phase", duration="24", state=green)
        ET.SubElement(logic, "phase", duration="3", state=green.replace("G", "y"))
        ET.SubElement(logic, "phase", duration="3", state="r" * len(green))
    return tuple(greens), tuple(served_lanes)


@lru_cache(maxsize=16)
def build_network(scenario: str, junction: Junction, pedestrians: bool = False) -> JunctionNetwork:
    nodes, edges, connections = ET.Element("nodes"), ET.Element("edges"), ET.Element("connections")
    ET.SubElement(nodes, "node", id=_TLS, x="0", y="0", type="traffic_light")
    expected, lanes = {}, []
    receiving = {arm.name: arm.receiving_lanes for arm in junction.approaches}
    for arm in junction.approaches:
        x, y = arm.endpoint_m
        ET.SubElement(nodes, "node", id=arm.name, x=str(x), y=str(y), type="dead_end")
        incoming = sorted({origin for movement in arm.movements for origin, _ in movement.lanes})
        destinations = {movement.destination for movement in arm.movements}
        if (not incoming or incoming != list(range(len(incoming))) or len(destinations) != len(arm.movements)
                or any(move.share <= 0 or not move.lanes for move in arm.movements)
                or sum(move.share for move in arm.movements) != 100):
            raise ValueError(f"Invalid lane connections or movement shares for {scenario} approach {arm.name}.")
        ET.SubElement(edges, "edge", {"from": arm.name, "to": _TLS}, id=f"i{arm.name}",
                      speed=str(arm.speed_m_s), numLanes=str(len(incoming)))
        ET.SubElement(edges, "edge", {"from": _TLS, "to": arm.name}, id=f"o{arm.name}",
                      speed=str(arm.speed_m_s), numLanes=str(arm.receiving_lanes))
        lanes.extend(f"i{arm.name}_{lane + pedestrians}" for lane in incoming)
        for move in arm.movements:
            for origin, target in move.lanes:
                if move.destination == arm.name or not 0 <= target < receiving.get(move.destination, 0):
                    raise ValueError(f"Invalid receiving lane for {scenario} movement {arm.name}>{move.destination}.")
                link = f"i{arm.name}", f"o{move.destination}", str(origin + pedestrians), str(target + pedestrians)
                if link in expected:
                    raise ValueError(f"Duplicate connection for {scenario}: {link}.")
                expected[link] = f"{arm.name}>{move.destination}"
                # Every turn is protected, so no driver waits at a second stop line inside the junction.
                attributes = dict(zip(("from", "to", "fromLane", "toLane"), link))
                # netconvert inserts sidewalks at index zero after loading the plain connections.
                attributes.update(fromLane=str(origin), toLane=str(target))
                ET.SubElement(connections, "connection", attributes, contPos="0")

    root = _convert(scenario, nodes, edges, connections, pedestrians)
    walking = describe_crossings(root, _TLS) if pedestrians else None
    greens, served_lanes = _configure_signal(root, junction, expected, lanes, scenario, walking)
    return JunctionNetwork(
        ET.tostring(root, encoding="utf-8", xml_declaration=True), _TLS, greens,
        tuple(lanes), served_lanes, tuple(stage.name for stage in junction.stages),
        (walking,) if walking else (),
    )
