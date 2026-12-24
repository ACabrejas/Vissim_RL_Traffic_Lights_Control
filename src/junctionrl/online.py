"""Discrete control extensions. SB3 owns rollouts, target updates and persistence."""

from math import isfinite, sqrt

import numpy as np
import torch as th
from torch import nn
from torch.nn import functional as F
from stable_baselines3 import DQN
from stable_baselines3.common.buffers import NStepReplayBuffer
from stable_baselines3.common.torch_layers import create_mlp
from stable_baselines3.dqn.policies import DQNPolicy, QNetwork


class NoisyLinear(nn.Linear):
    """Factorised Gaussian exploration. Evaluation uses the mean weights."""

    def __init__(self, input_size, output_size):
        super().__init__(input_size, output_size)
        self.weight_scale = nn.Parameter(th.full_like(self.weight, 0.5 / sqrt(input_size)))
        self.bias_scale = nn.Parameter(th.full_like(self.bias, 0.5 / sqrt(output_size)))

    def forward(self, x):
        if not self.training:
            return super().forward(x)

        def noise(size):
            z = x.new_empty(size).normal_()
            return z.sign() * z.abs().sqrt()

        output = noise(self.out_features)
        matrix = th.outer(output, noise(self.in_features))
        return F.linear(x, self.weight + matrix * self.weight_scale, self.bias + output * self.bias_scale)


class PriorityBuffer(NStepReplayBuffer):
    """Proportional priorities for one environment. O(capacity) sampling per minibatch."""

    def __init__(self, *args, alpha, beta, **kwargs):
        super().__init__(*args, **kwargs)
        if self.n_envs != 1 or not 0 <= alpha <= 1 or not 0 <= beta <= 1:
            raise ValueError("Priorities require one environment and alpha, beta in [0, 1]")
        self.alpha, self.initial_beta = alpha, beta
        self.beta = beta
        self.priorities = np.ones(self.buffer_size)
        self.maximum = 1.0

    def add(self, *args, **kwargs):
        self.priorities[self.pos] = self.maximum
        super().add(*args, **kwargs)

    def sample(self, batch_size, env=None):
        p = self.priorities[:self.size()] ** self.alpha
        p /= p.sum()
        self.indices = np.random.choice(len(p), batch_size, p=p)
        self.weights = (p.min() / p[self.indices]) ** self.beta
        return self._get_samples(self.indices, env)

    def update(self, divergence):
        values = divergence.detach().cpu().numpy().clip(min=0) + 1e-6
        self.priorities[self.indices] = values
        self.maximum = max(self.maximum, float(values.max()))


def project(probabilities, locations, support):
    """Assign each shifted atom to adjacent bins, preserving mass at exact bins."""
    step = (support[-1] - support[0]) / (support.numel() - 1)
    position = ((locations - support[0]) / step).clamp(0, support.numel() - 1)
    low, high = position.floor().long(), position.ceil().long()
    fraction = position - low
    output = th.zeros_like(probabilities)
    output.scatter_add_(1, low, probabilities * (1 - fraction))
    output.scatter_add_(1, high, probabilities * fraction)
    return output


