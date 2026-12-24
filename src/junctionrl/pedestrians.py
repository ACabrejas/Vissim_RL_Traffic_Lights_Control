"""Seeded sidewalk demand and exclusive pedestrian signal service."""

from collections import defaultdict
from pathlib import Path
import random
from xml.etree import ElementTree as ET

from .pedestrian_network import PedestrianJunction


SUMO_OPTIONS = ("--collision.check-junctions", "true",
                "--intermodal-collision.action", "warn")
_AMBER_S = 3
_VEHICLE_CLEARANCE_S = 4
_MAX_VEHICLE_CLEARANCE_S = 16
_WALK_S = 10
_MIN_VEHICLE_S = 25
_PERSON_PREFIX = "walk."


def validate_rate(rate):
    if type(rate) is not int or not 0 <= rate <= 3600:
        raise ValueError("pedestrians must be an integer from 0 to 3600 persons/hour per junction.")
    return rate


class PedestrianService:
    """Provide a demand-actuated all-walk phase with both clearance directions."""

    def __init__(self, junctions: tuple[PedestrianJunction, ...], rate: int, seed: int, duration: int,
                 *, minimum_green_s: int = 6):
        self.junctions = junctions
        self.rate, self.seed, self.duration = rate, seed, duration
        self.scheduled = 0
        self.crossed = set()
        self.completed_crossings = 0
        self.waiting_persons = 0
        self.person_collisions = 0
        self.vehicle_collisions = 0
        self.service_seconds = 0
        self.walk_phases = 0
        self.deferred_walk_phases = 0
        self._crossing_edges = {cross.edge for junction in junctions for cross in junction.crossings}
        self._clearance_s = max(junction.clearance_s for junction in junctions)
        self._last_states = {}
        self._green_seconds = dict.fromkeys((junction.tls for junction in junctions), 0)
        self._minimum_green_s = minimum_green_s
        self._phase = "vehicle"
        self._elapsed = 0
        self._clear_seconds = 0
        self._crossing_occupied = False
        self._on_crossing = set()
        self._waiting = False

    def write_routes(self, path: Path) -> None:
        """Merge independent pedestrian arrivals into the existing sorted vehicle file."""
        root = ET.parse(path).getroot()
        ET.SubElement(root, "vType", id="sidewalk-walker", vClass="pedestrian",
                      maxSpeed="1.4", speedFactor="1", speedDev="0")
        departures = defaultdict(list)
        for junction in self.junctions:
            times = random.Random(f"{self.seed}:walk-times:{junction.tls}")
            routes = random.Random(f"{self.seed}:walk-routes:{junction.tls}")
            for second in range(self.duration):
                if times.random() < self.rate / 3600:
                    crossing = routes.choice(junction.crossings)
                    reverse = routes.randrange(2)
                    if reverse:
                        start, end = crossing.outgoing, crossing.incoming
                        depart_pos, arrival_pos = "4", "-4"
                    else:
                        start, end = crossing.incoming, crossing.outgoing
                        depart_pos, arrival_pos = "-4", "4"
                    person = ET.Element("person", id=f"{_PERSON_PREFIX}{self.scheduled}",
                                        type="sidewalk-walker", depart=str(second), departPos=depart_pos)
                    ET.SubElement(person, "walk", edges=f"{start} {end}", arrivalPos=arrival_pos)
                    departures[second].append(person)
                    self.scheduled += 1
        static = [element for element in root if "depart" not in element.attrib]
        timed = [element for element in root if "depart" in element.attrib]
        timed.extend(person for people in departures.values() for person in people)
        root[:] = static + sorted(timed, key=lambda element: float(element.attrib["depart"]))
        ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)

    def apply_vehicle_states(self, connection, states, *, initial=False) -> None:
        """Set the requested vehicle indications on a second of vehicle service."""
        for tls, state in states.items():
            if initial or "G" not in state and "g" not in state:
                self._green_seconds[tls] = 0
            elif state != self._last_states.get(tls):
                self._green_seconds[tls] = 1
            else:
                self._green_seconds[tls] += 1
        self._apply_states(connection, states)

    def _apply_states(self, connection, states):
        for junction, state in states.items():
            if state != self._last_states.get(junction):
                connection.trafficlight.setRedYellowGreenState(junction, state)
                self._last_states[junction] = state

    def _transition(self, phase):
        self._phase, self._elapsed = phase, 0
        if phase == "walk":
            self.walk_phases += 1

    @property
    def vehicle_indication(self):
        return "amber" if self._phase == "amber" else "all_red"

    def _vehicles_clear(self, connection):
        # Occupancy includes a long vehicle whose front has left the internal lane.
        return not any(
            connection.lane.getLastStepOccupancy(lane) > 1e-9
            for junction in self.junctions for lane in junction.internal_lanes
        )

    def advance(self, connection) -> bool:
        """Apply pedestrian indications when needed and report whether to pause vehicle timing."""
        if self._phase == "vehicle":
            recent_green = any(0 < age < self._minimum_green_s for age in self._green_seconds.values())
            if not self._waiting or self._elapsed < _MIN_VEHICLE_S or recent_green:
                self._elapsed += 1
                return False
            self._amber = {
                tls: state.replace("G", "y").replace("g", "y")
                for tls, state in self._last_states.items()
            }
            self._clear_seconds = 0
            self._transition("amber")
        elif self._phase == "amber" and self._elapsed >= _AMBER_S:
            self._transition("vehicle_clearance")
        elif self._phase == "vehicle_clearance":
            self._clear_seconds = self._clear_seconds + 1 if self._vehicles_clear(connection) else 0
            if self._clear_seconds >= _VEHICLE_CLEARANCE_S:
                self._transition("walk")
            elif self._elapsed >= _MAX_VEHICLE_CLEARANCE_S:
                self.deferred_walk_phases += 1
                self._transition("vehicle")
                self._elapsed = 1
                return False
        elif self._phase == "walk" and self._elapsed >= _WALK_S:
            self._transition("walk_clearance")
        elif (self._phase == "walk_clearance" and self._elapsed >= self._clearance_s
              and not self._crossing_occupied):
            self._transition("vehicle")
            self._elapsed = 1
            return False

        if self._phase == "amber":
            states = self._amber
        elif self._phase == "walk":
            states = {junction.tls: junction.walk_state for junction in self.junctions}
        else:
            states = {junction.tls: "r" * len(junction.walk_state) for junction in self.junctions}
        self._apply_states(connection, states)
        self._elapsed += 1
        self.service_seconds += 1
        return True

    def sample(self, connection) -> None:
        """Record crossing occupancy, actual entries, waiting demand, and collisions."""
        self._waiting = False
        self.waiting_persons = 0
        self.max_wait_s = 0.0
        on_crossing = set()
        for person in connection.person.getIDList():
            edge = connection.person.getRoadID(person)
            if edge in self._crossing_edges:
                on_crossing.add(person)
            elif person not in self.crossed:
                self._waiting = True
                if connection.person.getSpeed(person) < 0.1:
                    self.waiting_persons += 1
                    if getattr(self, "measure_wait", False):
                        self.max_wait_s = max(self.max_wait_s, connection.person.getWaitingTime(person))
        self._crossing_occupied = bool(on_crossing)
        self.crossed.update(on_crossing)
        self.completed_crossings += len(self._on_crossing - on_crossing)
        self._on_crossing = on_crossing
        for collision in connection.simulation.getCollisions():
            if collision.victim.startswith(_PERSON_PREFIX) or collision.collider.startswith(_PERSON_PREFIX):
                self.person_collisions += 1
            else:
                self.vehicle_collisions += 1

    def metrics(self, path: Path) -> dict:
        people = ET.parse(path).getroot().findall("personinfo")
        completed = []
        for person in people:
            walk = person.find("walk")
            if walk is not None and float(walk.attrib["arrival"]) >= 0:
                completed.append(walk)

        def mean(field):
            return sum(float(walk.attrib[field]) for walk in completed) / len(completed) if completed else None

        return {
            "scheduled": self.scheduled,
            "departed": len(people),
            "entered_crossing": len(self.crossed),
            "completed_crossing": self.completed_crossings,
            "arrived": len(completed),
            "unfinished": self.scheduled - len(completed),
            "mean_arrival_travel_time_s": mean("duration"),
            "mean_arrival_wait_s": mean("waitingTime"),
            "walk_phases": self.walk_phases,
            "deferred_walk_phases": self.deferred_walk_phases,
            "service_seconds": self.service_seconds,
            "vehicle_person_collisions": self.person_collisions,
            "vehicle_collisions": self.vehicle_collisions,
        }
