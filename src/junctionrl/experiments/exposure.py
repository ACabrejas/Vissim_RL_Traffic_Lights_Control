"""Estimate a fresh experiment's exposure without importing learning backends."""

from math import isfinite, log

from ..online_registry import PROVIDERS
from .config import TEMPE_DEMAND, dropout_reference_ids
from .traffic import decision_bound


_ON_POLICY = {"ppo", "a2c", "recurrent_ppo", "maskable_ppo", "trpo"}
_OFF_POLICY = {"dqn", "qrdqn", *PROVIDERS}
_CHECKPOINT_PREVIEW_LIMIT = 10


def _ceil_div(numerator, denominator):
    return (numerator + denominator - 1) // denominator


def _positive_int(value):
    return value if type(value) is int and value > 0 else None


def _sample_size(value, limit):
    if value is None:
        return limit
    positive = _positive_int(value)
    return min(positive, limit) if positive and limit else None


def batch_warning(steps, batch):
    """Explain how a complete rollout is divided into updates."""
    if batch > steps:
        return (f"Each rollout collects {steps} decisions. Batch size is {batch}, so the learner "
                f"can only use {steps} at once. Set Batch size to {steps} or raise Rollout decisions to {batch}.")
    if steps % batch:
        return (f"Each rollout collects {steps} decisions. With Batch size {batch}, the last batch "
                f"has only {steps % batch}. Choose a batch size that divides {steps} evenly, or change Rollout decisions.")
    return None


def _checkpoints(episodes, every, per_episode, rollout):
    """Count distinct rollout boundaries and preview the first ones and the last."""
    result = dict(every_episodes=every, count_per_learner=None, boundaries=None,
                  omitted_boundaries_per_learner=None)
    if per_episode is None or rollout is None:
        return result

    final_rollout = _ceil_div(episodes * per_episode, rollout)
    # At most one checkpoint is saved at each rollout boundary. If a rollout
    # spans a full checkpoint interval, every boundary through the final is due.
    if rollout >= every * per_episode:
        count = final_rollout
    else:
        regular = (episodes - 1) // every
        # The final, potentially shorter interval can share a regular boundary.
        count = regular + (_ceil_div(regular * every * per_episode, rollout) < final_rollout)

    def boundary(index):
        if rollout >= every * per_episode:
            boundary_rollout = index
        else:
            boundary_rollout = _ceil_div(min(index * every, episodes) * per_episode, rollout)
        decisions = boundary_rollout * rollout
        completed, partial = divmod(decisions, per_episode)
        return dict(rollouts=boundary_rollout, decisions=decisions, completed_episodes=completed,
                    partial_episode_decisions=partial)

    first = min(count, _CHECKPOINT_PREVIEW_LIMIT - 1)
    rows = [boundary(index) for index in range(1, first + 1)]
    if first < count:
        rows.append(boundary(count))
    return dict(result, count_per_learner=count, boundaries=rows,
                omitted_boundaries_per_learner=count - len(rows))


