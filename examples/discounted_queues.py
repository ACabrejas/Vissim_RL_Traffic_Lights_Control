"""Compare a discounted queue trace with the same return split by decision."""

from math import isclose

from junctionrl.control import TwoStageTiming, discounted_interval
from junctionrl.experiment import longest_queue
from junctionrl.rewards import queue_sum
from junctionrl.sumo import SingleCross


def run(*, seed=1001, duration=600, half_life_s=60, all_red_s=2):
    timing = TwoStageTiming(all_red_s=all_red_s)
    rewards = []
    total = 0.0
    weight = 1.0

    def record(sample):
        rewards.append(queue_sum(sample.queues))

    with SingleCross(seed=seed, duration=duration, timing=timing, on_sample=record) as env:
        while True:
            start = len(rewards)
            step = env.step(longest_queue(env.observe()))
            reward, continuation = discounted_interval(rewards[start:], half_life_s=half_life_s)
            total += weight * reward
            weight *= continuation
            if step.done:
                break
    entire_trace, _ = discounted_interval(rewards, half_life_s=half_life_s)
    return total, entire_trace


if __name__ == "__main__":
    decisions, trace = run()
    if not isclose(decisions, trace, abs_tol=1e-10):
        raise RuntimeError("Decision and trace returns disagree")
    print(f"Discounted queue reward (vehicle-seconds) by decision {decisions:.6f}, by second {trace:.6f}")
