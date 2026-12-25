"""An isolated two-stage intersection controlled with SUMO."""

from __future__ import annotations

import os
import random
import subprocess
import sys
from contextlib import redirect_stdout
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from importlib.resources import as_file, files
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from uuid import uuid4
from xml.etree import ElementTree as ET

from .control import SignalInterval, TwoStageTiming
from .demand import APPROACHES, DEMAND, PROFILES, DemandProfile, iter_departures
from .observations import Observation, Sample
from .pedestrian_network import build_packaged_network
from .pedestrians import SUMO_OPTIONS as PEDESTRIAN_OPTIONS, PedestrianService, validate_rate
from .fleet import finalize_routes
from .traffic_accounting import due_vehicles, trip_accounting, trip_populations
from .rewards import queue_sum
from .sumo_tools import sumo_binary as _sumo_binary
from .scenarios import (
    AXIS_BY_APPROACH, DEFAULT_SCENARIO, OPPOSITE, RIGHT, SCENARIOS, Scenario, get_scenario,
)


LANES = tuple(lanes[0] for lanes in SCENARIOS[DEFAULT_SCENARIO].lanes_by_approach)
ROUTES = {direction: f"i{direction} o{exit_direction}" for direction, exit_direction in OPPOSITE.items()}
AXES = ("north_south", "east_west")
SIGNALS = SCENARIOS[DEFAULT_SCENARIO].signals
GREEN = SIGNALS["green"]
AMBER = SIGNALS["amber"]
MAX_SEED = 2**31 - 1
QueueReward = Callable[[tuple[int, int, int, int]], float]
_START_LOCK = Lock()


@dataclass(frozen=True)
class Step:
    observation: Observation
    reward: float
    done: bool
    seconds: int
    time: int


def _write_routes(
    path: Path, seed: int, duration: int, demand: DemandProfile = PROFILES["balanced"],
    scenario: Scenario = SCENARIOS[DEFAULT_SCENARIO],
) -> tuple[int, int]:
    routes = ET.Element("routes")
    for direction, edges in ROUTES.items():
        ET.SubElement(routes, "route", id=direction, edges=edges)
    if scenario.right_turn_share:
        for direction, exit_direction in RIGHT.items():
            ET.SubElement(routes, "route", id=f"{direction}_right", edges=f"i{direction} o{exit_direction}")
    # Movement selection has its own stream so scheduled arrivals match across layouts.
    movement_rng = random.Random(f"{seed}:right_turns")
    multilane = {
        approach for approach, count in zip(APPROACHES, scenario.lanes_per_approach, strict=True)
        if count > 1
    }
    scheduled = [0, 0]
    for index, (second, direction) in enumerate(iter_departures(demand, seed, duration)):
        route = direction
        if scenario.right_turn_share and movement_rng.random() < scenario.right_turn_share:
            route = f"{direction}_right"
        attributes = {"id": f"v{index}", "route": route, "depart": str(second)}
        if direction in multilane:
            attributes["departLane"] = "free"
        ET.SubElement(routes, "vehicle", attributes)
        scheduled[AXIS_BY_APPROACH[direction]] += 1
    ET.ElementTree(routes).write(path, encoding="utf-8", xml_declaration=True)
    return scheduled[0], scheduled[1]


_PLAYBACK_DELAY_MS = ContextVar("sumo_playback_delay_ms", default=None)


def _start_connection(command: list[str]):
    default = "libsumo" if os.name == "nt" else "traci"
    backend = os.environ.get("RL_TSC_BACKEND", default)
    delay = _PLAYBACK_DELAY_MS.get()
    if delay is not None:
        binary = _sumo_binary("sumo-gui", beside=command[0])
        command = [binary, *command[1:], "--start", "--delay", str(delay)]
        backend = "traci"
    with _START_LOCK:
        if backend == "libsumo":
            try:
                import libsumo
            except ImportError as error:
                raise RuntimeError("Install libsumo==1.29.0 for in-process SUMO.") from error
            if libsumo.isLoaded():
                raise RuntimeError("libsumo supports one active simulation per process.")
            try:
                libsumo.start(command)
            except BaseException:
                if libsumo.isLoaded():
                    libsumo.close()
                raise
            return libsumo
        if backend == "traci":
            import traci

            label = f"junctionrl-{uuid4().hex}"
            try:
                with redirect_stdout(sys.stderr):
                    traci.start(command, numRetries=2, label=label,
                                stdout=subprocess.DEVNULL, doSwitch=False)
            except BaseException:
                if traci.connection.has(label):
                    traci.getConnection(label).close()
                raise
            return traci.getConnection(label)
        raise ValueError("RL_TSC_BACKEND must be libsumo or traci")


