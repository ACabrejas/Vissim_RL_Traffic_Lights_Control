"""Gymnasium environment for SUMO junctions with protected movements."""

from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

import gymnasium as gym
import numpy as np

from .demand import PROFILES, DemandProfile
from .detector_fault import QueueDropout
from .junctions import JUNCTIONS, build_junction, write_routes
from .observations import stage_observation
from .pedestrians import SUMO_OPTIONS as PEDESTRIAN_OPTIONS, PedestrianService, validate_rate
from .fleet import finalize_routes
from .rewards import queue_sum
from .reference_control import REFERENCE_IDS, TEMPE_SCENARIO, actuated_request, pressure_request, webster_request
from .stages import JUNCTION_FIXED_GREEN_S, JUNCTION_STAGE_TIMING, StageClock, StageTiming, stage_mask
from .sumo import MAX_SEED, _start_connection, _sumo_binary, _traffic_metrics
from .traffic_accounting import due_vehicles, trip_populations


class JunctionEnv(gym.Env):
    """Request a green stage at a fixed interval (three seconds by default). Observe queues by incoming lane."""

    metadata = {"render_modes": []}
    _sumo_options = ()

    def __init__(self, scenario="protected_cross", *, duration=900,
                 demand: DemandProfile = PROFILES["balanced"], reward_fn=queue_sum,
                 timing=None, stage_indices=None,
                 composition='cars', pedestrians: int = 0, decision_s: int = 3, fixed_green_s=None,
                 evaluation_reference=None, detector_dropout=None):
        if type(decision_s) is not int or decision_s < 1:
            raise ValueError("decision_s must be a positive integer")
        self.decision_s = decision_s
        self.on_trips = None
        if type(duration) is not int or duration < 1:
            raise ValueError("duration must be a positive integer")
        if not isinstance(demand, DemandProfile):
            raise ValueError("Use a DemandProfile from junctionrl.demand")
        self._benchmark = None
        if scenario == TEMPE_SCENARIO:
            from . import tempe_i744

            self._benchmark = tempe_i744
            if (composition != "cars" or pedestrians or duration > tempe_i744.MAX_DURATION_S
                    or (timing is not None and timing != tempe_i744.TIMING)):
                raise ValueError("Tempe i744 uses its pinned fleet, windows and signal timing")
        if timing is None:
            timing = self._benchmark.TIMING if self._benchmark else JUNCTION_STAGE_TIMING
        if not isinstance(timing, StageTiming) or not callable(reward_fn):
            raise TypeError("Provide StageTiming and a callable reward_fn.")
        if (fixed_green_s is not None and (type(fixed_green_s) is not int or fixed_green_s < timing.minimum_green_s
                or (timing.maximum_green_s is not None and fixed_green_s > timing.maximum_green_s))):
            raise ValueError("fixed_green_s must be within the configured stage green durations")
        self.fixed_green_s = (min(JUNCTION_FIXED_GREEN_S, timing.maximum_green_s or JUNCTION_FIXED_GREEN_S)
                              if fixed_green_s is None else fixed_green_s)
        self.scenario, self.duration, self.demand = scenario, duration, demand
        self.composition = composition
        self.on_second = None
        self.timing, self.reward_fn = timing, reward_fn
        self.pedestrians = validate_rate(pedestrians)
        if evaluation_reference and (self.pedestrians or decision_s != 1 or timing.maximum_green_s is None
                                     or evaluation_reference[0] not in REFERENCE_IDS):
            raise ValueError("Evaluation references require an opt-in controller and a one-second vehicle-only clock")
        if detector_dropout and self.pedestrians:
            raise ValueError("Detector dropout requires a vehicle-only junction")
        self._pedestrian_service = None
        self._evaluation_reference = evaluation_reference
        self._detector_dropout = detector_dropout
        self._dropout = None
        self.network = net = (self._benchmark.build_network() if self._benchmark
                              else build_junction(scenario, bool(self.pedestrians)))
        selected = tuple(range(len(net.greens))) if stage_indices is None else tuple(stage_indices)
        if (len(selected) < 2 or any(type(i) is not int or not 0 <= i < len(net.greens)
                                    for i in selected) or len(set(selected)) != len(selected)):
            raise ValueError("Choose at least two distinct valid stage indices.")
        self.greens = tuple(net.greens[i] for i in selected)
        self._stage_indices = selected
        vehicle_links = (net.pedestrians[0].walk_state.count("r") if net.pedestrians else len(self.greens[0]))
        if any("G" not in column for column in zip(*(green[:vehicle_links] for green in self.greens),
                                                   strict=True)):
            raise ValueError("Selected stages must serve every controlled movement.")
        self.stage_names = tuple(net.stage_names[i] for i in selected)
        self._served = tuple(net.served_lanes[i] for i in selected)
        stock_cycle = self._benchmark.CYCLE if self._benchmark else JUNCTIONS[scenario].cycle
        self._cycle = stock_cycle if stage_indices is None else tuple(range(len(selected)))
        self.action_space = gym.spaces.Discrete(len(selected))
        limit = len(selected) - 1
        approach_count = self._benchmark.APPROACH_COUNT if self._benchmark else len(JUNCTIONS[scenario].approaches)
        high = [duration * approach_count] * len(net.lanes)
        high.extend([limit, duration, timing.amber_s + timing.all_red_s, limit, 1])
        self.observation_space = gym.spaces.Box(0, np.asarray(high, dtype=np.float32))
        self._resources = ExitStack()
        self._conn = None

    def _observe(self):
        return np.asarray(stage_observation(self._observed_queues(), self.clock, self.time, self.duration),
                          dtype=np.float32)

    def _observed_queues(self):
        return self._dropout.queues(self.time, self.queues) if self._dropout else self.queues

    def reset(self, *, seed=None, options=None):
        from traci.constants import LAST_STEP_VEHICLE_HALTING_NUMBER

        super().reset(seed=seed)
        self.close()
        traffic_seed = (options["sumo_seed"] if options and "sumo_seed" in options
                        else int(self.np_random.integers(MAX_SEED + 1)))
        if type(traffic_seed) is not int or not 0 <= traffic_seed <= MAX_SEED:
            raise ValueError(f"sumo_seed must be between 0 and {MAX_SEED}")
        self.time = self._queue_seconds = self._teleports = self._collisions = 0
        self._signal_states = Counter()
        self._signal_phases = Counter()
        self._signal_decisions = self._forced_changes = 0
        self._single_feasible_decisions = 0
        self._signal_trace = None
        self.clock = StageClock(len(self.greens), self.timing, self._cycle[0])
        self.queues = (0,) * len(self.network.lanes)
        self._dropout = (QueueDropout(self._detector_dropout, traffic_seed,
                                      self.network.lanes.index(self._detector_dropout["lane_id"]))
                         if self._detector_dropout else None)
        self._reference_trace = []
        self._reference_ends = Counter()
        self._actuation_ends = []
        self._absence_s = 0
        self._halt = LAST_STEP_VEHICLE_HALTING_NUMBER
        self._pedestrian_service = (
            PedestrianService(self.network.pedestrians, self.pedestrians, traffic_seed, self.duration,
                              minimum_green_s=self.timing.minimum_green_s)
            if self.pedestrians else None
        )
        with ExitStack() as stack:
            directory = Path(stack.enter_context(TemporaryDirectory(prefix="rl-junction-")))
            net, routes = directory / "junction.net.xml", directory / "routes.rou.xml"
            self._routes = routes
            self._tripinfo = directory / "trips.xml"
            net.write_bytes(self.network.xml)
            if self._benchmark:
                self._scheduled = self._benchmark.write_routes(routes, traffic_seed, self.duration)
                self._routes_sha256 = sha256(routes.read_bytes()).hexdigest()
                self._benchmark_provenance = self._benchmark.route_provenance(traffic_seed, self.duration)
            else:
                self._scheduled = write_routes(routes, self.scenario, self.demand, traffic_seed, self.duration)
                self._routes_sha256 = finalize_routes(routes, self.composition, traffic_seed, self._pedestrian_service)
            conn = _start_connection([
                _sumo_binary(), "--net-file", str(net), "--route-files", str(routes),
                "--no-step-log", "true", "--seed", str(traffic_seed), "--time-to-teleport", "-1",
                "--tripinfo-output", str(self._tripinfo), "--tripinfo-output.write-unfinished", "true",
                "--tripinfo-output.write-undeparted", "true",
                *self._sumo_options,
                *(PEDESTRIAN_OPTIONS if self._pedestrian_service else ()),
            ])
            stack.callback(self._disconnect)
            self._conn = conn
            for lane in self.network.lanes:
                conn.lane.subscribe(lane, (self._halt,))
            if self._evaluation_reference:
                self._bind_reference(conn)
            self._state = None
            self._set_vehicle_state(self.greens[self.clock.stage], initial=True)
            self._resources = stack.pop_all()
        return self._observe(), {"sumo_seed": traffic_seed, "sim_time_s": 0}

    def _bind_reference(self, conn):
        name, settings = self._evaluation_reference
        groups = conn.trafficlight.getControlledLinks(self.network.tls)
        if len(groups) != len(self.greens[0]) or any(len(group) != 1 for group in groups):
            raise ValueError(f"{name} requires exactly one controlled vehicle movement per signal link")
        pairs = tuple((group[0][0], group[0][1]) for group in groups)
        self._controlled_movements = [dict(incoming_lane=incoming, outgoing_lane=outgoing)
                                      for incoming, outgoing in pairs]
        if name == "max_pressure":
            weights = {(row["incoming_lane"], row["outgoing_lane"]): (row["turn_ratio"], row["service_weight"])
                       for row in settings["movements"]}
            if set(pairs) != weights.keys() or len(set(pairs)) != len(pairs):
                raise ValueError("max_pressure movements do not match the running SUMO network")
            self._pressure_links = tuple((incoming, outgoing, *weights[incoming, outgoing])
                                         for incoming, outgoing in pairs)
            self._outgoing = tuple(sorted({outgoing for _, outgoing in pairs}))
            for lane in self._outgoing:
                conn.lane.subscribe(lane, (self._halt,))
            self._downstream_queues = dict.fromkeys(self._outgoing, 0)
        elif name == "detector_actuated":
            self._detector_lanes = tuple(
                tuple(sorted({incoming for (incoming, _), state in zip(pairs, green, strict=True) if state == "G"}))
                for green in self.greens
            )
            lengths = {lane: conn.lane.getLength(lane) for lane in self.network.lanes}
            distance = settings["detector_distance_m"]
            if any(distance > length for length in lengths.values()):
                raise ValueError("detector_actuated detector distance exceeds an incoming lane length")
            self._detector_start = {lane: length - distance for lane, length in lengths.items()}

    def decision_constraints(self) -> list[dict]:
        """Describe the current stage clock at the decision boundary."""
        if self._conn is None:
            raise gym.error.ResetNeeded("Call reset() first.")
        return [self.clock.constraints()]

    def request_mask(self) -> list[bool]:
        """Return one request per distinct vehicle-clock outcome over the next hold."""
        if self.pedestrians:
            raise ValueError("Request masks currently require vehicle-only timing")
        if self._conn is None:
            raise gym.error.ResetNeeded("Call reset() first.")
        return stage_mask(self.clock, min(self.decision_s, self.duration - self.time))

    def baseline(self, name, observation=None):
        """Return the next request for the selected reference policy."""
        if self._conn is None:
            raise gym.error.ResetNeeded("Call reset() first.")
        clock = self.clock
        if name == "fixed":
            threshold = self.fixed_green_s
            if clock.stage != clock.target_stage or clock.green_age_s + self.decision_s <= threshold:
                return clock.target_stage
            if clock.stage not in self._cycle:
                return self._cycle[0]
            return self._cycle[(self._cycle.index(clock.stage) + 1) % len(self._cycle)]
        if name == "queue":
            queues = self._observed_queues()
            scores = [sum(queues[i] for i in lanes) for lanes in self._served]
            best = max(scores)
            if not best and any(queues):
                return self.baseline("fixed")
            return clock.target_stage if scores[clock.target_stage] == best else scores.index(best)
        if self._evaluation_reference and self._evaluation_reference[0] == name:
            settings = self._evaluation_reference[1]
            if name == "webster":
                return webster_request(clock, self._cycle, settings["green_s"])
            if name == "detector_actuated":
                return actuated_request(clock, self._cycle, settings["gap_s"], self._absence_s)[0]
            if name == "max_pressure":
                upstream = dict(zip(self.network.lanes, self._observed_queues(), strict=True))
                return pressure_request(clock, self._pressure_links, self.greens, upstream, self._downstream_queues)
        raise ValueError("Expected fixed, queue or the configured evaluation reference")

    def _set_vehicle_state(self, state, *, initial=False):
        if self._pedestrian_service:
            self._pedestrian_service.apply_vehicle_states(self._conn, {self.network.tls: state}, initial=initial)
        elif state != self._state:
            self._conn.trafficlight.setRedYellowGreenState(self.network.tls, state)
        self._state = state

    def _vehicle_second(self, action):
        clock = self.clock
        forced = (clock.clearance_left_s == 0 and clock.green_age_s == self.timing.maximum_green_s
                  and action == clock.target_stage)
        interval = clock.step(action)
        state = self.greens[interval.stage]
        if interval.indication == "amber":
            state = state.replace("G", "y")
        elif interval.indication == "all_red":
            state = "r" * len(state)
        self._set_vehicle_state(state)
        return interval, forced

    def _record_signal_second(self, phase, stage, state):
        """Record the applied SUMO state without querying the simulator."""
        trace = self._signal_trace
        if trace:
            last = trace[-1]
            if last["state"] == state and last["phase"] == phase and last["stage"] == stage:
                last["duration_s"] += 1
                return
        trace.append(dict(duration_s=1, state=state, phase=phase, stage=stage))

    def _signal_service(self):
        greens = [0] * len(self.greens[0])
        for signal, seconds in self._signal_states.items():
            for index, indication in enumerate(signal):
                if indication in "Gg":
                    greens[index] += seconds
        return dict(
            schema_version=1, tls_id=self.network.tls, observed_seconds=sum(self._signal_states.values()),
            decisions=self._signal_decisions, feasibility_scope="vehicle_clock",
            single_immediately_feasible_decisions=self._single_feasible_decisions,
            forced_changes=self._forced_changes, seconds_by_phase=dict(self._signal_phases),
            stage_indices=list(self._stage_indices), green_seconds_by_link=greens,
        )

    def _sample_reference(self, interval, data):
        name, _ = self._evaluation_reference
        if name == "max_pressure":
            self._downstream_queues = {lane: int(data[lane][self._halt]) for lane in self._outgoing}
        elif name == "detector_actuated":
            if interval.indication != "green":
                self._absence_s = 0
                return
            conn = self._conn
            present = any(conn.vehicle.getLanePosition(vehicle) >= self._detector_start[lane]
                          for lane in self._detector_lanes[interval.stage]
                          for vehicle in conn.lane.getLastStepVehicleIDs(lane))
            self._absence_s = 0 if present else self._absence_s + 1

    def _second(self, action):
        service = self._pedestrian_service
        if service is None or not service.advance(self._conn):
            interval, forced = self._vehicle_second(action)
            if self._signal_trace is not None:
                self._decision_forced_changes += int(forced)
                self._record_signal_second(interval.indication, interval.stage, self._state)
        elif self._signal_trace is not None:
            self._record_signal_second(f"pedestrian_{service._phase}", None,
                                       service._last_states[self.network.tls])
        self._conn.simulationStep()
        if service:
            service.sample(self._conn)
        self.time += 1
        data = self._conn.lane.getAllSubscriptionResults()
        self.queues = tuple(int(data[lane][self._halt]) for lane in self.network.lanes)
        if self._evaluation_reference:
            self._sample_reference(interval, data)
        if self.on_second:
            self.on_second(self._conn, self.queues)
        self._queue_seconds += sum(self.queues)
        self._teleports += self._conn.simulation.getStartingTeleportNumber()
        self._collisions += self._conn.simulation.getCollidingVehiclesNumber()
        return float(self.reward_fn(self.queues))

    def step(self, action):
        if self._conn is None:
            raise gym.error.ResetNeeded("Call reset() first.")
        if isinstance(action, bool) or not self.action_space.contains(action):
            raise ValueError("Expected a valid stage index.")
        seconds = min(self.decision_s, self.duration - self.time)
        try:
            request = int(action)
            if self._dropout:
                self._dropout.record(self.time, self.queues)
            if self._evaluation_reference and self._evaluation_reference[0] == "detector_actuated":
                selected, reason = actuated_request(self.clock, self._cycle,
                                                    self._evaluation_reference[1]["gap_s"], self._absence_s)
                if reason and request == selected:
                    self._reference_ends[reason] += 1
                    self._actuation_ends.append(dict(time_s=self.time, stage=self.clock.target_stage,
                                                     next_stage=selected, green_age_s=self.clock.green_age_s,
                                                     absent_s=self._absence_s, reason=reason))
            feasible = self.clock.constraints()["feasible_stages"]
            trace = self._signal_trace = []
            self._decision_forced_changes = 0
            reward = sum(self._second(request) for _ in range(seconds))
            for interval in trace:
                self._signal_states[interval["state"]] += interval["duration_s"]
                self._signal_phases[interval["phase"]] += interval["duration_s"]
                if self._evaluation_reference:
                    self._extend_reference_trace(interval)
            self._signal_decisions += 1
            self._forced_changes += self._decision_forced_changes
            self._single_feasible_decisions += int(len(feasible) == 1)
            done = self.time == self.duration
            info = {"sim_time_s": self.time, "step_duration_s": seconds, "signal_execution": dict(
                requested_stage=request, immediately_feasible_stages=feasible, feasibility_scope="vehicle_clock",
                committed_stage=self.clock.target_stage, intervals=trace,
                forced_changes=self._decision_forced_changes,
            )}
            if done:
                # Close SUMO to flush tripinfo before the temporary files are released.
                self._disconnect()
                metrics = self._episode_metrics()
                if metrics is not None:
                    info["traffic_metrics"] = metrics
                self.close()
            return self._observe(), reward, done, False, info
        except BaseException:
            self.close()
            raise
        finally:
            self._signal_trace = None

    def _extend_reference_trace(self, interval):
        trace = self._reference_trace
        if trace and all(trace[-1][field] == interval[field] for field in ("state", "phase", "stage")):
            trace[-1]["duration_s"] += interval["duration_s"]
        else:
            trace.append(dict(interval))

    def _episode_metrics(self):
        trips = ET.parse(self._tripinfo).getroot().findall("tripinfo")
        metrics = dict(
            _traffic_metrics(trips, self._scheduled, self._queue_seconds, self.duration,
                             due=due_vehicles(self._routes, self.duration)),
            routes_sha256=self._routes_sha256,
            teleports=self._teleports, colliding_vehicles=self._collisions,
            signal_service=self._signal_service(),
        )
        if self.on_trips:
            self.on_trips(trip_populations(trips)[0])
        if self._pedestrian_service:
            metrics["pedestrians"] = self._pedestrian_service.metrics(self._tripinfo)
        if self._benchmark:
            metrics["benchmark"] = self._benchmark_provenance
        if self._dropout:
            metrics["detector_dropout"] = self._dropout.evidence()
        if self._evaluation_reference:
            name, settings = self._evaluation_reference
            metrics["reference_controller"] = dict(schema_version=1, id=name, settings=settings,
                                                   green_ends=dict(self._reference_ends),
                                                   controlled_movements=self._controlled_movements,
                                                   intervals=self._reference_trace)
            if name == "detector_actuated":
                metrics["reference_controller"]["actuation_ends"] = self._actuation_ends
        return metrics

    def _disconnect(self):
        connection, self._conn = self._conn, None
        if connection is not None:
            connection.close()

    def close(self):
        self._resources.close()
