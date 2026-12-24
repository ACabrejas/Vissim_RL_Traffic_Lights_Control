"""Regenerate the toolkit's four-arm networks from their geometry and movements."""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from junctionrl.scenarios import DEFAULT_SCENARIO, SCENARIOS, Scenario
from junctionrl.sumo_tools import sumo_binary


ARMS = {"N": (0, 1), "E": (1, 0), "S": (0, -1), "W": (-1, 0)}


def validate_signals(network: ET.ElementTree, scenario: Scenario):
    controlled = network.findall("connection[@tl='cross']")
    links = {
        int(link.attrib["linkIndex"]): (link.attrib["from"], link.attrib["to"],
                                      int(link.attrib["fromLane"]), int(link.attrib["toLane"]))
        for link in controlled
    }
    if len(links) != len(controlled) or links != dict(enumerate(scenario.signal_links)):
        raise ValueError(f"Unexpected signal order: {links}")

    junction = network.find("junction[@id='cross']")
    internal_lanes = junction.attrib["intLanes"].split()
    request_by_link = {
        int(link.attrib["linkIndex"]): internal_lanes.index(link.attrib["via"])
        for link in controlled
    }
    foes = {int(request.attrib["index"]): int(request.attrib["foes"], 2)
            for request in junction.findall("request")}
    signals = scenario.signals
    green, amber = signals["green"], signals["amber"]
    phases = tuple(phase.attrib["state"] for phase in network.findall("tlLogic[@id='cross']/phase"))
    if phases != (green[0], amber[0], green[1], amber[1]):
        raise ValueError(f"Unexpected signal phases: {phases}")
    for state in green:
        served = [request_by_link[index] for index, signal in enumerate(state) if signal == "G"]
        if any(foes[request] & (1 << other) for request in served for other in served):
            raise ValueError(f"Conflicting movements for signal state {state}")


def build(output: Path, scenario: Scenario = SCENARIOS[DEFAULT_SCENARIO]):
    nodes = ET.Element("nodes")
    edges = ET.Element("edges")
    connections = ET.Element("connections")
    ET.SubElement(nodes, "node", id="cross", x="0", y="0", type="traffic_light")
    for (arm, (dx, dy)), count in zip(ARMS.items(), scenario.lanes_per_approach, strict=True):
        x, y = dx * scenario.arm_length_m, dy * scenario.arm_length_m
        ET.SubElement(nodes, "node", id=arm, x=str(x), y=str(y), type="dead_end")
        for name, start, end in (("i" + arm, arm, "cross"), ("o" + arm, "cross", arm)):
            ET.SubElement(edges, "edge", {"from": start, "to": end}, id=name,
                          speed="13.89", numLanes=str(count))
    for start, end, incoming, outgoing in scenario.signal_links:
        ET.SubElement(connections, "connection", {"from": start, "to": end},
                      fromLane=str(incoming), toLane=str(outgoing))

    with TemporaryDirectory() as folder:
        temp = Path(folder)
        for name, root in (("nodes", nodes), ("edges", edges), ("connections", connections)):
            ET.ElementTree(root).write(temp / f"{name}.xml")
        subprocess.run([
            sumo_binary("netconvert"),
            "--node-files", "nodes.xml", "--edge-files", "edges.xml",
            "--connection-files", "connections.xml", "--no-turnarounds",
            "--output-file", "network.xml",
        ], cwd=temp, check=True)
        network = ET.parse(temp / "network.xml")
        validate_signals(network, scenario)
        network.write(output, encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    data = Path(__file__).resolve().parents[1] / "src/junctionrl/data"
    for scenario in SCENARIOS.values():
        build(data / scenario.network_filename, scenario)