def _learning(algorithm, final, rollout, warnings):
    name, params = algorithm["name"], algorithm["parameters"]
    result = dict(rollout_decisions=rollout, configured_batch_size=None,
                  effective_batch_size=None, batch_basis=None, smaller_batch_size=None,
                  exploration_warmup_decisions=None, collected_warmup_decisions_per_learner=None,
                  first_eligible_training_boundary_decisions=None, training_calls_per_learner=None,
                  zero_training_calls_possible=None)
    if name in _ON_POLICY:
        # A2C consumes the whole rollout. TRPO uses minibatches for its critic.
        configured = params.get("batch_size")
        size = _sample_size(configured, rollout)
        remainder = rollout % size if size else 0
        result.update(configured_batch_size=configured, effective_batch_size=size,
                      batch_basis={"a2c": "whole_rollout", "trpo": "critic_minibatch"}.get(name, "minibatch"),
                      smaller_batch_size=remainder or None, exploration_warmup_decisions=0,
                      collected_warmup_decisions_per_learner=0,
                      first_eligible_training_boundary_decisions=rollout, zero_training_calls_possible=False)
        if final:
            result["training_calls_per_learner"] = final["rollouts"]
        if configured and rollout and size and (message := batch_warning(rollout, configured)):
            warnings.append(("algorithm.parameters.batch_size", message))
    elif name in _OFF_POLICY:
        configured = params.get("batch_size", 32)
        starts = params.get("learning_starts", 128)
        gradients = params.get("gradient_steps", 1)
        valid_warmup = type(starts) is int and starts >= 0
        result.update(configured_batch_size=configured, effective_batch_size=_positive_int(configured),
                      batch_basis="replay_sample", exploration_warmup_decisions=starts if valid_warmup else None)
        if valid_warmup and final:
            result["collected_warmup_decisions_per_learner"] = min(starts, final["decisions"])
        if rollout and valid_warmup and type(gradients) is int:
            # The SB3 gate is strict: timesteps must be greater than learning_starts.
            first = starts // rollout + 1
            if gradients:
                result["first_eligible_training_boundary_decisions"] = first * rollout
            if final or gradients == 0:
                calls = max(0, final["rollouts"] - first + 1) if gradients else 0
                result.update(training_calls_per_learner=calls, zero_training_calls_possible=calls == 0)
                if calls == 0:
                    if gradients == 0:
                        warnings.append(("algorithm.parameters.gradient_steps",
                                         "Gradient steps is 0, so the learner will not train. Set it to at least 1 to update the policy."))
                    else:
                        warnings.append(("algorithm.parameters.learning_starts",
                                         f"Training collects {final['decisions']} decisions per learner. The first update "
                                         f"needs {first * rollout}. Increase Episodes per learner or lower Learning starts."))
            elif first == 1:
                result["zero_training_calls_possible"] = False
    return result


def _discount(algorithm, cadence, interval):
    name, params = algorithm["name"], algorithm["parameters"]
    gamma = params.get("gamma", 0.99 if name in _ON_POLICY | _OFF_POLICY else None)
    # Validity of the model's other parameters is outside this calculation.
    if type(gamma) not in (int, float) or not 0 <= gamma <= 1:
        gamma = None
    per_second = half_life = None
    if cadence and gamma is not None:
        try:
            per_second = gamma ** (1 / cadence)
            if 0 < gamma < 1:
                half_life = (log(0.5) / log(gamma)) * cadence
                half_life = half_life if isfinite(half_life) else None
        except OverflowError:
            pass
    return dict(
        mode="physical_time_linked" if interval else "per_decision", gamma_per_decision=gamma,
        gamma_per_simulated_second_at_full_hold=per_second, half_life_s_at_full_hold=half_life,
        half_life_status=("undefined" if per_second is None else "instant" if gamma == 0
                          else "infinite" if gamma == 1 else "finite" if half_life is not None
                          else "out_of_range"),
        within_hold_exponential_time_constant_s=interval["discount_s"] if interval else None,
        learner_gamma_rescaled_for_short_hold=False if name in _ON_POLICY | _OFF_POLICY else None,
    )


def _reward(environment, interval):
    name = environment["reward"]
    units, aggregation = {
        "queue_sum": ("vehicle_seconds", "negative sum of one-second queue counts"),
        "queue_squared": ("vehicle_squared_seconds", "negative sum of one-second squared queue counts by sensor"),
        "network": ("vehicle_seconds", "negative sum of one-second queue counts across the corridor"),
        "local": ("vehicle_seconds", "negative sum of one-second queue counts at the focus junction"),
        "queue_pln": ("vehicles_per_second", "negative ending queue divided by actual hold seconds"),
        "delta_queue_pln": ("vehicles_per_second", "queue improvement divided by actual hold seconds"),
        "queue_integral": ("vehicle_seconds", "negative sum of one-second queue counts"),
        "queue_squared_integral": ("vehicle_squared_seconds", "negative sum of one-second squared queue counts by sensor"),
        "queue_total_squared_integral": ("vehicle_squared_seconds", "negative sum of one-second squared total queue counts"),
        "queue_mean": ("vehicles", "negative mean of one-second queue counts"),
    }.get(name, (None, None))
    if environment["kind"] == "single_cross" and name == "queue_sum":
        units, aggregation = "vehicles", "negative ending queue"
    if environment["kind"] == "single_cross" and name == "queue_squared":
        units, aggregation = "vehicles_squared", "negative sum of squared ending queues by approach"
    if interval:
        units = "scaled_objective"
        aggregation = "weighted one-second samples divided by scale times the exponential time constant"
    elif "reward_combination" in environment:
        units = "weighted_objective"
        aggregation = "sum of weighted catalogue scores on one decision window"
    return dict(name=name, decision_reward_units=units, decision_reward_aggregation=aggregation,
                episode_return_aggregation="undiscounted_sum_of_decision_rewards",
                interval_objective=interval["objective"] if interval else None,
                interval_scale=interval["scale"] if interval else None,
                first_sample_discount_exponent=0 if interval else None)