class Heads(QNetwork):
    """Independent actor and critics for SAC, shared features for dueling heads."""

    def __init__(self, *, dueling, support, noisy, actor, **kwargs):
        super().__init__(**kwargs)
        self.register_buffer("support", None if support is None else th.linspace(*support))
        self.atoms = 1 if support is None else support[-1]
        self.dueling, self.actor = dueling, actor
        actions = int(self.action_space.n)
        if actor:
            self.critics = nn.ModuleList([
                nn.Sequential(*create_mlp(self.features_dim, actions, self.net_arch, self.activation_fn))
                for _ in range(2)])
        else:
            width = self.net_arch[-1] if self.net_arch else self.features_dim
            self.q_net = nn.Sequential(*create_mlp(self.features_dim, -1, self.net_arch, self.activation_fn))
            linear = NoisyLinear if noisy else nn.Linear
            self.action = linear(width, actions * self.atoms)
            if dueling:
                self.value = linear(width, self.atoms)

    def features(self, obs):
        return self.extract_features(obs, self.features_extractor)

    def logits(self, obs):
        hidden = self.q_net(self.features(obs))
        values = self.action(hidden).reshape(-1, int(self.action_space.n), self.atoms)
        if self.dueling:
            values = values - values.mean(1, keepdim=True) + self.value(hidden).unsqueeze(1)
        return values

    def forward(self, obs):
        if self.actor:
            return self.q_net(self.features(obs))
        values = self.logits(obs)
        if self.support is None:
            return values.squeeze(-1)
        return (values.softmax(-1) * self.support).sum(-1)

    def critic_values(self, obs):
        features = self.features(obs)
        return th.stack([critic(features) for critic in self.critics])


class TrafficPolicy(DQNPolicy):
    def __init__(self, *args, heads, **kwargs):
        self.heads = heads
        super().__init__(*args, **kwargs)

    def _get_constructor_parameters(self):
        return {**super()._get_constructor_parameters(), "heads": self.heads}

    def make_q_net(self):
        args = self._update_features_extractor(self.net_args, features_extractor=None)
        return Heads(**self.heads, **args).to(self.device)

    def _predict(self, obs, deterministic=True):
        if self.heads["actor"] and not deterministic:
            return th.distributions.Categorical(logits=self.q_net(obs)).sample()
        if self.heads["noisy"]:
            self.q_net.set_training_mode(not deterministic)
        return self.q_net(obs).argmax(1)


class ValueAgent(DQN):
    double = dueling = categorical = rainbow = actor = False

    def __init__(self, policy, env, *, v_min=-10000., v_max=0., atoms=51,
                 priority_alpha=0.5, priority_beta=0.4, **kwargs):
        if policy not in ("MlpPolicy", TrafficPolicy, DQNPolicy):
            raise ValueError("These discrete agents require MlpPolicy and vector observations")
        if self.categorical and (type(atoms) is not int or atoms < 2 or
                                 not isfinite(v_min) or not isfinite(v_max) or v_min >= v_max):
            raise ValueError("Categorical support requires finite v_min < v_max and at least 2 atoms")
        if self.rainbow:
            if kwargs.get("replay_buffer_class") or kwargs.get("replay_buffer_kwargs"):
                raise ValueError("Rainbow manages the priority buffer")
            steps = kwargs.pop("n_steps", 3)
            if type(steps) is not int or steps < 1 or steps > kwargs.get("buffer_size", 1_000_000):
                raise ValueError("Rainbow n_steps must be a positive integer within buffer_size")
            kwargs.update(replay_buffer_class=PriorityBuffer, replay_buffer_kwargs=dict(
                alpha=priority_alpha, beta=priority_beta, n_steps=steps, gamma=kwargs.get("gamma", 0.99)))
        if self.actor or self.rainbow:
            kwargs.update(exploration_initial_eps=0., exploration_final_eps=0.)
        if self.dueling or self.categorical or self.actor:
            heads = dict(dueling=self.dueling, noisy=self.rainbow, actor=self.actor,
                         support=(v_min, v_max, atoms) if self.categorical else None)
            kwargs["policy_kwargs"] = {**(kwargs.get("policy_kwargs") or {}), "heads": heads}
            policy = TrafficPolicy
        super().__init__(policy, env, **kwargs)

    def _loss(self, data, discount):
        action = data.actions.long()
        continuation = (1 - data.dones) * discount
        with th.no_grad():
            selector = self.q_net if self.double else self.q_net_target
            next_action = selector(data.next_observations).argmax(1, keepdim=True)
        if self.categorical:
            support = self.q_net.support
            rows = th.arange(len(action), device=self.device)
            with th.no_grad():
                if self.rainbow:
                    for layer in self.q_net_target.modules():
                        if isinstance(layer, NoisyLinear):
                            layer.train()
                future = self.q_net_target.logits(data.next_observations)[rows, next_action[:, 0]]
                shifted = data.rewards + continuation * support
                probabilities = future.softmax(1)
                outside = (shifted < support[0]) | (shifted > support[-1])
                self.logger.record_mean("train/clipped_mass", (outside * probabilities).sum(1).mean().item())
                target = project(probabilities, shifted, support)
                self.logger.record_mean("train/support_edge_mass", target[:, [0, -1]].sum(1).mean().item())
            logits = self.q_net.logits(data.observations)[rows, action[:, 0]]
            log_p = logits.log_softmax(1)
            loss = -(target * log_p).sum(1)
            if self.rainbow:
                self.replay_buffer.update(F.kl_div(log_p, target, reduction="none").sum(1))
                loss = loss * loss.new_tensor(self.replay_buffer.weights)
            return loss.mean()

        with th.no_grad():
            future = self.q_net_target(data.next_observations).gather(1, next_action)
            target = data.rewards + continuation * future
        estimate = self.q_net(data.observations).gather(1, action)
        self.logger.record_mean("train/mean_q", estimate.detach().mean().item())
        return F.smooth_l1_loss(estimate, target)

    def train(self, gradient_steps, batch_size=100):
        self.policy.set_training_mode(True)
        self._update_learning_rate(self.policy.optimizer)
        if self.rainbow:
            replay = self.replay_buffer
            replay.beta = 1 - (1 - replay.initial_beta) * max(0., self._current_progress_remaining)
            self.logger.record("train/priority_beta", replay.beta)
        for _ in range(gradient_steps):
            data = self.replay_buffer.sample(batch_size, env=self._vec_normalize_env)
            loss = self._loss(data, self.gamma if data.discounts is None else data.discounts)
            self.policy.optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(self.q_net.parameters(), self.max_grad_norm)
            self.policy.optimizer.step()
            self.logger.record_mean("train/loss", loss.item())
            self._n_updates += 1
        self.logger.record("train/n_updates", self._n_updates)


