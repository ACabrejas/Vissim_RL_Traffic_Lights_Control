"""Centralized Gymnasium control of a SUMO signal corridor."""

from collections.abc import Iterable, Iterator

import gymnasium as gym
import numpy as np
from numpy.typing import NDArray

from .corridor import SCENARIOS, Corridor
from .demand import DemandProfile
from .experiment import longest_queue
from .observations import Observation
from .pedestrians import validate_rate
from .plans import TIMING, SignalBank
from .sumo import MAX_SEED


DECISION_INTERVAL_S = 3
REWARD_MODES = ("network", "local")


def corridor_observation(simulation: Corridor, signals: SignalBank) -> NDArray[np.float32]:
    """Flatten per-junction queues and timing, then append remaining time as a fraction."""
    features = []
    for queues, downstream, stage, green, amber, red in zip(
        simulation.queues, simulation.downstream, signals.stages, signals.green_seconds,
        signals.amber_left, signals.all_red_left, strict=True,
    ):
        features.extend((*queues, *downstream, stage, green, amber, red))
    features.append((simulation.duration - simulation.time) / simulation.duration)
    return np.array(features, dtype=np.float32)


def advance_corridor(
    simulation: Corridor, signals: SignalBank, actions: tuple[int, ...],
) -> Iterator[tuple[tuple[int, ...], ...]]:
    """Hold one joint request, yielding the incoming queues after each simulated second."""
    for _ in range(min(DECISION_INTERVAL_S, simulation.duration - simulation.time)):
        simulation.advance(lambda: signals.step(actions))
        yield simulation.queues


class CorridorEnv(gym.Env[NDArray[np.float32], NDArray[np.int64]]):
    """Request one stage per junction with centralized observations every three seconds."""

    metadata = {"render_modes": []}
    timing = TIMING

    def __init__(
        self, *, scenario: str = "pair", demand: str | DemandProfile = "arterial",
        duration: int = 600, spacing: float | None = None, reward_mode: str = "network",
        focus_junction: int = 0, excluded_sumo_seeds: Iterable[int] = (), composition='cars',
        pedestrians: int = 0,
    ):
        if scenario not in SCENARIOS:
            raise ValueError(f"scenario must be one of {', '.join(SCENARIOS)}")
        if type(duration) is not int or duration < 1:
            raise ValueError("duration must be a positive integer number of seconds")
        if reward_mode not in REWARD_MODES:
            raise ValueError(f"reward_mode must be one of {', '.join(REWARD_MODES)}")
        count = SCENARIOS[scenario]
        if type(focus_junction) is not int or not 0 <= focus_junction < count:
            raise ValueError(f"focus_junction must be a zero-based junction index below {count}")

        self.composition = composition
        self.pedestrians = validate_rate(pedestrians)
        self.scenario = scenario
        self.demand = demand
        self.duration = duration
        self.spacing = spacing
        self.reward_mode = reward_mode
        self.focus_junction = focus_junction
        self.excluded_sumo_seeds = frozenset(excluded_sumo_seeds)
        self.action_space = gym.spaces.MultiDiscrete([2] * count)
        # Each approach generates at most one departure per second.
        queue_bound = count * 4 * duration
        junction_bounds = [queue_bound] * 8 + [1, TIMING.maximum_green_s, TIMING.amber_s, TIMING.all_red_s]
        high = np.array(junction_bounds * count + [1], dtype=np.float32)
        self.observation_space = gym.spaces.Box(low=np.zeros_like(high), high=high, dtype=np.float32)
        self._simulation: Corridor | None = None
        self._signals: SignalBank | None = None

    def reset(self, *, seed: int | None = None, options: dict | None = None):
        super().reset(seed=seed)
        self.close()
        if options and "sumo_seed" in options:
            sumo_seed = options["sumo_seed"]
        else:
            sumo_seed = int(self.np_random.integers(0, MAX_SEED + 1))
            while sumo_seed in self.excluded_sumo_seeds:
                sumo_seed = int(self.np_random.integers(0, MAX_SEED + 1))

        simulation = Corridor(
            scenario=self.scenario, demand=self.demand, duration=self.duration,
            spacing=self.spacing, seed=sumo_seed, composition=self.composition,
            pedestrians=self.pedestrians,
        )
        signals = SignalBank(simulation.count)
        self._simulation = simulation.__enter__()
        self._signals = signals
        try:
            observation = corridor_observation(simulation, signals)
        except BaseException:
            self.close()
            raise
        return observation, {"sumo_seed": simulation.seed, "sim_time_s": 0}

    def step(self, action: NDArray[np.int64]):
        simulation, signals = self._simulation, self._signals
        if simulation is None or signals is None:
            raise gym.error.ResetNeeded("Call reset() before starting a new episode.")
        action = np.asarray(action)
        if action.dtype.kind not in "iu" or not self.action_space.contains(action):
            raise ValueError("action must contain one integer stage (0 or 1) per junction")

        start = simulation.time
        queue_seconds = 0
        try:
            requests = tuple(int(stage) for stage in action)
            for queues in advance_corridor(simulation, signals, requests):
                if self.reward_mode == "local":
                    queue_seconds += sum(queues[self.focus_junction])
                else:
                    queue_seconds += sum(map(sum, queues))
            observation = corridor_observation(simulation, signals)
            terminated = simulation.time == simulation.duration
            info = {
                "sumo_seed": simulation.seed,
                "sim_time_s": simulation.time,
                "step_duration_s": simulation.time - start,
            }
            if terminated:
                info["traffic_metrics"] = simulation.metrics()
        except BaseException:
            self.close()
            raise
        if terminated:
            self.close()
        return observation, -float(queue_seconds), terminated, False, info

    def decision_constraints(self) -> list[dict]:
        """Describe the stage clock at each junction in corridor order."""
        if self._signals is None:
            raise gym.error.ResetNeeded("Call reset() before starting a new episode.")
        return self._signals.constraints()

    def request_mask(self) -> list[bool]:
        """Return vehicle-clock masks in north-to-south action order."""
        if self.pedestrians:
            raise ValueError("Request masks currently require vehicle-only timing")
        if self._simulation is None or self._signals is None:
            raise gym.error.ResetNeeded("Call reset() before starting a new episode.")
        seconds = min(DECISION_INTERVAL_S, self.duration - self._simulation.time)
        return self._signals.request_mask(seconds)

    def baseline(self, name, observation=None):
        """Return periodic or longest-queue requests in corridor order."""
        if name == "queue":
            if observation is None:
                if self._simulation is None or self._signals is None:
                    raise gym.error.ResetNeeded("Call reset() before starting a new episode.")
                queues = self._simulation.queues
                stages = self._signals.stages
            else:
                rows = observation[:-1].reshape(-1, 12)
                queues = [tuple(map(int, row[:4])) for row in rows]
                stages = [int(row[8]) for row in rows]
            return np.asarray([longest_queue(Observation(row, stage))
                               for row, stage in zip(queues, stages, strict=True)], dtype=np.int64)
        if name == "fixed":
            if self._simulation is None:
                raise gym.error.ResetNeeded("Call reset() before starting a new episode.")
            stage = (self._simulation.time // 30) % 2
            return np.full(self.action_space.nvec.shape, stage, dtype=np.int64)
        raise ValueError("Expected fixed or queue")

    def close(self):
        simulation, self._simulation = self._simulation, None
        self._signals = None
        if simulation is not None:
            simulation.__exit__(None, None, None)
