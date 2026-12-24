"""Junction objectives with consistent discounting at different request intervals."""

from math import exp, fsum

import gymnasium as gym


class IntervalReward(gym.Wrapper):
    """Aggregate samples inside the hold using the physical discount time."""

    def __init__(self, env, objective, discount_s, scale):
        super().__init__(env)
        self.objective = objective
        self.weights = tuple(exp(-k / discount_s) for k in range(env.unwrapped.decision_s))
        self.denominator = scale * discount_s

    def _sample(self, conn, queues):
        if self.previous:
            self.previous(conn, queues)
        if self.objective == "queue":
            reward = -sum(queues)
        elif self.objective == "squared":
            reward = -sum(q*q for q in queues)
        elif self.objective == "total_squared":
            reward = -sum(queues)**2
        else:
            ratios = []
            for lane in self.unwrapped.network.lanes:
                for vehicle in conn.lane.getLastStepVehicleIDs(lane):
                    limit = conn.vehicle.getAllowedSpeed(vehicle)
                    ratios.append(conn.vehicle.getSpeed(vehicle)/limit if limit > 0 else 0.0)
            if self.objective == "speed":
                reward = fsum(ratios)/len(ratios) if ratios else 0.0
            else:
                reward = -fsum(max(0, 1 - ratio) for ratio in ratios)
        self.samples.append(reward)

    def step(self, action):
        self.samples = []
        base = self.unwrapped
        self.previous = previous = base.on_second
        sampler = self._sample
        # Hooks composed between decisions should see the original observer,
        # never a sampler that might later point back at them.
        base.on_second = sampler
        try:
            state, _, done, truncated, info = self.env.step(action)
        finally:
            if base.on_second is sampler:
                base.on_second = previous
            self.previous = None
        if len(self.samples) != info["step_duration_s"]:
            raise RuntimeError("Interval samples and SUMO duration disagree")
        value = fsum(self.weights[i]*r for i, r in enumerate(self.samples)) / self.denominator
        return state, value, done, truncated, dict(info, second_scores=self.samples)
