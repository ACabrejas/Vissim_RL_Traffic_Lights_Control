from dataclasses import replace

import pytest

from examples import horizon_pilot as pilot
from junctionrl.sumo import Observation, Step


def test_reward_and_discount_cells_use_second_ends_and_elapsed_duration():
    observation = Observation((1, 0, 1, 0), stage=0, green_age_s=6)
    step = Step(observation, reward=-2.0, done=False, seconds=3, time=12)
    rewards = [-4.0, -3.0, -2.0]
    one_second_gamma = 0.5 ** (1 / 60)
    elapsed_gamma = one_second_gamma**3
    decision_gamma = 0.5 ** (6 / 60)
    expected = {
        "snapshot_decision": (-2, decision_gamma),
        "snapshot_elapsed": (-2, elapsed_gamma),
        "accumulated_decision": (-9, decision_gamma),
        "accumulated_elapsed": (
            sum(reward * one_second_gamma**i for i, reward in enumerate(rewards, start=1)),
            elapsed_gamma,
        ),
    }
    assert {method.name for method in pilot.METHODS} == expected.keys()
    for method in pilot.METHODS:
        assert method.interval(step, rewards) == pytest.approx(expected[method.name])


def test_greedy_ties_and_bootstrap_obey_the_cap():
    observation = Observation((1, 2, 3, 5), stage=1, green_age_s=45)
    capped = pilot.state_key(observation)
    before_cap = pilot.state_key(replace(observation, green_age_s=44))
    startup = pilot.state_key(replace(observation, green_age_s=0))
    assert capped == (1, 4, 2, 2)
    assert startup == (1, 0, 2, 2)
    assert pilot.greedy_action({}, before_cap) == 1
    assert pilot.greedy_action({}, capped) == 0

    q_values = {capped: [10.0, 30.0]}
    step = Step(observation, reward=-1.0, done=False, seconds=1, time=47)
    for method in pilot.METHODS:
        reward, continuation = method.interval(step, [-1.0])
        assert pilot.target(method, step, [-1.0], q_values) == pytest.approx(reward + continuation * 10)
        assert pilot.target(method, replace(step, done=True), [-1.0], q_values) == pytest.approx(reward)


def test_pilot_pairs_train_and_evaluation_cases(monkeypatch):
    pytest.importorskip("sumo")
    pytest.importorskip("traci")
    monkeypatch.setattr(pilot, "DURATION_S", 60)
    monkeypatch.setattr(pilot, "EPSILON", (0.6, 0.05))
    monkeypatch.setattr(pilot, "TRAINING_SEEDS", (41, 42))
    monkeypatch.setattr(pilot, "EVALUATION_SEEDS", (1001, 1002))
    result = pilot.pilot()
    evaluation = result["evaluation"]
    assert evaluation["case_order"] == [
        {"regime": regime, "traffic_seed": seed}
        for regime in pilot.REGIMES for seed in pilot.EVALUATION_SEEDS
    ]
    fixed = evaluation["fixed_reference"]
    assert len(fixed) == len(evaluation["case_order"])
    for group in result["groups"]:
        assert set(group["traffic_seeds"]).isdisjoint(evaluation["traffic_seeds"])
        assert len(group["traffic_seeds"]) == len(pilot.EPSILON)
        assert len(group["methods"]) == 4
        for method in group["methods"].values():
            counts = method["training_decisions_by_episode"]
            assert len(counts) == len(group["traffic_seeds"])
            assert all(count > 0 for count in counts)
            assert method["training_decisions"] == sum(counts)
            for baseline, learned in zip(fixed, method["evaluation"], strict=True):
                assert learned["scheduled"] == baseline["scheduled"]
                assert set(pilot.METRICS) <= learned.keys()
    assert set(result["groups"][0]["traffic_seeds"]).isdisjoint(result["groups"][1]["traffic_seeds"])