class SingleCross:
    """Run one seeded episode. Stage 0 serves north–south, 1 serves east–west.

    Restart with a new context manager for each episode. The reward function
    receives the four halting counts at the end of each decision.
    """

    def __init__(
        self, *, seed: int, duration: int = 3600,
        timing: TwoStageTiming = TwoStageTiming(), reward_fn: QueueReward = queue_sum,
        on_sample: Callable[[Sample], None] | None = None,
        demand: DemandProfile = PROFILES["balanced"],
        scenario: str = DEFAULT_SCENARIO, composition='cars', pedestrians: int = 0,
    ):
        if type(seed) is not int or not 0 <= seed <= MAX_SEED:
            raise ValueError(f"seed must be an integer between 0 and {MAX_SEED}")
        if type(duration) is not int or duration < 1:
            raise ValueError("duration must be a positive integer number of seconds")
        self.seed = seed
        self.duration = duration
        self.timing = timing
        self.demand = demand
        layout = get_scenario(scenario)
        self.scenario = scenario
        self.composition = composition
        self._layout = layout
        self._signals = layout.signals
        self._lanes_by_approach = layout.lanes_by_approach
        self._pedestrian_service = None
        self._pedestrian_network = None
        if validate_rate(pedestrians):
            source = files("junctionrl").joinpath("data", layout.network_filename).read_bytes()
            self._pedestrian_network, self._lanes_by_approach, self._signals, walking = build_packaged_network(
                source, layout.lanes_by_approach, tuple(layout.signals.items()), layout.signal_links,
            )
            self._pedestrian_service = PedestrianService(
                walking, pedestrians, seed, duration, minimum_green_s=timing.minimum_green_s,
            )
        self._lanes_by_axis = tuple(
            {lane for approach in self._lanes_by_approach[axis::2] for lane in approach}
            for axis in range(2)
        )
        self.reward_fn = reward_fn
        self.on_sample = on_sample
        self.on_second = None
        self.time = 0
        self.stage = 0
        self._green_age = 0
        self._last_green_stage = None
        self._stage_switches = 0
        self._green_seconds = [0, 0]
        self._occupied_red = [0, 0]
        self._max_occupied_red = [0, 0]
        self._axis_queue_seconds = [0, 0]
        self._queue_seconds = 0
        self._queues = (0, 0, 0, 0)
        self._connection = None
        self._directory = None
        self._mode = None

    def __enter__(self) -> SingleCross:
        if self._directory is not None:
            raise RuntimeError("Create a new SingleCross for each episode.")
        try:
            from traci.constants import LAST_STEP_VEHICLE_HALTING_NUMBER
        except ImportError as error:
            raise RuntimeError("TraCI is required. Install junctionrl[sumo].") from error
        binary = _sumo_binary()
        self._directory = TemporaryDirectory(prefix="junctionrl-")
        directory = Path(self._directory.name)
        routes = directory / "demand.rou.xml"
        self._routes = routes
        self._tripinfo = directory / "trips.xml"
        self._halting_count = LAST_STEP_VEHICLE_HALTING_NUMBER
        try:
            self._scheduled_by_axis = _write_routes(
                routes, self.seed, self.duration, self.demand, self._layout,
            )
            self._routes_sha256 = finalize_routes(routes, self.composition, self.seed, self._pedestrian_service)
            with as_file(files("junctionrl").joinpath("data", self._layout.network_filename)) as network:
                if self._pedestrian_network:
                    network = directory / "pedestrian.net.xml"
                    network.write_bytes(self._pedestrian_network)
                command = [
                    binary, "--net-file", str(network), "--route-files", str(routes),
                    "--seed", str(self.seed), "--no-step-log", "true",
                    "--time-to-teleport", "-1",
                    "--tripinfo-output", str(self._tripinfo),
                    "--tripinfo-output.write-unfinished", "true",
                    "--tripinfo-output.write-undeparted", "true",
                    *(PEDESTRIAN_OPTIONS if self._pedestrian_service else ()),
                ]
                self._connection = _start_connection(command)
            for approach in self._lanes_by_approach:
                for lane in approach:
                    self._connection.lane.subscribe(lane, (self._halting_count,))
            self._set_signal(self._signals["green"][0], initial=True)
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

    def _set_signal(self, state: str, *, initial=False):
        if self._pedestrian_service:
            self._pedestrian_service.apply_vehicle_states(self._connection, {"cross": state}, initial=initial)
        else:
            self._connection.trafficlight.setRedYellowGreenState("cross", state)

    def _advance(self, interval: SignalInterval):
        seconds_left = interval.seconds
        service = self._pedestrian_service
        while seconds_left and self.time < self.duration:
            pedestrian_second = service is not None and service.advance(self._connection)
            if not pedestrian_second:
                self.stage = interval.stage
                if service:
                    self._set_signal(self._signals[interval.indication][self.stage])
                seconds_left -= 1
            self._connection.simulationStep()
            if service:
                service.sample(self._connection)
            self.time += 1
            results = self._connection.lane.getAllSubscriptionResults()
            self._queues = tuple(
                sum(int(results[lane][self._halting_count]) for lane in approach)
                for approach in self._lanes_by_approach
            )
            if self.on_second:
                self.on_second(self._connection, self._queues)
            self._queue_seconds += sum(self._queues)
            serving = self.stage if not pedestrian_second and interval.indication == "green" else None
            if serving is not None:
                if self._last_green_stage is not None and serving != self._last_green_stage:
                    self._stage_switches += 1
                self._last_green_stage = serving
                self._green_age += 1
                self._green_seconds[serving] += 1
            elif not pedestrian_second:
                self._green_age = 0
            for axis in range(2):
                queued = self._queues[axis] + self._queues[axis + 2]
                self._axis_queue_seconds[axis] += queued
                # Count consecutive seconds with a queue and no green service,
                # including clearance. A queue can contain different vehicles.
                self._occupied_red[axis] = self._occupied_red[axis] + 1 if (
                    queued and axis != serving
                ) else 0
                self._max_occupied_red[axis] = max(
                    self._max_occupied_red[axis], self._occupied_red[axis],
                )
            if self.on_sample is not None:
                indication = service.vehicle_indication if pedestrian_second else interval.indication
                self.on_sample(Sample(self.time, self.stage, indication, self._queues))

    def _begin_step(self, mode: str) -> int:
        if self._connection is None:
            raise RuntimeError("Start a new episode with `with SingleCross(...) as env`.")
        if self._mode is not None and self._mode != mode:
            raise RuntimeError("Use one control mode per episode.")
        self._mode = mode
        return self.time

    def _end_step(self, start: int) -> Step:
        done = self.time == self.duration
        if done:
            self._close()  # Flush tripinfo before reading it.
        reward = float(self.reward_fn(self._queues))
        return Step(self.observe(), reward, done, self.time - start, self.time)

    def observe(self) -> Observation:
        return Observation(self._queues, self.stage, self._green_age, self.time)

    def decision_constraints(self) -> dict:
        """Describe the stage choices under adaptive timing at the current second."""
        choices = sorted({self.timing.adaptive(self.stage, request, first=self.time == 0,
                          green_age_s=self._green_age)[-1].stage for request in range(2)})
        return dict(stage=self.stage, green=self._green_age, feasible_stages=choices)

    def _execute(self, plan: tuple[SignalInterval, ...]):
        for interval in plan:
            if self.time == self.duration:
                break
            if not self._pedestrian_service:
                self._set_signal(self._signals[interval.indication][interval.stage])
            self._advance(interval)

    def step(self, action: int) -> Step:
        plan = self.timing.adaptive(
            self.stage, action, first=self.time == 0, green_age_s=self._green_age,
        )
        start = self._begin_step("adaptive")
        self._execute(plan)
        return self._end_step(start)

    def fixed_step(self) -> Step:
        start = self._begin_step("fixed")
        self._execute(self.timing.fixed(self.stage))
        if self.time < self.duration:
            self.stage = 1 - self.stage
            if not self._pedestrian_service:
                self._set_signal(self._signals["green"][self.stage])
        return self._end_step(start)

    def metrics(self, *, detailed: bool = False) -> dict:
        """Summarize a finished episode, while still inside its context."""
        if self.time != self.duration or not self._tripinfo.is_file():
            raise RuntimeError("Metrics are available after the final step inside the episode context.")
        trips = ET.parse(self._tripinfo).getroot().findall("tripinfo")
        result = _traffic_metrics(trips, sum(self._scheduled_by_axis), self._queue_seconds, self.duration,
                                  due=due_vehicles(self._routes, self.duration))
        result["routes_sha256"] = self._routes_sha256
        if self._pedestrian_service:
            result["pedestrians"] = self._pedestrian_service.metrics(self._tripinfo)
        if detailed:
            result.update(
                stage_switches=self._stage_switches,
                green_seconds_by_axis=dict(zip(AXES, self._green_seconds, strict=True)),
                max_occupied_red_s_by_axis=dict(zip(AXES, self._max_occupied_red, strict=True)),
                by_axis={
                    axis: _traffic_metrics(
                        [trip for trip in trips if trip.attrib.get("departLane") in self._lanes_by_axis[index]],
                        self._scheduled_by_axis[index],
                        self._axis_queue_seconds[index], self.duration,
                    )
                    for index, axis in enumerate(AXES)
                },
            )
        return result


def _traffic_metrics(trips, scheduled, queue_seconds, duration, *, due=None) -> dict:
    trips, arrived, pending = trip_populations(trips)
    loss = sum(float(trip.attrib["timeLoss"]) for trip in arrived)
    waiting = sum(float(trip.attrib["waitingTime"]) for trip in arrived)
    return {
        "scheduled": scheduled,
        "arrived": len(arrived),
        "inserted": len(trips),
        "mean_arrival_time_loss_s": loss / len(arrived) if arrived else None,
        "mean_arrival_wait_s": waiting / len(arrived) if arrived else None,
        "mean_queue_vehicles": queue_seconds / duration,
        "vehicle_time_loss_s": sum(float(trip.attrib["timeLoss"]) for trip in trips),
        "vehicle_wait_s": sum(float(trip.attrib["waitingTime"]) for trip in trips),
        **trip_accounting(scheduled, trips, arrived, pending, due=due, cutoff=duration),
    }
