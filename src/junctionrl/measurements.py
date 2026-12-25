"""Optional decision-window measurements for the three SUMO environments."""

from math import fsum
from statistics import pvariance

import gymnasium as gym

from .reward_catalog import REWARD_CATALOG, RewardMeasurements, score_reward
from .online_rewards import _DOWNSTREAM, validate_online_reward as validate_online_reward


class MeasuredEnv(gym.Wrapper):
    """Retain physical measurements in info, separate from the policy input.

    Pass a catalogue reward to replace the environment reward. Without a name
    the original value, including its sampling convention, is returned unchanged.
    """

    def __init__(self, env, reward=None, *, parameters=None, combination=None, diagnostic=False, signals_only=False):
        super().__init__(env)
        self.reward = reward
        self.parameters = parameters or {}
        self.combination = combination
        self.diagnostic = diagnostic
        self.signals_only = signals_only and not reward and combination is None
        self.downstream = diagnostic or bool(reward and REWARD_CATALOG[reward].required_fields & _DOWNSTREAM)
        if combination is not None:
            from .experiments.reward_combination import measurement_fields

            if reward is not None:
                raise ValueError("Choose a single reward or a weighted combination.")
            self.downstream = self.downstream or bool(measurement_fields(combination) & _DOWNSTREAM)

    def reset(self, **kwargs):
        state, info = self.env.reset(**kwargs)
        base = self.env.unwrapped
        self.sim = sim = getattr(base, "_simulation", base)
        if hasattr(sim, "_lanes_by_approach"):
            self.groups = sim._lanes_by_approach
        elif hasattr(sim, "_network"):
            self.groups = tuple((lane,) if lane else () for row in sim._network.incoming for lane in row)
        else:
            self.groups = tuple((lane,) for lane in sim.network.lanes)
        self.lanes = tuple(lane for group in self.groups for lane in group)
        conn = getattr(sim, "_connection", None) or sim._conn
        self.signals = tuple(sorted(conn.trafficlight.getIDList()))
        self.masses = {}
        self.stop_age = {}
        self.last_indications = self._indications(conn)
        if self.downstream:
            self.connections = []
            for tls in self.signals:
                pairs = [(link[0], link[1]) for group in conn.trafficlight.getControlledLinks(tls)
                         for link in group if link[0] in self.lanes]
                self.connections.append((sorted({a for a, b in pairs}), sorted({b for a, b in pairs})))
            self.outgoing = sorted({lane for _, lanes in self.connections for lane in lanes})
            self.capacity = {lane: max(1, int(conn.lane.getLength(lane) / 7.5)) for lane in self.outgoing}
        self.previous = RewardMeasurements(duration_seconds=1, queues=(0,) * len(self.groups),
                                           wait_seconds=0, time_loss_seconds=0)
        self.entry_losses = {}
        self.crossed = 0
        self.stopped = set()
        self.incoming = set()
        self.edges = {}
        self.edge_for = {lane: conn.lane.getEdgeID(lane) for lane in self.lanes}
        self.pending = set()
        self.previous_ped = (0,)
        self.previous_ped_wait = 0
        if getattr(sim, "_pedestrian_service", None):
            sim._pedestrian_service.measure_wait = not self.signals_only
        sim.on_second = self._sample
        return state, dict(info, signal_ids=self.signals, sensor_lanes=self.groups)

    def _indications(self, conn):
        return tuple(conn.trafficlight.getRedYellowGreenState(tls) for tls in self.signals)

    def _sample(self, conn, queues):
        self.ticks += 1
        self.queues = queues
        total = sum(queues)
        self.queue += total
        self.square += sum(q*q for q in queues)
        self.total_square += total*total
        self.empty += queues.count(0)
        signals = self._indications(conn)
        self.switches += sum("y" in now and "y" not in before
                             for before, now in zip(self.last_indications, signals, strict=True))
        self.clearance += sum("y" in signal or not ("G" in signal or "g" in signal)
                              for signal in signals)
        if not self.intervals or self.last_indications != signals:
            self.intervals.append([1, signals])
        else:
            self.intervals[-1][0] += 1
        self.last_indications = signals
        if self.signals_only:
            return
        if self.diagnostic:
            self.trace.append(queues)

        if self.downstream:
            # SUMO lane occupancy is net occupied length / lane length.
            self.occupancy = tuple(min(1.0, conn.lane.getLastStepOccupancy(lane))
                                   for lane in self.outgoing)
            halted = {lane: conn.lane.getLastStepHaltingNumber(lane) for lane in self.outgoing}
            self.spillback += sum(halted[lane] >= self.capacity[lane]
                                  for lane in self.outgoing)
            self.pressure = sum(abs(sum(conn.lane.getLastStepHaltingNumber(lane) for lane in incoming)
                                    - sum(halted[lane] for lane in outgoing))
                                for incoming, outgoing in self.connections)
        service = getattr(self.sim, "_pedestrian_service", None)
        if service:
            self.ped_queue = (service.waiting_persons,)
            self.ped_wait += service.waiting_persons
            self.ped_max = max(self.ped_max, service.max_wait_s)
            self.ped_out = service.completed_crossings - self.crossed

        speeds = {}
        edges = {}
        self.speed = self.normalized = self.momentum = 0.0
        self.waits = []
        for lane in self.lanes:
            for vehicle in conn.lane.getLastStepVehicleIDs(lane):
                edges[vehicle] = self.edge_for[lane]
                if self.edges.get(vehicle, edges[vehicle]) != edges[vehicle]:
                    # A short connector can be traversed within one SUMO tick.
                    self.throughput += 1
                    self.entry_losses.pop(vehicle, None)
                    self.prior.pop(vehicle, None)
                speed = conn.vehicle.getSpeed(vehicle)
                speeds[vehicle] = speed
                self.speed += speed
                if vehicle not in self.masses:
                    self.masses[vehicle] = conn.vehicle.getMass(vehicle)
                self.momentum += speed * self.masses[vehicle]
                allowed = conn.vehicle.getAllowedSpeed(vehicle)
                ratio = speed / allowed if allowed > 0 else 0.0
                self.normalized += ratio
                loss = max(0.0, 1 - ratio)
                self.loss += loss
                self.entry_losses[vehicle] = self.entry_losses.get(vehicle, 0.0) + loss
                self.waits.append(conn.vehicle.getWaitingTime(vehicle))
        stopped = {v for v, speed in speeds.items() if speed < 0.1}
        self.stops += len((stopped - self.stopped) & self.incoming)
        self.stop_age = {v: self.stop_age.get(v, 0) + 1 for v in stopped}
        self.stopped = stopped
        self.wait += len(stopped)
        for vehicle in self.incoming - speeds.keys():
            self.masses.pop(vehicle, None)
            self.entry_losses.pop(vehicle, None)
            self.prior.pop(vehicle, None)
            self.pending.add(vehicle)
        self.incoming = set(speeds)
        self.edges = edges
        # Count a crossing when the vehicle leaves the internal junction links.
        if self.pending:
            arrived = set(conn.simulation.getArrivedIDList())
            self.pending.difference_update(conn.simulation.getStartingTeleportIDList(),
                                           conn.simulation.getEndingTeleportIDList())
            cleared = {v for v in self.pending if v in arrived or not conn.vehicle.getRoadID(v).startswith(":")}
            self.pending -= cleared
            self.throughput += len(cleared)

    def step(self, action):
        self.queue = self.square = self.total_square = self.empty = self.ticks = 0
        self.stops = self.wait = self.switches = self.clearance = self.throughput = 0
        self.prior = self.entry_losses.copy()
        self.ped_wait = self.ped_max = self.ped_out = 0
        self.ped_queue = None
        self.spillback = 0
        self.loss = 0.0
        self.intervals, self.trace = [], []
        state, reward, terminated, truncated, info = self.env.step(action)
        if self.ticks != info["step_duration_s"]:
            raise RuntimeError("Signal and measurement clocks disagree")
        if self.signals_only:
            return state, reward, terminated, truncated, dict(info, signal_intervals=self.intervals)
        ped = {}
        if self.ped_queue is not None:
            self.crossed += self.ped_out
            ped = dict(pedestrian_queues=self.ped_queue, previous_pedestrian_queues=self.previous_ped,
                       pedestrian_wait_seconds=self.ped_wait, pedestrian_delay_seconds=self.ped_wait,
                       previous_pedestrian_wait_seconds=self.previous_ped_wait,
                       pedestrian_max_wait_seconds=self.ped_max, pedestrian_throughput=self.ped_out)
            self.previous_ped, self.previous_ped_wait = self.ped_queue, self.ped_wait
        # Exogenous hourly demand on configured arms, fixed within each demand bin.
        rates = self.sim.demand.hourly_rates_by_approach
        index = (info["sim_time_s"] - 1) * len(rates["N"]) // self.sim.duration
        demand = sum(values[index] for arm, values in rates.items()
                     if self.sim.scenario not in ("tee", "urban_t") or arm != "N")
        demand += (len(self.signals) - 1) * (rates['E'][index] + rates['W'][index])
        if self.sim.scenario == "five_leg":
            demand += 0.225 * (rates["E"][index] + rates["W"][index])
        extra = {}
        if self.downstream:
            extra = dict(network_pressure=self.pressure, downstream_occupancy=self.occupancy,
                         spillback_seconds=self.spillback)
        m = RewardMeasurements(**ped, **extra, demand=demand,
            entry_time_loss_seconds=fsum(self.entry_losses.values()),
            previous_entry_time_loss_seconds=fsum(self.prior.values()),
            duration_seconds=self.ticks, queues=self.queues, previous_queues=self.previous.queues,
            queue_seconds=self.queue, queue_squared_seconds=self.square,
            queue_total_squared_seconds=self.total_square, empty_seconds=self.empty,
            wait_seconds=self.wait, previous_wait_seconds=self.previous.wait_seconds,
            time_loss_seconds=self.loss, previous_time_loss_seconds=self.previous.time_loss_seconds,
            momentum_kg_m_s=self.momentum, stopped_age_sum_s=sum(self.stop_age.values()),
            vehicle_count=len(self.incoming), speed_sum=self.speed, normalized_speed_sum=self.normalized,
            max_wait_seconds=max(self.waits, default=0),
            wait_variance_seconds_squared=pvariance(self.waits) if self.waits else 0,
            switches=self.switches, clearance_seconds=self.clearance,
            throughput=self.throughput, stops=self.stops,
        )
        self.previous = m
        info = dict(info, measurements=m.to_dict(), signal_intervals=self.intervals)
        if self.diagnostic:
            info["queue_trace"] = self.trace
        if self.reward:
            reward = score_reward(self.reward, m, **self.parameters)
        elif self.combination is not None:
            from .experiments.reward_combination import score_combination

            reward = score_combination(self.combination, m)
        return state, reward, terminated, truncated, info
