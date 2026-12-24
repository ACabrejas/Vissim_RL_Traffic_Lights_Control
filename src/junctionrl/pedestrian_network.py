"""SUMO sidewalk, crossing and signal metadata for pedestrian-enabled networks."""

from dataclasses import dataclass
from functools import lru_cache
from math import ceil
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET


NETCONVERT_OPTIONS = ("--sidewalks.guess", "--sidewalks.guess.max-speed", "40", "--crossings.guess")


@dataclass(frozen=True)
class Crossing:
    edge: str
    incoming: str
    outgoing: str


@dataclass(frozen=True)
class PedestrianJunction:
    tls: str
    walk_state: str
    crossings: tuple[Crossing, ...]
    clearance_s: int
    internal_lanes: tuple[str, ...]


def describe_crossings(root, junction):
    edges = {edge.attrib["id"]: edge for edge in root.findall("edge")}
    links = root.findall(f"connection[@tl='{junction}']")
    crossing_links = [
        link for link in links if edges[link.attrib["to"]].get("function") == "crossing"
    ]
    active = {int(link.attrib["linkIndex"]) for link in crossing_links}
    active.update(int(link.attrib["linkIndex2"])
                  for link in crossing_links if "linkIndex2" in link.attrib)
    signal_count = max(int(link.attrib["linkIndex"]) for link in links) + 1
    signal_count = max(signal_count, max(active, default=-1) + 1)
    crossings, lengths = [], []
    for edge_id in sorted({link.attrib["to"] for link in crossing_links}):
        edge = edges[edge_id]
        arm_edges = [edges[arm] for arm in edge.attrib["crossingEdges"].split()]
        incoming, = (arm.attrib["id"] for arm in arm_edges if arm.attrib["to"] == junction)
        outgoing, = (arm.attrib["id"] for arm in arm_edges if arm.attrib["from"] == junction)
        for arm in (incoming, outgoing):
            if edges[arm].find("lane[@index='0']").get("allow") != "pedestrian":
                raise ValueError(f"Missing exclusive sidewalk on {arm}.")
        crossings.append(Crossing(edge_id, incoming, outgoing))
        lengths.append(float(edge.find("lane").attrib["length"]))
    arm_count = sum(edge.get("to") == junction for edge in edges.values())
    if len(crossings) != arm_count or not crossings:
        raise ValueError(f"Missing signal-controlled crossings at {junction}.")
    # All internal vehicle lanes, including both halves of a split turn.
    internal_lanes = tuple(
        lane.attrib["id"] for edge in edges.values()
        if edge.get("function") == "internal" and edge.attrib["id"].startswith(f":{junction}_")
        for lane in edge.findall("lane")
    )
    return PedestrianJunction(
        junction,
        "".join("G" if index in active else "r" for index in range(signal_count)),
        tuple(crossings),
        ceil(max(lengths) / 0.8) + 2,
        internal_lanes,
    )


def vehicle_links(root, junction):
    """Return only the vehicle connections, in signal-link order."""
    return sorted(
        (link for link in root.findall(f"connection[@tl='{junction}']")
         if not link.attrib["from"].startswith(":")),
        key=lambda link: int(link.attrib["linkIndex"]),
    )


def vehicle_lane(lane):
    edge, index = lane.rsplit("_", 1)
    return f"{edge}_{int(index) + 1}"


def write_exclusive_program(root, junction, greens):
    """Keep the saved network's fallback program separate by traffic mode."""
    logic = root.find(f"tlLogic[@id='{junction.tls}']")
    red = "r" * len(junction.walk_state)
    for phase in logic.findall("phase"):
        logic.remove(phase)
    for green in greens:
        ET.SubElement(logic, "phase", duration="24", state=green)
        ET.SubElement(logic, "phase", duration="3", state=green.replace("G", "y"))
        ET.SubElement(logic, "phase", duration="4", state=red)
    ET.SubElement(logic, "phase", duration="10", state=junction.walk_state)
    ET.SubElement(logic, "phase", duration=str(junction.clearance_s), state=red)


@lru_cache(maxsize=4)
def build_packaged_network(xml, lane_rows, signal_items, old_links):
    """Add SUMO sidewalks to a packaged cross while preserving vehicle movements."""
    from .sumo_tools import sumo_binary

    with TemporaryDirectory(prefix="junctionrl-walk-") as temp:
        directory = Path(temp)
        (directory / "vehicle.net.xml").write_bytes(xml)
        result = subprocess.run(
            [sumo_binary("netconvert"), "--sumo-net-file", "vehicle.net.xml",
             *NETCONVERT_OPTIONS, "--output-file", "mixed.net.xml"],
            cwd=directory, capture_output=True, text=True, check=False,
        )
        if result.returncode:
            raise RuntimeError(f"netconvert failed to add sidewalks: {result.stderr.strip()}")
        root = ET.parse(directory / "mixed.net.xml").getroot()
    junction = describe_crossings(root, "cross")
    indices = {}
    for link in vehicle_links(root, "cross"):
        indices[(link.attrib["from"], link.attrib["to"], int(link.attrib["fromLane"]) - 1,
                 int(link.attrib["toLane"]) - 1)] = int(link.attrib["linkIndex"])
    if set(indices) != set(old_links):
        raise ValueError("Adding sidewalks changed the packaged vehicle movements.")
    states = {}
    for name, pair in signal_items:
        remapped = []
        for state in pair:
            padded = ["r"] * len(junction.walk_state)
            for vehicle_link, indication in zip(old_links, state, strict=True):
                padded[indices[vehicle_link]] = indication
            remapped.append("".join(padded))
        states[name] = tuple(remapped)
    write_exclusive_program(root, junction, states["green"])
    return (
        ET.tostring(root, encoding="utf-8", xml_declaration=True),
        tuple(tuple(vehicle_lane(lane) for lane in row) for row in lane_rows),
        states,
        (junction,),
    )
