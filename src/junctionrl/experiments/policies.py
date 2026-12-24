"""Episode-scoped inference and request masks under the actual signal clock."""

from inspect import signature

import gymnasium as gym
import numpy as np

from ..stages import stage_mask as stage_mask


def request_mask(environment):
    """SB3-Contrib expects a flat vector, including for joint corridor requests."""
    return np.asarray(environment.unwrapped.request_mask(), dtype=bool)


class MaskedRequests(gym.Wrapper):
    """Expose masks to SB3-Contrib via Gymnasium's wrapper lookup."""

    def action_masks(self):
        return request_mask(self)


def episode_policy(environment, model, *, deterministic=True):
    """Create a fresh policy for each trajectory, including after loading a checkpoint."""
    arguments = signature(model.predict).parameters
    masked = "action_masks" in arguments
    recurrent = hasattr(getattr(model, "policy", None), "lstm_actor")
    memory = None

    def predict(observation):
        nonlocal memory
        options = {}
        if masked:
            options["action_masks"] = request_mask(environment)
        if recurrent:
            options.update(state=memory, episode_start=np.asarray([memory is None]))
        action, memory = model.predict(observation, deterministic=deterministic, **options)
        return np.asarray(action).item() if isinstance(environment.action_space, gym.spaces.Discrete) else action

    return predict
