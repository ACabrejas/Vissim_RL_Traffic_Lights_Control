"""Build and verify the lane and signal metadata used by the corridor simulator."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from .demand import APPROACHES
from .pedestrian_network import (
    NETCONVERT_OPTIONS, PedestrianJunction, describe_crossings, vehicle_links, write_exclusive_program,
)
from .scenarios import AXIS_BY_APPROACH, OPPOSITE
from .sumo_tools import sumo_binary


SCENARIOS = {"tee": 1, "pair": 2, "arterial3": 3, "short_pair": 2}
SPEED_M_S = 12
TERMINAL_ARM_M = 180
SIDE_ARM_M = 150
SIGNALS = ("G0", "Y0", "G1", "Y1", "R")
LaneRow = tuple[str | None, str | None, str | None, str | None]


@dataclass(frozen=True)
class CorridorNetwork:
    xml: bytes
    junctions: tuple[str, ...]
    incoming: tuple[LaneRow, ...]
    outgoing: tuple[LaneRow, ...]
    links: tuple[str, ...]
    routes: tuple[tuple[str, tuple[str, ...]], ...]
    states: tuple[dict[str, str], ...]
    pedestrians: tuple[PedestrianJunction, ...] = ()


def _edge(start: str, end: str) -> str:
    return f"{start}_{end}"


def _signal_states(root, junction, movements, pedestrians):
    links = vehicle_links(root, junction)
    if [int(link.attrib["linkIndex"]) for link in links] != list(range(len(movements))):
        raise ValueError(f"Unexpected signal link indices at {junction}.")
    if {(link.attrib["from"], link.attrib["to"]) for link in links} != set(movements):
        raise ValueError(f"Unexpected controlled movements at {junction}.")

    node = root.find(f"junction[@id='{junction}']")
    internal = node.attrib["intLanes"].split()
    requests = [internal.index(link.attrib["via"]) for link in links]
    foes = {
        int(request.attrib["index"]): int(request.attrib["foes"], 2)
        for request in node.findall("request")
    }
    axes = [movements[(link.attrib["from"], link.attrib["to"])] for link in links]
    states = {"R": "r" * len(links)}
    for axis in range(2):
        served = [request for request, approach_axis in zip(requests, axes, strict=True)
                  if approach_axis == axis]
        if any(foes[request] & (1 << other) for request in served for other in served):
            raise ValueError(f"Conflicting axis {axis} movements at {junction}.")
        green = "".join("G" if approach_axis == axis else "r" for approach_axis in axes)
        states[f"G{axis}"] = green
        states[f"Y{axis}"] = green.replace("G", "y")
    if pedestrians:
        return {name: state.ljust(len(pedestrians.walk_state), "r") for name, state in states.items()}
    return states


@lru_cache(maxsize=16)
def build_network(scenario: str, spacing: float, pedestrians: bool = False) -> CorridorNetwork:
    """Generate a compact SUMO network once per process and geometry."""
    junctions = tuple(f"j{i}" for i in range(SCENARIOS[scenario]))
    tee = scenario == "tee"
    nodes = ET.Element("nodes")
    edges = ET.Element("edges")
    connections = ET.Element("connections")

    def node(name, x, y, kind="dead_end"):
        ET.SubElement(nodes, "node", id=name, x=str(x), y=str(y), type=kind)

    def edge(start, end):
        ET.SubElement(edges, "edge", {"from": start, "to": end}, id=_edge(start, end),
                      speed=str(SPEED_M_S), numLanes="1")

    if not tee:
        node("north", 0, TERMINAL_ARM_M)
    node("south", 0, -(len(junctions) - 1) * spacing - TERMINAL_ARM_M)

    incoming, outgoing, movements, routes = [], [], [], []
    links = []
    main = ("north", *junctions, "south")
    if not tee:
        for stream, traversal in (("N", main), ("S", main[::-1])):
            routes.append((stream, tuple(_edge(a, b) for a, b in zip(traversal, traversal[1:]))))
    for index, junction in enumerate(junctions):
        y = -index * spacing
        east, west = f"east{index}", f"west{index}"
        north, south = main[index], main[index + 2]
        node(junction, 0, y, "traffic_light")
        node(east, SIDE_ARM_M, y)
        node(west, -SIDE_ARM_M, y)
        neighbors = dict(zip(APPROACHES, (north, east, south, west), strict=True))
        if tee:
            del neighbors["N"]
        for neighbor in neighbors.values():
            edge(neighbor, junction)
            if neighbor not in junctions:
                edge(junction, neighbor)
        if index:
            links.extend((f"{_edge(north, junction)}_{int(pedestrians)}",
                          f"{_edge(junction, north)}_{int(pedestrians)}"))

        expected = {}
        ins, outs = {}, {}
        for approach, start in neighbors.items():
            turn = "E" if tee and approach == "S" else OPPOSITE[approach]
            end = neighbors[turn]
            entry, exit_ = _edge(start, junction), _edge(junction, end)
            attributes = {"from": entry, "to": exit_, "fromLane": "0", "toLane": "0"}
            if pedestrians:
                attributes["contPos"] = "0"
            ET.SubElement(connections, "connection", attributes)
            expected[entry, exit_] = AXIS_BY_APPROACH[approach]
            ins[approach] = f"{entry}_{int(pedestrians)}"
            outs[approach] = f"{exit_}_{int(pedestrians)}"
            if approach in ("E", "W") or tee:
                stream = approach if approach == "S" else f"{approach}{index}"
                routes.append((stream, (entry, exit_)))
        incoming.append(tuple(ins.get(approach) for approach in APPROACHES))
        outgoing.append(tuple(outs.get(approach) for approach in APPROACHES))
        movements.append(expected)

    executable = sumo_binary("netconvert")
    with TemporaryDirectory(prefix="junctionrl-network-") as temp:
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
        root = ET.parse(directory / "network.xml").getroot()
    walking = tuple(describe_crossings(root, junction) for junction in junctions) if pedestrians else ()
    states = tuple(_signal_states(root, junction, expected, walking[index] if walking else None)
                   for index, (junction, expected) in enumerate(zip(junctions, movements, strict=True)))
    if walking:
        for junction, indications in zip(walking, states, strict=True):
            write_exclusive_program(root, junction, (indications["G0"], indications["G1"]))
    return CorridorNetwork(
        ET.tostring(root, encoding="utf-8", xml_declaration=True), junctions,
        tuple(incoming), tuple(outgoing), tuple(links), tuple(routes), states, walking,
    )
