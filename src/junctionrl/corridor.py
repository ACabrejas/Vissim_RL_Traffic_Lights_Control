"""SUMO episodes for the tee and bidirectional signal corridors."""

from __future__ import annotations

from heapq import merge
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from .corridor_network import SCENARIOS, SIGNALS, SPEED_M_S, build_network
from .demand import APPROACHES, PROFILES, DemandProfile, iter_departures
from .pedestrians import SUMO_OPTIONS as PEDESTRIAN_OPTIONS, PedestrianService, validate_rate
from .plans import TIMING
from .fleet import finalize_routes
from .traffic_accounting import due_vehicles, trip_accounting, trip_populations
from .sumo import MAX_SEED, _start_connection, _sumo_binary


_BLOCKED_DISTANCE_M = 12  # Approximately two stopped vehicles, including gaps.


def _count(scenario: str) -> int:
    if not isinstance(scenario, str) or scenario not in SCENARIOS:
        raise ValueError(f"scenario must be one of {', '.join(SCENARIOS)}")
    return SCENARIOS[scenario]


def _profile(demand: str | DemandProfile) -> DemandProfile:
    if isinstance(demand, DemandProfile):
        return demand
    if not isinstance(demand, str) or demand not in PROFILES:
        raise ValueError(f"demand must be one of {', '.join(PROFILES)} or a DemandProfile")
    return PROFILES[demand]


def mean_rates(scenario: str, demand: str | DemandProfile) -> tuple[tuple[float, ...], ...]:
    """Mean hourly rates by junction and NESW approach, with zero for the absent tee arm."""
    count = _count(scenario)
    row = tuple(sum(rates) / len(rates) for rates in _profile(demand).rates)
    if scenario == "tee":
        row = (0.0, *row[1:])
    return (row,) * count


def _side_departures(demand, seed, duration, junction_index):
    side_seed = random.Random(f"{seed}:corridor-side:{junction_index}").getrandbits(64)
    for second, approach in iter_departures(demand, side_seed, duration):
        if approach in ("E", "W"):
            yield second, f"{approach}{junction_index}"


def _write_routes(path, routes, demand, seed, duration, count):
    root = ET.Element("routes")
    ET.SubElement(root, "vType", id="car", speedFactor="1", speedDev="0")
    scheduled = dict.fromkeys((stream for stream, _ in routes), 0)
    for stream, edges in routes:
        ET.SubElement(root, "route", id=stream, edges=" ".join(edges))
    # Main boundary arrivals match the existing approach streams. Each junction
    # has a separate RNG for side arrivals so adding a junction preserves them.
    main = ((second, approach) for second, approach in iter_departures(demand, seed, duration)
            if approach in ("N", "S") and approach in scheduled)
    sides = (_side_departures(demand, seed, duration, index) for index in range(count))
    for second, stream in merge(main, *sides, key=lambda arrival: arrival[0]):
        ET.SubElement(root, "vehicle", id=f"{stream}.{scheduled[stream]}", type="car",
                      route=stream, depart=str(second))
        scheduled[stream] += 1
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return scheduled


