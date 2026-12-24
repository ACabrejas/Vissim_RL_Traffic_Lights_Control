"""Trusted, process-local registry. Configuration files select names, never Python imports."""

from collections.abc import Mapping
from dataclasses import dataclass
from importlib import import_module
from types import MappingProxyType

from ..online_registry import register_algorithms


@dataclass(frozen=True)
class Algorithm:
    model: type | str
    policy: str
    kinds: tuple[str, ...]
    defaults: Mapping
    parameters: frozenset[str]
    off_policy: bool
    recurrent: bool
    masked: bool

    def resolve(self):
        if isinstance(self.model, type):
            return self.model
        module, name = self.model.split(":")
        try:
            return getattr(import_module(module), name)
        except ModuleNotFoundError as error:
            if error.name == "sb3_contrib":
                raise ValueError("Install the optional provider with pip install 'junctionrl[advanced]'") from error
            raise


_REGISTRY = {}
REGISTRY = MappingProxyType(_REGISTRY)
_ALL_KINDS = ("single_cross", "junction", "corridor")
_DISCRETE = ("single_cross", "junction")


def register(name, model_class, *, defaults, parameters, kinds=_ALL_KINDS,
             off_policy=False, policy="MlpPolicy", recurrent=False, masked=False):
    """Register an SB3-compatible class before normalising a config or loading a run."""
    if not name.isidentifier() or name in _REGISTRY:
        raise ValueError(f"Invalid or already registered algorithm {name!r}")
    if not isinstance(model_class, type) and not (isinstance(model_class, str) and model_class.count(":") == 1):
        raise ValueError("Provide a model class or module:Class")
    if not kinds or set(kinds).difference(_ALL_KINDS):
        raise ValueError("Provide supported environment kinds")
    allowed = frozenset(parameters) | set(defaults) | {"learning_rate", "gamma", "policy_kwargs"}
    if allowed.intersection({"env", "policy", "seed", "device", "tensorboard_log"}):
        raise ValueError("The experiment runner owns reserved model parameters")
    _REGISTRY[name] = Algorithm(model_class, policy, tuple(kinds), MappingProxyType(dict(defaults)),
                                allowed, off_policy, recurrent, masked)


_PPO = {"n_steps", "batch_size", "n_epochs", "gae_lambda", "ent_coef", "vf_coef", "max_grad_norm",
        "clip_range", "clip_range_vf", "target_kl", "normalize_advantage"}
_DQN = {"buffer_size", "learning_starts", "batch_size", "tau", "train_freq", "gradient_steps",
        "target_update_interval", "exploration_fraction", "exploration_initial_eps",
        "exploration_final_eps", "max_grad_norm"}
for _name, _provider in [("ppo", "stable_baselines3:PPO"), ("recurrent_ppo", "sb3_contrib:RecurrentPPO"),
                         ("maskable_ppo", "sb3_contrib:MaskablePPO")]:
    register(_name, _provider, defaults={"n_steps": 128, "batch_size": 32}, parameters=_PPO,
             policy="MlpLstmPolicy" if _name == "recurrent_ppo" else "MlpPolicy",
             recurrent=_name == "recurrent_ppo", masked=_name == "maskable_ppo")
register("a2c", "stable_baselines3:A2C", defaults={"n_steps": 16},
         parameters={"gae_lambda", "ent_coef", "vf_coef", "rms_prop_eps", "use_rms_prop",
                     "normalize_advantage", "max_grad_norm"})
register("trpo", "sb3_contrib:TRPO", defaults={"n_steps": 128, "batch_size": 32},
         parameters={"cg_max_steps", "cg_damping", "line_search_shrinking_factor",
                     "line_search_max_iter", "n_critic_updates", "gae_lambda",
                     "normalize_advantage", "target_kl", "sub_sampling_factor"})
for _name, _provider in [("dqn", "stable_baselines3:DQN"), ("qrdqn", "sb3_contrib:QRDQN")]:
    register(_name, _provider, defaults={"learning_starts": 128, "buffer_size": 20_000},
             parameters=_DQN, kinds=_DISCRETE, off_policy=True)


register_algorithms(register)


BUILTINS = frozenset(REGISTRY)


def capabilities():
    """List registered methods without importing the optional learning backends."""
    return {name: dict(level="research" if name in BUILTINS else "experiment", kinds=spec.kinds, off_policy=spec.off_policy, recurrent=spec.recurrent,
                       masked=spec.masked, policy=spec.policy, defaults=dict(spec.defaults),
                       parameters=sorted(spec.parameters)) for name, spec in REGISTRY.items()}


class Models(Mapping):
    """Lazy view preserving access via runner.ALGORITHMS[name]."""

    def __iter__(self):
        return iter(REGISTRY)

    def __len__(self):
        return len(REGISTRY)

    def __getitem__(self, name):
        return REGISTRY[name].resolve()


ALGORITHMS = Models()
