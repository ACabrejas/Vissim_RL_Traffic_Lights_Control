"""Gymnasium interface for the headless SUMO single-cross scenario."""

import gymnasium as gym
import numpy as np
from numpy.typing import NDArray

from .control import TwoStageTiming
from .demand import PROFILES, DemandProfile
from .experiment import longest_queue
from .pedestrians import validate_rate
from .rewards import queue_sum
from .scenarios import DEFAULT_SCENARIO, get_scenario
from .sumo import MAX_SEED, Observation, QueueReward, SingleCross


class SingleCrossEnv(gym.Env[NDArray[np.float32], int]):
    """Control the north–south (0) or east–west (1) green stage.

    Observations contain four approach queues in north, east, south, west
    order, the active green stage, and the fraction of time remaining. The
    configured duration defines the demand profile and the end of the task,
    so reaching it terminates the episode.
    """

    metadata = {"render_modes": []}

    def __init__(
        self, *, duration: int = 3600, render_mode: None = None,
        timing: TwoStageTiming = TwoStageTiming(), reward_fn: QueueReward = queue_sum,
        demand: DemandProfile = PROFILES["balanced"], detailed: bool = False,
        scenario: str = DEFAULT_SCENARIO, composition='cars', pedestrians: int = 0,
    ):
        if type(duration) is not int or duration < 1:
            raise ValueError("duration must be a positive integer number of seconds")
        if render_mode is not None:
            raise ValueError("SingleCrossEnv only supports headless simulation")
        get_scenario(scenario)

        self.duration = duration
        self.timing = timing
        self.reward_fn = reward_fn
        self.demand = demand
        self.scenario = scenario
        self.composition = composition
        self.pedestrians = validate_rate(pedestrians)
        self.detailed = detailed
        self.render_mode = render_mode
        self.action_space = gym.spaces.Discrete(2)
        # Demand can schedule at most one vehicle per approach per second.
        self.observation_space = gym.spaces.Box(
            low=np.zeros(6, dtype=np.float32),
            high=np.array([duration, duration, duration, duration, 1, 1], dtype=np.float32),
            dtype=np.float32,
        )
        self._simulation: SingleCross | None = None

    def _observation(self, observation: Observation, time: int) -> NDArray[np.float32]:
        remaining = (self.duration - time) / self.duration
        return np.array((*observation.queues, observation.stage, remaining), dtype=np.float32)

    def reset(self, *, seed: int | None = None, options: dict | None = None):
        super().reset(seed=seed)
        self.close()
        # TraCI takes a signed 32-bit seed. Draw it from Gymnasium's RNG so
        # explicit reset seeds reproduce traffic and unseeded resets advance it.
        if options and "sumo_seed" in options:
            sumo_seed = options["sumo_seed"]
        else:
            sumo_seed = int(self.np_random.integers(0, MAX_SEED + 1))
        simulation = SingleCross(
            seed=sumo_seed, duration=self.duration, timing=self.timing, reward_fn=self.reward_fn,
            demand=self.demand, scenario=self.scenario, composition=self.composition,
            pedestrians=self.pedestrians,
        )
        self._simulation = simulation.__enter__()
        observation = self._observation(simulation.observe(), 0)
        return observation, {"sumo_seed": sumo_seed, "sim_time_s": 0}

    def step(self, action: int):
        if self._simulation is None:
            raise gym.error.ResetNeeded("Call reset() before starting a new episode.")
        if not self.action_space.contains(action):
            raise ValueError("action must be 0 (north–south) or 1 (east–west)")

        result = self._simulation.step(int(action))
        info = {"sim_time_s": result.time, "step_duration_s": result.seconds}
        if result.done:
            try:
                info["traffic_metrics"] = self._simulation.metrics(detailed=self.detailed)
            finally:
                self.close()
        observation = self._observation(result.observation, result.time)
        return observation, result.reward, result.done, False, info

    def decision_constraints(self) -> list[dict]:
        """Describe the stages reachable by the next adaptive decision."""
        if self._simulation is None:
            raise gym.error.ResetNeeded("Call reset() before starting a new episode.")
        return [self._simulation.decision_constraints()]

    def request_mask(self) -> list[bool]:
        """Return admissible requests for the vehicle-only adaptive clock."""
        if self.pedestrians:
            raise ValueError("Request masks currently require vehicle-only timing")
        choices = self.decision_constraints()[0]["feasible_stages"]
        return [stage in choices for stage in range(self.action_space.n)]

    def baseline(self, name, observation=None):
        """Return the next periodic or longest-queue request."""
        if name == "queue" and observation is not None:
            return longest_queue(Observation(tuple(map(int, observation[:4])), int(observation[4])))
        if self._simulation is None:
            raise gym.error.ResetNeeded("Call reset() before starting a new episode.")
        if name == "queue":
            return longest_queue(self._simulation.observe())
        if name == "fixed":
            return (self._simulation.time // 30) % 2
        raise ValueError("Expected fixed or queue")

    def close(self):
        simulation, self._simulation = self._simulation, None
        if simulation is not None:
            simulation.__exit__(None, None, None)
