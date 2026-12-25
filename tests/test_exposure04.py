import json
from math import exp, log

import pytest

from junctionrl.experiments.config import normalize
from junctionrl.experiments.exposure import _checkpoints, exposure
from junctionrl.experiments.presets import get_preset
from junctionrl.gui.adapter import validate_config


def _junction(*, episodes=2, every=1, steps=7, algorithm=None):
    return normalize(dict(
        environment=dict(kind="junction", scenario="protected_cross", duration_s=10, decision_s=3,
                         reward="queue_pln"),
        algorithm=algorithm or dict(name="ppo", parameters=dict(n_steps=steps)),
        training=dict(episodes=episodes, checkpoint_every_episodes=every,
                      policy_seeds=[7, 8], traffic_seeds=[10, 11]),
        validation=dict(traffic_seeds=[20, 21]), evaluation=dict(traffic_seeds=[30, 31, 32]),
    ))


def test_partial_hold_overshoot_and_measurement_cost():
    result = exposure(_junction())
    assert result["episode"]["final_hold_s"] == 1
    assert result["episode"]["decisions"] == 4
    assert result["episode"]["traffic_warmup_s"] == 0
    assert result["checkpoints"]["boundaries"] == [
        dict(rollouts=1, decisions=7, completed_episodes=1, partial_episode_decisions=3),
        dict(rollouts=2, decisions=14, completed_episodes=3, partial_episode_decisions=2),
    ]
    train = result["training"]
    assert train["requested_decisions_per_learner"] == 8
    assert train["overshoot_decisions_per_learner"] == 6
    assert train["overshoot_episodes_per_learner"] == 1
    assert train["overshoot_simulated_s_per_learner"] == 16
    assert train["simulated_s_per_learner"] == 36
    assert train["total_simulated_s"] == 72
    assert train["repeated_requested_episodes_per_learner"] == 0
    assert train["repeated_completed_episodes_per_learner"] == 1
    assert result["validation"]["final"] == dict(episodes=4, simulated_s=40, decisions=16)
    assert result["validation"]["retained_checkpoints"] == dict(episodes=8, simulated_s=80, decisions=32)
    assert result["validation"]["total_with_retained_checkpoints"] == dict(episodes=12, simulated_s=120, decisions=48)
    assert result["evaluation"]["total"] == dict(episodes=12, simulated_s=120, decisions=48)
    assert result["reward"]["decision_reward_units"] == "vehicles_per_second"
    assert result["learning"]["effective_batch_size"] == 7
    assert result["learning"]["training_calls_per_learner"] == 2
    assert json.loads(json.dumps(result, allow_nan=False)) == result


