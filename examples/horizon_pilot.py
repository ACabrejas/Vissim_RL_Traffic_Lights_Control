"""Cross queue reward sampling and discount clocks in a bounded tabular pilot."""

import argparse
import json
import os
import sys
from bisect import bisect_right
from contextlib import redirect_stdout
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from random import Random
from statistics import mean

from junctionrl.control import TwoStageTiming, discount_factor, discounted_interval
from junctionrl.demand import PROFILES
from junctionrl.experiment import evaluate
from junctionrl.rewards import queue_sum
from junctionrl.sumo import Observation, SingleCross, Step


TIMING = TwoStageTiming(maximum_green_s=45)
DURATION_S = 600
HALF_LIFE_S = 60
DECISION_REFERENCE_S = 6
DECISION_GAMMA = discount_factor(DECISION_REFERENCE_S, half_life_s=HALF_LIFE_S)
LEARNING_RATE = 0.2
EPSILON = (0.6, 0.5, 0.4, 0.3, 0.2, 0.15, 0.1, 0.05)
TRAINING_SEEDS = (41, 42, 43)
EVALUATION_SEEDS = (1001, 1002, 1003)
REGIMES = ("balanced", "arterial", "near_saturation")
GREEN_AGE_THRESHOLDS = (1, 15, 30, TIMING.maximum_green_s)
AXIS_QUEUE_THRESHOLDS = (1, 4, 8)
METRICS = ("mean_queue_vehicles", "arrived", "vehicle_time_loss_s", "max_occupied_red_s")

State = tuple[int, int, int, int]
QTable = dict[State, list[float]]


@dataclass(frozen=True)
class Method:
    reward: str
    clock: str

    @property
    def name(self):
        return f"{self.reward}_{self.clock}"

    def interval(self, step: Step, queue_rewards: list[float]) -> tuple[float, float]:
        """Return the immediate reward and the continuation multiplier."""
        if self.reward == "accumulated" and self.clock == "elapsed":
            return discounted_interval(queue_rewards, half_life_s=HALF_LIFE_S)
        reward = step.reward if self.reward == "snapshot" else sum(queue_rewards)
        discount = (DECISION_GAMMA if self.clock == "decision"
                    else discount_factor(step.seconds, half_life_s=HALF_LIFE_S))
        return reward, discount


METHODS = tuple(Method(reward, clock) for reward in ("snapshot", "accumulated")
                for clock in ("decision", "elapsed"))


def state_key(observation: Observation) -> State:
    stage = observation.stage
    active = observation.queues[stage] + observation.queues[stage + 2]
    opposing = observation.queues[1 - stage] + observation.queues[3 - stage]
    return (
        stage,
        bisect_right(GREEN_AGE_THRESHOLDS, observation.green_age_s),
        bisect_right(AXIS_QUEUE_THRESHOLDS, active),
        bisect_right(AXIS_QUEUE_THRESHOLDS, opposing),
    )


def legal_actions(state: State) -> tuple[int, ...]:
    stage, age, _, _ = state
    if age == len(GREEN_AGE_THRESHOLDS):
        return (1 - stage,)
    # Put the current stage first so max() keeps green on a tie.
    return stage, 1 - stage


def greedy_action(q_values: QTable, state: State) -> int:
    values = q_values.get(state, (0.0, 0.0))
    return max(legal_actions(state), key=values.__getitem__)


def target(method: Method, step: Step, queue_rewards: list[float], q_values: QTable) -> float:
    reward, discount = method.interval(step, queue_rewards)
    if step.done:
        return reward
    next_state = state_key(step.observation)
    if next_state not in q_values:
        return reward
    return reward + discount * q_values[next_state][greedy_action(q_values, next_state)]


def traffic_seeds(training_seed: int) -> tuple[int, ...]:
    # Use disjoint non-evaluation traffic blocks for the predefined groups.
    start = 100_000 + training_seed * len(EPSILON)
    return tuple(range(start, start + len(EPSILON)))


def train(method: Method, training_seed: int) -> tuple[QTable, list[int]]:
    q_values: QTable = {}
    episode_decisions = []
    exploration_seeds = Random(training_seed)
    for seed, epsilon in zip(traffic_seeds(training_seed), EPSILON, strict=True):
        # Restart the common random stream per episode. Consume both draws even
        # when a method exploits or when the cap leaves only one legal action.
        rng = Random(exploration_seeds.getrandbits(64))
        queue_rewards: list[float] = []
        decisions = 0

        def record(sample):
            queue_rewards.append(queue_sum(sample.queues))

        with SingleCross(seed=seed, duration=DURATION_S, timing=TIMING,
                         demand=PROFILES["balanced"], on_sample=record) as env:
            state = state_key(env.observe())
            while True:
                explore = rng.random() < epsilon
                action_draw = rng.random()
                if explore:
                    actions = legal_actions(state)
                    action = actions[int(action_draw * len(actions))]
                else:
                    action = greedy_action(q_values, state)
                queue_rewards.clear()
                step = env.step(action)
                desired = target(method, step, queue_rewards, q_values)
                values = q_values.setdefault(state, [0.0, 0.0])
                values[action] += LEARNING_RATE * (desired - values[action])
                decisions += 1
                if step.done:
                    break
                state = state_key(step.observation)
        episode_decisions.append(decisions)
    return q_values, episode_decisions