class DoubleDQN(ValueAgent):
    double = True


class DuelingDQN(ValueAgent):
    dueling = True


class DoubleDuelingDQN(ValueAgent):
    double = dueling = True


class C51(ValueAgent):
    categorical = True


class Rainbow(ValueAgent):
    double = dueling = categorical = rainbow = True


class DiscreteSAC(ValueAgent):
    """Exact categorical expectations, twin target critics and fixed temperature."""
    actor = True

    def __init__(self, policy, env, *, ent_coef=0.2, **kwargs):
        if not isfinite(ent_coef) or ent_coef < 0:
            raise ValueError("ent_coef must be finite and nonnegative")
        self.ent_coef = ent_coef
        kwargs.setdefault("target_update_interval", 1)
        kwargs.setdefault("tau", 0.005)
        super().__init__(policy, env, **kwargs)

    def _loss(self, data, discount):
        with th.no_grad():
            log_next = self.q_net(data.next_observations).log_softmax(1)
            future = self.q_net_target.critic_values(data.next_observations).amin(0)
            value = (log_next.exp() * (future - self.ent_coef * log_next)).sum(1, keepdim=True)
            target = data.rewards + (1 - data.dones) * discount * value
        qs = self.q_net.critic_values(data.observations)
        actions = data.actions.long().unsqueeze(0).expand(2, -1, -1)
        critic = F.mse_loss(qs.gather(2, actions), target.unsqueeze(0).expand_as(actions))
        log_p = self.q_net(data.observations).log_softmax(1)
        actor = (log_p.exp() * (self.ent_coef * log_p - qs.detach().amin(0))).sum(1).mean()
        self.logger.record_mean("train/actor_loss", actor.item())
        self.logger.record_mean("train/critic_loss", critic.item())
        self.logger.record_mean("train/entropy", -(log_p.exp() * log_p).detach().sum(1).mean().item())
        return actor + critic
