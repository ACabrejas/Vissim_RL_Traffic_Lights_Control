"""Experimental Gymnasium environment for an existing Vissim network."""

import logging
import re
from collections.abc import Callable, Mapping
from math import isfinite
from pathlib import Path

import gymnasium as gym
import numpy as np
from numpy.typing import NDArray

from ...observations import stage_observation
from ...rewards import queue_sum
from ...stages import StageClock, StageTiming
from .network import VissimNetwork, VissimSignalConfig, input_volumes
from .session import VissimError, VissimSession
from .signals import VissimSignalUnit


_MAX_SEED = 2**31 - 1
_LOG = logging.getLogger(__name__)


class VissimEnv(gym.Env[NDArray[np.float32], int]):
    """Request a stage at one controller and observe queued vehicles by approach."""

    metadata = {"render_modes": []}

    def __init__(
        self,
        network_path: str | Path,
        config: VissimSignalConfig,
        *,
        duration: int = 600,
        decision_interval_s: int = 3,
        timing: StageTiming = StageTiming(),
        initial_stage: int = 0,
        sim_resolution: int | None = None,
        vehicle_input_volumes: Mapping[int, float] | None = None,
        reward_fn: Callable[[tuple[int, ...]], float] = queue_sum,
        prog_id: str = "Vissim.Vissim",
        render_mode: None = None,
    ):
        self.network_path = Path(network_path).resolve()
        if self.network_path.suffix.lower() != ".inpx" or not self.network_path.is_file():
            raise ValueError(f"network_path must name an existing .inpx file: {self.network_path}")
        if not isinstance(config, VissimSignalConfig):
            raise TypeError("config must be a VissimSignalConfig.")
        if not isinstance(timing, StageTiming):
            raise TypeError("timing must be a StageTiming.")
        if type(duration) is not int or duration < 1:
            raise ValueError("duration must be a positive integer number of seconds.")
        if type(decision_interval_s) is not int or decision_interval_s < 1:
            raise ValueError("decision_interval_s must be a positive integer number of seconds.")
        if type(initial_stage) is not int or not 0 <= initial_stage < len(config.stages):
            raise ValueError("initial_stage must index a configured stage.")
        if sim_resolution is not None and (type(sim_resolution) is not int or sim_resolution < 1):
            raise ValueError("sim_resolution must be a positive integer or None.")
        if not callable(reward_fn):
            raise TypeError("reward_fn must be callable.")
        if not isinstance(prog_id, str) or not re.fullmatch(r"Vissim\.Vissim(?:\.\d+)?", prog_id, re.I):
            raise ValueError("prog_id must name a registered Vissim.Vissim class.")
        if render_mode is not None:
            raise ValueError("VissimEnv has no Gymnasium rendering mode.")

        self.config = config
        self.duration = duration
        self.decision_interval_s = decision_interval_s
        self.timing = timing
        self.initial_stage = initial_stage
        self.sim_resolution = sim_resolution
        self.reward_fn = reward_fn
        self.render_mode = render_mode
        self._volumes = input_volumes(vehicle_input_volumes)
        self._prog_id = prog_id
        self._session: VissimSession | None = None
        self._network: VissimNetwork | None = None
        self._signals: VissimSignalUnit | None = None
        self._clock: StageClock | None = None
        self._time = 0
        self._seed = 0
        self._indication = "green"
        self.action_space = gym.spaces.Discrete(len(config.stages))
        high = np.array(
            [np.inf] * len(config.approach_lanes)
            + [self.action_space.n - 1, np.inf, np.inf, self.action_space.n - 1, 1],
            dtype=np.float32,
        )
        self.observation_space = gym.spaces.Box(np.zeros_like(high), high, dtype=np.float32)

    def _sample(self, seconds: int):
        queues = self._network.queues()
        observation = np.asarray(
            stage_observation(queues, self._clock, self._time, self.duration),
            dtype=np.float32,
        )
        info = {
            "vissim_seed": self._seed,
            "sim_time_s": self._time,
            "step_duration_s": seconds,
            "queues": queues,
            "signal_indication": self._indication,
        }
        return observation, info

    def reset(self, *, seed: int | None = None, options: dict | None = None):
        if self._session is not None:
            self._session.check_thread()
        super().reset(seed=seed)
        options = {} if options is None else options
        if options.keys() - {"vissim_seed"}:
            raise ValueError("VissimEnv reset accepts only the vissim_seed option.")
        if "vissim_seed" in options:
            vissim_seed = options["vissim_seed"]
            if type(vissim_seed) is not int or not 1 <= vissim_seed <= _MAX_SEED:
                raise ValueError(f"vissim_seed must be an integer from 1 to {_MAX_SEED}.")
        else:
            vissim_seed = int(self.np_random.integers(1, _MAX_SEED + 1))

        self._signals = self._network = None
        self._clock = None
        try:
            if self._session is None:
                self._session = VissimSession(self._prog_id)
            self._network = self._load_network(vissim_seed)
            self._clock = StageClock(len(self.config.stages), self.timing, self.initial_stage)
            self._signals = VissimSignalUnit(self._network.groups, self.config.stages)
            self._signals.take_control(self.initial_stage)
            self._time = 0
            self._seed = vissim_seed
            self._indication = "green"
            return self._sample(0)
        except BaseException:
            self._close_after_failure()
            raise

    def _load_network(self, seed: int) -> VissimNetwork:
        net = self._session.load(
            self.network_path, duration=self.duration, seed=seed, resolution=self.sim_resolution,
        )
        try:
            return VissimNetwork(net, self.config, self._volumes)
        except VissimError:
            raise
        except Exception as error:
            raise VissimError("Could not read or configure the loaded Vissim network.") from error

    def step(self, action: int):
        if self._clock is None or self._time >= self.duration:
            raise gym.error.ResetNeeded("Call reset() before starting a new episode.")
        self._session.check_thread()
        if isinstance(action, (bool, np.bool_)) or not self.action_space.contains(action):
            raise ValueError("action must index a configured stage.")

        seconds = min(self.decision_interval_s, self.duration - self._time)
        try:
            for _ in range(seconds):
                interval = self._clock.step(int(action))
                self._signals.apply(interval)
                self._session.run_second(self._time + 1)
                self._signals.verify()
                self._time += 1
                self._indication = interval.indication
            observation, info = self._sample(seconds)
            reward = float(self.reward_fn(info["queues"]))
            if not isfinite(reward):
                raise ValueError("reward_fn must return a finite reward.")
            terminated = self._time == self.duration
            if terminated:
                self._session.stop()
            return observation, reward, terminated, False, info
        except BaseException:
            self._close_after_failure()
            raise

    def _close_after_failure(self):
        try:
            self.close()
        except Exception:
            _LOG.exception("Vissim COM cleanup also failed.")

    def close(self):
        if self._session is not None:
            self._session.check_thread()
        self._signals = self._network = None
        self._clock = None
        if self._session is not None:
            session, self._session = self._session, None
            session.close()