def _measurement(episodes, duration, decisions):
    return dict(episodes=episodes, simulated_s=episodes * duration if episodes is not None else None,
                decisions=episodes * decisions if episodes is not None and decisions is not None else None)


def _training(episodes, duration, cadence, per_episode, final, policy_count, traffic_count):
    # With action-dependent cadence or a custom collector, only the requested
    # completed-episode exposure is known in advance.
    planned_decisions = episodes * per_episode if per_episode is not None else None
    completed = final["completed_episodes"] if final else None
    partial = final["partial_episode_decisions"] if final else None
    simulated_s = completed * duration + partial * cadence if final else None
    return dict(
        learners=policy_count, requested_episodes_per_learner=episodes,
        requested_decisions_per_learner=planned_decisions, requested_simulated_s_per_learner=episodes * duration,
        completed_episodes_per_learner=completed, partial_episode_decisions_per_learner=partial,
        overshoot_episodes_per_learner=completed - episodes if final else None,
        overshoot_decisions_per_learner=final["decisions"] - planned_decisions if final else None,
        overshoot_simulated_s_per_learner=simulated_s - episodes * duration if final else None,
        decisions_per_learner=final["decisions"] if final else None, simulated_s_per_learner=simulated_s,
        total_simulated_s=simulated_s * policy_count if final else None,
        configured_traffic_seeds=traffic_count, shared_traffic_schedule_across_learners=policy_count > 1,
        distinct_requested_traffic_seeds_per_learner=min(episodes, traffic_count),
        repeated_requested_episodes_per_learner=max(0, episodes - traffic_count),
        distinct_completed_traffic_seeds_per_learner=min(completed, traffic_count) if final else None,
        repeated_completed_episodes_per_learner=max(0, completed - traffic_count) if final else None,
    )