class Corridor:
    """Run one seeded, one-second-resolution episode with SUMO.

    The caller schedules all signal clearances. The signals, queues and downstream
    measurements use north-to-south junction order and NESW approach order.
    """

    def __init__(
        self, *, scenario: str = "pair", demand: str | DemandProfile = "arterial",
        seed: int = 1001, duration: int = 600, spacing: float | None = None,
        composition='cars', pedestrians: int = 0,
    ):
        self.count = _count(scenario)
        self.demand = _profile(demand)
        if type(seed) is not int or not 0 <= seed <= MAX_SEED:
            raise ValueError(f"seed must be an integer between 0 and {MAX_SEED}")
        if type(duration) is not int or duration < 1:
            raise ValueError("duration must be a positive integer number of seconds")
        if scenario == "tee":
            if spacing is not None:
                raise ValueError("spacing applies to layouts with multiple signals")
            spacing = 0
        elif spacing is None:
            spacing = 45 if scenario == "short_pair" else 180
        elif type(spacing) not in (int, float) or not 25 <= spacing < float("inf"):
            raise ValueError("spacing must be a finite distance of at least 25 metres")
        self.scenario, self.seed, self.duration, self.spacing = scenario, seed, duration, spacing
        self.composition = composition
        self.pedestrians = validate_rate(pedestrians)
        self._pedestrian_service = None
        self.on_second = None
        self.time = 0
        self.queues = self.downstream = ((0, 0, 0, 0),) * self.count
        self.stop_lines = ()
        self._queue_seconds = [[0, 0, 0, 0] for _ in range(self.count)]
        self._blocked_seconds = self._teleports = 0
        self._directory = self._connection = None
        self._last_signals = (None,) * self.count
        self._indications = ("R",) * self.count

    def __enter__(self) -> Corridor:
        if self._directory is not None:
            raise RuntimeError("Create a new Corridor for each episode.")
        try:
            from traci.constants import LAST_STEP_VEHICLE_HALTING_NUMBER
        except ImportError as error:
            raise RuntimeError("SUMO is required. Install junctionrl[sumo].") from error

        self._network = build_network(self.scenario, self.spacing, bool(self.pedestrians))
        if self.pedestrians:
            self._pedestrian_service = PedestrianService(
                self._network.pedestrians, self.pedestrians, self.seed, self.duration,
                minimum_green_s=TIMING.minimum_green_s,
            )
        self._directory = TemporaryDirectory(prefix="junctionrl-corridor-")
        directory = Path(self._directory.name)
        network = directory / "network.net.xml"
        routes = directory / "demand.rou.xml"
        self._routes = routes
        self._tripinfo = directory / "trips.xml"
        self._halt = LAST_STEP_VEHICLE_HALTING_NUMBER
        try:
            network.write_bytes(self._network.xml)
            self._scheduled = _write_routes(
                routes, self._network.routes, self.demand, self.seed, self.duration, self.count,
            )
            self._routes_sha256 = finalize_routes(routes, self.composition, self.seed, self._pedestrian_service)
            connection = self._connection = _start_connection([
                _sumo_binary(), "--net-file", str(network), "--route-files", str(routes),
                "--seed", str(self.seed), "--no-step-log", "true",
                "--time-to-teleport", "-1", "--collision.action", "warn",
                "--tripinfo-output", str(self._tripinfo),
                "--tripinfo-output.write-unfinished", "true",
                "--tripinfo-output.write-undeparted", "true",
                *(PEDESTRIAN_OPTIONS if self._pedestrian_service else ()),
            ])
            self.simulator_version = connection.getVersion()[1]
            for lane in {lane for row in (*self._network.incoming, *self._network.outgoing)
                         for lane in row if lane is not None}:
                connection.lane.subscribe(lane, (self._halt,))
            if self.scenario != "tee":
                self._north_y = connection.junction.getPosition("north")[1]
                self.stop_lines = tuple(self._north_y - connection.lane.getShape(north)[-1][1]
                                        for north, *_ in self._network.incoming)
            self._set_signals(("R",) * self.count)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_exc):
        try:
            self._close()
        finally:
            if self._directory is not None:
                self._directory.cleanup()

    def _close(self):
        connection, self._connection = self._connection, None
        if connection is not None:
            connection.close()

    def _set_signals(self, signals):
        if self._pedestrian_service:
            self._pedestrian_service.apply_vehicle_states(self._connection, {
                junction: states[indication] for junction, states, indication in zip(
                    self._network.junctions, self._network.states, signals, strict=True,
                )
            })
            self._last_signals = signals
            return
        for junction, states, before, after in zip(
            self._network.junctions, self._network.states, self._last_signals, signals, strict=True,
        ):
            if before != after:
                self._connection.trafficlight.setRedYellowGreenState(junction, states[after])
        self._last_signals = signals

    def advance(self, signals) -> None:
        """Advance one second, calling a lazy signal controller during vehicle service."""
        if self._connection is None or self.time == self.duration:
            raise RuntimeError("Advance an active Corridor before its final second.")
        connection = self._connection
        service = self._pedestrian_service
        if not callable(signals):
            signals = self._validate_signals(signals)
        if service is None or not service.advance(connection):
            self._set_signals(self._validate_signals(signals()) if callable(signals) else signals)
            self._indications = self._last_signals
        elif service.vehicle_indication == "amber":
            self._indications = tuple(signal.replace("G", "Y") for signal in self._last_signals)
        else:
            self._indications = ("R",) * self.count
        connection.simulationStep()
        if service:
            service.sample(connection)
        self.time += 1
        results = connection.lane.getAllSubscriptionResults()
        halted = {lane: int(values[self._halt]) for lane, values in results.items()}
        self.queues = tuple(tuple(halted.get(lane, 0) for lane in row) for row in self._network.incoming)
        if self.on_second:
            self.on_second(connection, tuple(q for row in self.queues for q in row))
        self.downstream = tuple(tuple(halted.get(lane, 0) for lane in row) for row in self._network.outgoing)
        for totals, row in zip(self._queue_seconds, self.queues, strict=True):
            for index, queue in enumerate(row):
                totals[index] += queue
        self._blocked_seconds += sum(
            any(connection.vehicle.getLanePosition(vehicle) <= _BLOCKED_DISTANCE_M
                and connection.vehicle.getSpeed(vehicle) < 0.1
                for vehicle in connection.lane.getLastStepVehicleIDs(lane))
            for lane in self._network.links if halted[lane]
        )
        self._teleports += connection.simulation.getStartingTeleportNumber()

    def _validate_signals(self, signals):
        signals = tuple(signals)
        if len(signals) != self.count or any(signal not in SIGNALS for signal in signals):
            raise ValueError(f"Provide {self.count} indications chosen from {', '.join(SIGNALS)}.")
        return signals

    def positions(self) -> dict[str, float]:
        """Return active southbound through vehicles' distances from the north entrance."""
        connection = self._connection
        if connection is None:
            raise RuntimeError("Read vehicle positions while the Corridor is active.")
        if self.scenario == "tee":
            return {}
        return {vehicle: self._north_y - connection.vehicle.getPosition(vehicle)[1]
                for vehicle in connection.vehicle.getIDList() if vehicle.startswith("N.")}

    def metrics(self) -> dict:
        """Summarize a completed episode inside its context."""
        if self.time != self.duration:
            raise RuntimeError("Metrics are available after the final second inside the episode context.")
        self._close()
        if not self._tripinfo.is_file():
            raise RuntimeError("Metrics are available after the final second inside the episode context.")
        trips = ET.parse(self._tripinfo).getroot().findall("tripinfo")
        trips, arrived, pending = trip_populations(trips)
        arrivals = dict.fromkeys(self._scheduled, 0)
        for trip in arrived:
            arrivals[trip.attrib["id"].split(".", 1)[0]] += 1
        side = (2,) if self.scenario == "tee" else (1, 3)
        result = {
            "simulator_version": self.simulator_version,
            "scheduled": sum(self._scheduled.values()),
            "routes_sha256": self._routes_sha256,
            "inserted": len(trips),
            "arrived": len(arrived),
            **trip_accounting(
                sum(self._scheduled.values()), trips, arrived, pending,
                due=due_vehicles(self._routes, self.duration), cutoff=self.duration,
            ),
            "scheduled_by_stream": dict(self._scheduled),
            "arrived_by_stream": arrivals,
            "mean_arrival_travel_time_s": (
                sum(float(trip.attrib["duration"]) for trip in arrived) / len(arrived)
                if arrived else None
            ),
            "stops": sum(int(trip.attrib["waitingCount"]) for trip in trips),
            "mean_queue_vehicles": sum(map(sum, self._queue_seconds)) / self.duration,
            "mean_side_queue_vehicles": sum(row[index] for row in self._queue_seconds
                                            for index in side) / self.duration,
            "blocked_internal_link_seconds": self._blocked_seconds,
            "teleports": self._teleports,
            "queue_vehicle_seconds_by_approach": [
                dict(zip(APPROACHES, row, strict=True)) for row in self._queue_seconds
            ],
        }
        if self._pedestrian_service:
            result["pedestrians"] = self._pedestrian_service.metrics(self._tripinfo)
        return result
