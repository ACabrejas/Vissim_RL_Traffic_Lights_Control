"""Assign SUMO vehicle classes without changing the scheduled routes or times."""

import math
from hashlib import sha256
from collections.abc import Mapping
from pathlib import Path
from random import Random
from xml.etree import ElementTree as ET


# Illustrative shares. SUMO supplies class-specific dimensions and dynamics.
FLEETS = {
    "cars": {"passenger": 1.0},
    "mixed_urban": {"passenger": .83, "delivery": .10, "bus": .04, "truck": .03},
    "freight": {"passenger": .65, "delivery": .15, "truck": .20},
    "bus_corridor": {"passenger": .80, "delivery": .06, "bus": .12, "truck": .02},
}
_COLORS = {"passenger": "87,157,217", "delivery": "249,180,65",
           "bus": "201,52,71", "truck": "129,101,177"}


def shares(composition):
    if isinstance(composition, str):
        if composition not in FLEETS:
            raise ValueError(f"Choose a composition from {tuple(FLEETS)}")
        return FLEETS[composition]
    if (not isinstance(composition, Mapping) or set(composition) - _COLORS.keys()
            or any(type(p) not in (int, float) or not 0 <= p <= 1 for p in composition.values())
            or not math.isclose(math.fsum(composition.values()), 1.0, abs_tol=1e-9)):
        raise ValueError("Use passenger, delivery, bus and truck shares that sum to one")
    return dict(sorted(composition.items()))


def assign_fleet(path: Path, composition, seed: int):
    """Draw a class per vehicle from a separate stream. Preserve the original car-only XML."""
    weights = shares(composition)
    if weights.get("passenger") == 1:
        return
    routes = ET.parse(path)
    for cls in weights:
        routes.getroot().insert(0, ET.Element("vType", id=cls, vClass=cls, color=_COLORS[cls]))
    vehicles = routes.findall("vehicle")
    rng = Random(f"{seed}:vehicle_composition")
    types = rng.choices(list(weights), weights=list(weights.values()), k=len(vehicles))
    for vehicle, cls in zip(vehicles, types, strict=True):
        vehicle.set("type", cls)
    routes.write(path, encoding="utf-8", xml_declaration=True)


def finalize_routes(path, composition, seed, pedestrian_service):
    """Fingerprint the complete departure plan passed to SUMO, before insertion."""
    assign_fleet(path, composition, seed)
    if pedestrian_service:
        pedestrian_service.write_routes(path)
    return sha256(path.read_bytes()).hexdigest()
