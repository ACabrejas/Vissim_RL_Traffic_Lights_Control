"""Versioned projections and history of the existing junction observation."""

from collections import deque


FIELD_UNITS = {
    "queues": "vehicles per incoming lane",
    "stage": "stage index",
    "green_age": "seconds",
    "clearance_remaining": "seconds",
    "target_stage": "stage index",
    "remaining_time": "fraction of the episode remaining",
}
_CLOCK_FIELDS = tuple(name for name in FIELD_UNITS if name != "queues")
MAX_HISTORY = 8


def normalize_profile(value):
    """Validate an explicit profile without importing simulation dependencies."""
    if (not isinstance(value, dict) or value.keys() != {"version", "fields", "history"}
            or type(value["version"]) is not int or value["version"] != 1):
        raise ValueError("observation_profile requires version 1, fields and history")
    fields, history = value["fields"], value["history"]
    if (not isinstance(fields, list) or not all(isinstance(name, str) and name in FIELD_UNITS for name in fields)
            or len(set(fields)) != len(fields) or "remaining_time" not in fields):
        raise ValueError("observation_profile fields must be distinct junction fields and include remaining_time")
    if type(history) is not int or not 1 <= history <= MAX_HISTORY:
        raise ValueError(f"observation_profile history must be an integer from 1 to {MAX_HISTORY}")
    return {"version": 1, "fields": list(fields), "history": history}


def observation_controls(profile, queue_count=None):
    """Describe the effective flat input without starting SUMO."""
    profile = normalize_profile(profile)
    if queue_count is not None and (type(queue_count) is not int or queue_count < 1):
        raise ValueError("queue_count must be a positive integer")
    fields = profile["fields"]
    width = (None if "queues" in fields and queue_count is None
             else sum((queue_count if name == "queues" else 1) for name in fields))
    return dict(profile, frameWidth=width, observationWidth=None if width is None else width * profile["history"],
                frameOrder="oldest_to_newest", resetPadding="repeat_initial_observation",
                units={name: FIELD_UNITS[name] for name in fields},
                omitsNativeFields=len(fields) != len(FIELD_UNITS))


def wrap_observation(env, profile):
    """Project raw JunctionEnv inputs and advance history once per decision."""
    import gymnasium as gym
    import numpy as np

    profile = normalize_profile(profile)
    space = env.observation_space
    if not isinstance(space, gym.spaces.Box) or len(space.shape) != 1 or space.shape[0] <= len(_CLOCK_FIELDS):
        raise ValueError("observation_profile requires a flat raw junction observation")
    queue_count = space.shape[0] - len(_CLOCK_FIELDS)
    indices = {
        "queues": tuple(range(queue_count)),
        **{field: (queue_count + i,) for i, field in enumerate(_CLOCK_FIELDS)},
    }
    selected = [index for field in profile["fields"] for index in indices[field]]
    history = profile["history"]

    class JunctionObservationHistory(gym.Wrapper):
        def __init__(self, environment):
            super().__init__(environment)
            self.observation_space = gym.spaces.Box(
                low=np.tile(space.low[selected], history),
                high=np.tile(space.high[selected], history),
                dtype=space.dtype,
            )
            self._frames = deque(maxlen=history)

        def _project(self, observation):
            frame = np.asarray(observation, dtype=space.dtype)
            if frame.shape != space.shape:
                raise ValueError("Junction observation shape changed")
            return frame[selected]

        def reset(self, **kwargs):
            observation, info = self.env.reset(**kwargs)
            frame = self._project(observation)
            self._frames.clear()
            self._frames.extend([frame] * history)
            return np.concatenate(self._frames), info

        def step(self, action):
            if not self._frames:
                raise gym.error.ResetNeeded("Call reset before collecting junction observation history")
            observation, reward, terminated, truncated, info = self.env.step(action)
            self._frames.append(self._project(observation))
            return np.concatenate(self._frames), reward, terminated, truncated, info

    return JunctionObservationHistory(env)