def exposure(config):
    """Return a JSON-compatible scientific budget for a normalized experiment.

    For example, 10-second episodes with holds of 3 seconds take four decisions.
    With a seven-decision rollout, two requested episodes take two rollouts and
    finish with three completed episodes and a two-decision prefix (36 s total).

    Counts assume a fresh uninterrupted run, successful provider execution and
    the standard runner. Unknown quantities are None. Measurement budgets are
    simulated seconds and decisions, independent of wall time. Training calls
    refer to native learner train() invocations, not optimiser steps.
    """
    environment, algorithm, training = (config[key] for key in ("environment", "algorithm", "training"))
    kind, duration = environment["kind"], environment["duration_s"]
    interval = environment.get("interval_reward")
    name, params = algorithm["name"], algorithm["parameters"]
    episodes, policy_count = training["episodes"], len(training["policy_seeds"])
    validation_seeds = len(config["validation"]["traffic_seeds"])
    evaluation_seeds = len(config["evaluation"]["traffic_seeds"])
    warnings = []
    if kind == "single_cross":
        cadence = per_episode = None
        upper_bound = decision_bound(environment)
        warnings.append(("environment.scenario", "Timing depends on the requested signals in this junction. "
                         "The decision count is an upper limit. Use the measured count after the run."))
    else:
        # Both runner environment constructors default to 3 s. Reading the
        # corridor constant there would import the optional Gymnasium stack.
        cadence = environment.get("decision_s", 3)
        per_episode = upper_bound = _ceil_div(duration, cadence)

    rollout = None
    if name in _ON_POLICY:
        rollout = _positive_int(params.get("n_steps"))
    elif name in _OFF_POLICY:
        rollout = _positive_int(params.get("train_freq", 4))
    if rollout is None:
        warnings.append(("algorithm.name", "This method does not report how many decisions it collects before each update. "
                         "Checkpoint counts cannot be predicted. Measure them in a short run or choose another algorithm."))

    checkpoints = _checkpoints(episodes, training["checkpoint_every_episodes"], per_episode, rollout)
    count = checkpoints["count_per_learner"]
    final = checkpoints["boundaries"][-1] if count else None
    learned_evaluation = _measurement(policy_count * evaluation_seeds, duration, per_episode)
    fixed_baseline = _measurement(evaluation_seeds, duration, per_episode if kind == "junction" else None)
    queue_baseline = _measurement(evaluation_seeds, duration, per_episode)
    baselines = dict(fixed=fixed_baseline, queue=queue_baseline)
    evaluation = config["evaluation"]
    for name in evaluation.get("reference_controllers", {}):
        baselines[name] = _measurement(evaluation_seeds, duration, per_episode)
    fault = {}
    fault_episodes = 0
    if "detector_dropout" in evaluation:
        affected = dropout_reference_ids(evaluation)
        fault_episodes = (policy_count + len(affected)) * evaluation_seeds
        fault = dict(dropout=dict(learned=learned_evaluation, baselines={name: baselines[name] for name in affected},
                                  total=_measurement(fault_episodes, duration, per_episode)))
    # A free-running fixed corridor controller is not an RL decision stream.
    decision_counts = [item["decisions"] for item in (learned_evaluation, *baselines.values())]
    evaluation_total = _measurement((policy_count + len(baselines)) * evaluation_seeds + fault_episodes, duration, None)
    if all(value is not None for value in decision_counts):
        evaluation_total["decisions"] = sum(decision_counts) + fault_episodes * (per_episode or 0)

    learning = _learning(algorithm, final, rollout, warnings)
    train = _training(episodes, duration, cadence, per_episode, final, policy_count, len(training["traffic_seeds"]))
    if extra := train["overshoot_decisions_per_learner"]:
        warnings.append(("training.episodes",
                         f"The learner finishes its current group of decisions before stopping. This adds {extra} "
                         f"{'decision' if extra == 1 else 'decisions'} per learner. To stop on the episode limit, "
                         "choose a number of episodes that fits whole update groups or adjust the update interval."))
    if cadence and environment["reward"] in {"queue_pln", "delta_queue_pln"}:
        warnings.append(("environment.reward", "This reward divides the queue measurement by the length of the decision. "
                         "If you change the decision interval, compare traffic outcomes such as queue length instead of raw rewards."))
    if train["repeated_requested_episodes_per_learner"] or train["repeated_completed_episodes_per_learner"]:
        available = train["configured_traffic_seeds"]
        used = train["completed_episodes_per_learner"] or episodes
        fix = (f"Reduce Episodes per learner to {available:,} or fewer to avoid repeating a benchmark window."
               if environment["demand"] == TEMPE_DEMAND else
               f"For a different schedule in every episode, enter at least {used:,} distinct seeds in Training traffic "
               f"or reduce Episodes per learner to {available:,} or fewer.")
        warnings.append(("training.traffic_seeds",
                         f"Each learner runs {used:,} episodes with {available:,} training traffic "
                         f"{'seed' if available == 1 else 'seeds'}. The same arrival schedules repeat. {fix}"))
    final_validation_episodes = policy_count * validation_seeds
    return dict(
        basis="fresh_uninterrupted_run",
        episode=dict(horizon_s=duration, traffic_warmup_s=0, terminal_clearance_s=0,
                     cadence="fixed" if cadence else "action_dependent", decision_s=cadence,
                     decisions=per_episode, decision_upper_bound=upper_bound,
                     final_hold_s=duration - (per_episode - 1) * cadence if cadence else None),
        learning=learning, training=train, checkpoints=checkpoints,
        validation=dict(traffic_seeds=validation_seeds,
                        final=_measurement(final_validation_episodes, duration, per_episode),
                        retained_checkpoints=_measurement(count * final_validation_episodes if count else None,
                                                          duration, per_episode),
                        total_with_retained_checkpoints=_measurement((count + 1) * final_validation_episodes
                                                                     if count else None, duration, per_episode),
                        retained_checkpoints_include_final=True),
        evaluation=dict(traffic_seeds=evaluation_seeds, learned=learned_evaluation, baselines=baselines,
                        total=evaluation_total, selection="final_checkpoint", **fault),
        discount=_discount(algorithm, cadence, interval), reward=_reward(environment, interval),
        warnings=[message for _, message in warnings],
        warning_details=[dict(path=path, message=message) for path, message in warnings],
    )
