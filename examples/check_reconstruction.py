"""Run a fixed and a seeded random protected junction reconstruction on Windows."""

import json
from dataclasses import asdict
from random import Random
from time import perf_counter

from junctionrl.counterfactual import compare_requests, equivalent_requests, sample_decisions
from junctionrl.reconstruction import ReplayConfig, check_reconstruction, record_episode


def traffic_evidence(episode):
    changes = 0
    previous = {}
    for second in episode.seconds:
        vehicles = {v.id: v for v in second.vehicles}
        changes += sum(
            v.id in previous and previous[v.id].road == v.road and previous[v.id].lane != v.lane
            for v in vehicles.values()
        )
        previous = vehicles
    return {
        "peak_queued_vehicles": max(sum(second.queues) for second in episode.seconds),
        "peak_pending_vehicles": max(len(second.pending) for second in episode.seconds),
        "observed_same_edge_lane_changes": changes,
    }


def run(config, policy, label, checkpoint_index):
    started = perf_counter()
    episode = record_episode(config, policy, label=label)
    record_s = perf_counter() - started
    comparisons = check_reconstruction(episode, checkpoint_index)
    branches = []
    indices = {
        sample_decisions(
            episode, count=1, seed=313, horizon_s=29, minimum_queue=5,
            require_switch_opportunity=allow_switch,
        )[0]
        for allow_switch in (False, True)
    }
    for index in sorted(indices):
        original = episode.actions[index]
        requests = (original, (original + 1) % 8, (original + 2) % 8)
        alternatives = compare_requests(episode, index, requests, horizon_s=29)
        branches.append({
            "decision_index": index, "start_s": alternatives[0].start_s,
            "end_s": alternatives[0].end_s,
            "equivalent_requests": equivalent_requests(alternatives),
            "actions": [{
                "request": branch.action, "reward_delta": branch.reward_delta,
                "signal_changed_in_first_decision": branch.signal_differs_during_first_decision,
                "clock_changed_in_first_decision": branch.clock_differs_during_first_decision,
                "matches_source": branch.comparison.equal,
            } for branch in alternatives],
        })
    return {
        "source_id": episode.id, "simulator": episode.simulator, "label": label,
        "record_wall_s": record_s, "traffic": traffic_evidence(episode),
        "checkpoint_s": episode.decision_times_s[checkpoint_index],
        "restores": [asdict(result) for result in comparisons],
        "branches": branches,
    }


def main():
    rng = Random(49)
    for result in (
        run(ReplayConfig(7, 91), "fixed", "fixed", 15),
        run(ReplayConfig(733, 361), lambda _: rng.randrange(8), "random-49", 67),
    ):
        print(json.dumps(result))


if __name__ == "__main__":
    main()
