"""Fixed, checkpointed policy inputs. Simulator and dataset values stay physical."""

import numpy as np
import torch
from stable_baselines3.common.torch_layers import BaseFeaturesExtractor


class TrafficFeatures(BaseFeaturesExtractor):
    """Scale numeric features and encode nominal junction stages independently."""

    def __init__(self, observation_space, *, kind):
        width, = observation_space.shape
        high = observation_space.high
        if not np.isfinite(high).all():
            raise ValueError("Traffic inputs require finite observation bounds")
        if kind == "junction" and (width < 6 or high[-5] != high[-2] or high[-5] < 0):
            raise ValueError("Current and target stage bounds must agree")
        if kind == "corridor" and (width < 13 or (width-1) % 12 or
                                   not np.all(high[:-1].reshape(-1, 12)[:, 9:] == high[9:12])):
            raise ValueError("Expected groups of twelve corridor inputs with shared timing bounds")
        stages = int(observation_space.high[-5]) + 1 if kind == "junction" else 0
        super().__init__(observation_space, width + (2 * (stages - 1) if stages else 0))
        self.kind = kind
        if kind == "junction":
            self.register_buffer("codes", torch.eye(stages))
            self.register_buffer("clock_scale", torch.tensor([45., max(1., float(observation_space.high[-3]))]))
        elif kind == "corridor":
            self.register_buffer("clock_scale", torch.tensor(observation_space.high[9:12], dtype=torch.float32).clamp_min(1))
        elif kind != "single_cross":
            raise ValueError(f"No input mapping for {kind}")

    @staticmethod
    def queues(x):
        # A smooth half-scale at five vehicles preserves the order of long queues.
        return x / (5. + x)

    def forward(self, observations):
        x = observations
        if self.kind == "junction":
            return torch.cat((self.queues(x[:, :-5]), torch.index_select(self.codes, 0, x[:, -5].round().long()),
                              x[:, -4:-2] / self.clock_scale, torch.index_select(self.codes, 0, x[:, -2].round().long()),
                              x[:, -1:]), dim=1)
        if self.kind == "corridor":
            rows = x[:, :-1].reshape(len(x), -1, 12)
            signals = torch.cat((self.queues(rows[:, :, :8]), rows[:, :, 8:9],
                                 rows[:, :, 9:] / self.clock_scale), dim=2)
            return torch.cat((signals.flatten(1), x[:, -1:]), dim=1)
        return torch.cat((self.queues(x[:, :4]), x[:, 4:]), dim=1)


def model_parameters(config):
    """Old manifests without an input version retain the historical raw mapping."""
    algorithm = config["algorithm"]
    parameters = dict(algorithm["parameters"])
    if algorithm.get("inputs", "raw") == "traffic_v1":
        options = dict(parameters.get("policy_kwargs") or {})
        if "features_extractor_class" in options or "features_extractor_kwargs" in options:
            raise ValueError("Choose algorithm.inputs: raw to use a custom feature extractor")
        parameters["policy_kwargs"] = dict(options, features_extractor_class=TrafficFeatures,
                                           features_extractor_kwargs={"kind": config["environment"]["kind"]})
    return parameters
