"""Geometry for static maps and for the signal overlay on a microscopic replay."""
from importlib.resources import files
from xml.etree import ElementTree as ET

from junctionrl.corridor import Corridor
from junctionrl.corridor_network import SCENARIOS as CORRIDORS, build_network
from junctionrl.junctions import JUNCTIONS, build_junction
from junctionrl.scenarios import SCENARIOS

LAYOUTS = (*SCENARIOS, *JUNCTIONS, *CORRIDORS)
TITLES = dict(zip(LAYOUTS, (
    "Single cross", "Short blocks", "Right turns", "Arterial lanes",
    "Urban T-junction", "Arterial cross", "Protected cross", "Skewed arterial",
    "Five-leg junction", "Corridor T-junction", "Signal pair", "Three signals", "Short pair"
), strict=True))


def _points(shape):
    return [tuple(map(float, pair.split(","))) for pair in shape.split()]


def geometry(name, pedestrians=False):
    """Unprojected SUMO metres, x east and y north. Use each link's own TLS index."""
    if name in JUNCTIONS:
        net = build_junction(name, pedestrians)
        xml, titles, states = net.xml, net.stage_names, {net.tls: net.greens}
    elif name in CORRIDORS:
        net = build_network(name, Corridor(scenario=name).spacing, pedestrians)
        xml, titles = net.xml, ("North–south", "East–west")
        states = {jid: (d["G0"], d["G1"]) for jid, d in zip(net.junctions, net.states, strict=True)}
    else:
        if pedestrians:
            raise ValueError("Use vehicle-only geometry for the two-stage packaged maps")
        layout = SCENARIOS[name]
        xml = files("junctionrl").joinpath("data", layout.network_filename).read_bytes()
        titles, states = ("North–south", "East–west"), {"cross": layout.signals["green"]}

    root = ET.fromstring(xml)
    paths = {}
    lanes = []
    for edge in root.findall("edge"):
        kind = edge.get("function", "road")
        for lane in edge.findall("lane"):
            path = paths[lane.get("id")] = _points(lane.attrib["shape"])
            if kind in ("walkingarea", "internal"):
                continue
            use = "walk" if kind == "road" and lane.get("allow") == "pedestrian" else kind
            lanes.append(dict(id=lane.get("id"), path=path, kind=use, width=float(lane.get("width", 3.2))))

    nodes = []
    for jid, greens in states.items():
        node = root.find(f"junction[@id='{jid}']")
        stages = [dict(name=title, state=state) for title, state in zip(titles, greens, strict=True)]
        connections = sorted(root.findall(f"connection[@tl='{jid}']"), key=lambda c: int(c.get("linkIndex")))
        links = []
        for c in connections:
            start = c.get("from") + "_" + c.get("fromLane")
            end = c.get("to") + "_" + c.get("toLane")
            via = c.get("via")
            if via:
                path = [paths[start][-1], *paths[via], paths[end][0]]
            else:
                # A controlled pedestrian crossing has no internal via lane.
                path = paths[end]
            links.append(dict(index=int(c.get("linkIndex")), fromLane=start, toLane=end,
                              path=path, crossing=not via))
        nodes.append(dict(id=jid, x=float(node.get("x")), y=float(node.get("y")),
                          shape=_points(node.attrib["shape"]), stages=stages, links=links))
    return dict(scenario=name, title=TITLES[name], lanes=lanes, nodes=nodes)