def test_checkpoint_preview_matches_runner_threshold_rule():
    for episodes in range(1, 16):
        for every in range(1, 6):
            for per_episode in range(1, 6):
                for rollout in range(1, 12):
                    saved, decisions = 0, 0
                    expected = []
                    while saved < episodes:
                        decisions += rollout
                        completed, partial = divmod(decisions, per_episode)
                        next_target = min(episodes, (saved // every + 1) * every)
                        if completed >= next_target:
                            saved = completed
                            expected.append(dict(rollouts=decisions // rollout, decisions=decisions,
                                                 completed_episodes=completed, partial_episode_decisions=partial))
                    predicted = _checkpoints(episodes, every, per_episode, rollout)
                    assert predicted["count_per_learner"] == len(expected)
                    assert predicted["boundaries"] == expected[:9] + expected[max(9, len(expected) - 1):]


def test_workbench_warnings_explain_the_problem_and_link_to_the_fix():
    config = _junction()
    checked = validate_config(config)
    notes = {row["path"]: row["message"] for row in checked["warnings"]}
    assert "waits for 3 more decisions" in notes["training.checkpoint_every_episodes"]
    assert "multiple of 7 episodes" in notes["training.checkpoint_every_episodes"]
    assert "Set Batch size to 7" in notes["algorithm.parameters.batch_size"]
    assert "instead of 3" in notes["environment.decision_s"]
    details = {row["path"]: row["message"] for row in exposure(config)["warning_details"]}
    assert details["algorithm.parameters.batch_size"] == notes["algorithm.parameters.batch_size"]
    assert "3 episodes with 2 training traffic seeds" in details["training.traffic_seeds"]
    assert "enter at least 3 distinct seeds" in details["training.traffic_seeds"]

    config["training"].update(episodes=7, checkpoint_every_episodes=7, traffic_seeds=list(range(10, 17)))
    config["algorithm"]["parameters"]["batch_size"] = 7
    checked = validate_config(config)
    assert [row["path"] for row in checked["warnings"]] == ["environment.decision_s"]
    remaining = {row["path"] for row in exposure(checked["config"])["warning_details"]}
    assert remaining == {"environment.reward"}


def test_large_budget_checkpoint_preview_is_bounded():
    result = exposure(_junction(episodes=10**12, steps=4))
    checkpoints = result["checkpoints"]
    assert checkpoints["count_per_learner"] == 10**12
    assert len(checkpoints["boundaries"]) == 10
    assert checkpoints["boundaries"][-1]["completed_episodes"] == 10**12
    assert checkpoints["omitted_boundaries_per_learner"] == 10**12 - 10


@pytest.mark.parametrize("episodes, starts, gradients, calls, warmup", [
    (1, 4, 1, 0, 4), (1, 128, 1, 0, 4), (2, 4, 1, 1, 4),
    (2, 4, 0, 0, 4), (3, 4, -1, 2, 4),
])
def test_replay_uses_strict_warmup_and_update_gate(episodes, starts, gradients, calls, warmup):
    result = exposure(_junction(episodes=episodes, algorithm=dict(
        name="dqn", parameters=dict(learning_starts=starts, gradient_steps=gradients),
    )))
    learning = result["learning"]
    assert learning["rollout_decisions"] == 4
    assert learning["training_calls_per_learner"] == calls
    assert learning["zero_training_calls_possible"] == (calls == 0)
    assert learning["collected_warmup_decisions_per_learner"] == warmup
    assert learning["first_eligible_training_boundary_decisions"] == (4 * (starts // 4 + 1) if gradients else None)
    assert learning["effective_batch_size"] == 32


def test_discount_link_and_research_preset():
    result = exposure(get_preset("research"))
    assert result["discount"]["gamma_per_decision"] == pytest.approx(exp(-9 / 300))
    assert result["discount"]["half_life_s_at_full_hold"] == pytest.approx(300 * log(2))
    assert result["discount"]["within_hold_exponential_time_constant_s"] == 300
    assert result["reward"]["first_sample_discount_exponent"] == 0
    assert result["training"]["learners"] == 3
    assert result["validation"]["retained_checkpoints"]["episodes"] == 48


@pytest.mark.parametrize("gamma, status", [(0, "instant"), (1, "infinite")])
def test_discount_boundaries_serialize_without_nonfinite_numbers(gamma, status):
    config = _junction(algorithm=dict(name="ppo", parameters=dict(n_steps=7, gamma=gamma)))
    discount = exposure(config)["discount"]
    assert discount["half_life_s_at_full_hold"] is None
    assert discount["half_life_status"] == status
    json.dumps(discount, allow_nan=False)


def test_action_dependent_cadence_leaves_decisions_and_retained_cost_unknown():
    config = _junction()
    config["environment"] = dict(kind="single_cross", scenario="single_cross", duration_s=10, reward="queue_sum")
    result = exposure(normalize(config))
    assert result["episode"]["decisions"] is None
    assert result["episode"]["decision_upper_bound"] == 4
    assert result["checkpoints"]["boundaries"] is None
    assert result["training"]["simulated_s_per_learner"] is None
    assert result["validation"]["final"] == dict(episodes=4, simulated_s=40, decisions=None)
    assert result["validation"]["retained_checkpoints"]["episodes"] is None
    assert result["evaluation"]["total"]["simulated_s"] == 120
    assert result["discount"]["gamma_per_simulated_second_at_full_hold"] is None
    assert result["reward"]["decision_reward_units"] == "vehicles"


def test_corridor_fixed_reference_has_no_learner_decision_count():
    config = _junction()
    config["environment"] = dict(kind="corridor", scenario="pair", duration_s=10, reward="network")
    result = exposure(normalize(config))
    assert result["episode"]["decisions"] == 4
    assert result["evaluation"]["learned"]["decisions"] == 24
    assert result["evaluation"]["baselines"]["fixed"]["decisions"] is None
    assert result["evaluation"]["baselines"]["queue"]["decisions"] == 12
    assert result["evaluation"]["total"] == dict(episodes=12, simulated_s=120, decisions=None)