def measure(policy, regime: str, seed: int) -> dict:
    detailed = evaluate(policy, seed=seed, duration=DURATION_S, timing=TIMING,
                        demand=PROFILES[regime], detailed=True)
    gaps = detailed["max_occupied_red_s_by_axis"]
    return {
        "scheduled": detailed["scheduled"],
        "mean_queue_vehicles": detailed["mean_queue_vehicles"],
        "arrived": detailed["arrived"],
        "vehicle_time_loss_s": detailed["vehicle_time_loss_s"],
        "max_occupied_red_s": max(gaps.values()),
        "max_occupied_red_s_by_axis": gaps,
    }


def pilot() -> dict:
    cases = tuple((regime, seed) for regime in REGIMES for seed in EVALUATION_SEEDS)
    fixed = [measure(None, regime, seed) for regime, seed in cases]
    groups = []
    for training_seed in TRAINING_SEEDS:
        methods = {}
        for method in METHODS:
            q_values, counts = train(method, training_seed)

            def policy(observation):
                return greedy_action(q_values, state_key(observation))

            methods[method.name] = {
                "training_decisions": sum(counts),
                "training_decisions_by_episode": counts,
                "visited_states": len(q_values),
                "evaluation": [measure(policy, regime, seed) for regime, seed in cases],
            }
        groups.append({"training_seed": training_seed, "traffic_seeds": traffic_seeds(training_seed),
                       "methods": methods})

    contrasts = {}
    for reward in ("snapshot", "accumulated"):
        contrasts[reward] = {}
        for regime in REGIMES:
            indices = [i for i, (name, _) in enumerate(cases) if name == regime]
            contrasts[reward][regime] = {
                metric: [mean(
                    group["methods"][f"{reward}_elapsed"]["evaluation"][i][metric]
                    - group["methods"][f"{reward}_decision"]["evaluation"][i][metric]
                    for i in indices
                ) for group in groups] for metric in METRICS
            }

    backend = os.environ.get("RL_TSC_BACKEND", "libsumo" if os.name == "nt" else "traci")
    return {
        "schema_version": 1,
        "scenario": "SUMO Single Cross Straight",
        "scope": "Exploratory comparison at one prespecified half-life",
        "backend": backend,
        "backend_package_version": version(backend),
        "time_to_teleport_s": -1,
        "timing": asdict(TIMING),
        "episode_duration_s": DURATION_S,
        "demand_hourly_rates_by_approach": {
            regime: PROFILES[regime].hourly_rates_by_approach for regime in REGIMES
        },
        "training": {
            "algorithm": "tabular Q-learning",
            "demand_regime": "balanced",
            "training_seeds": TRAINING_SEEDS,
            "episodes_per_method_per_seed": len(EPSILON),
            "learning_rate": LEARNING_RATE,
            "q_initial_value": 0.0,
            "epsilon_by_episode": EPSILON,
            "exploration_rng": "Python Random, seeded per episode by 64-bit draws from the training seed",
            "greedy_ties": "keep current stage, except switch at the cap",
            "terminal_bootstrap": False,
            "state": ["stage", "green_age_bin", "active_axis_queue_bin", "opposing_axis_queue_bin"],
            "green_age_bin_lower_bounds_s": (0, *GREEN_AGE_THRESHOLDS),
            "axis_queue_bin_lower_bounds_vehicles": (0, *AXIS_QUEUE_THRESHOLDS),
        },
        "reward_and_discount": {
            "snapshot": "negative total queue at decision end, credited as an immediate lump",
            "accumulated": "negative total queue sampled at each one-second end, including clearance",
            "decision": "unweighted within-step rewards and constant continuation per decision",
            "elapsed": "elapsed-time continuation; accumulated samples weighted at second ends",
            "half_life_s": HALF_LIFE_S,
            "decision_reference_s": DECISION_REFERENCE_S,
            "decision_gamma": DECISION_GAMMA,
        },
        "evaluation": {
            "traffic_seeds": EVALUATION_SEEDS,
            "case_order": [{"regime": regime, "traffic_seed": seed} for regime, seed in cases],
            "policy": "greedy",
            "metrics": {
                "mean_queue_vehicles": "mean total halting vehicles across seconds",
                "arrived": "trips completed by episode end",
                "vehicle_time_loss_s": "sum of time loss across completed and unfinished inserted trips",
                "max_occupied_red_s": "longest interval with a queued axis and no green for it",
            },
            "fixed_reference": fixed,
        },
        "groups": groups,
        "elapsed_minus_decision_means_by_training_seed": contrasts,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write compact JSON here instead of stdout")
    args = parser.parse_args(argv)
    with redirect_stdout(sys.stderr):
        result = pilot()
    payload = json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n"
    if args.output is None:
        sys.stdout.write(payload)
    else:
        args.output.write_text(payload, encoding="utf-8")


if __name__ == "__main__":
    main()
