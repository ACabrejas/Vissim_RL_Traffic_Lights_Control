"""Replay verified junction states and change one stage request at a time."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from hashlib import sha256
from random import Random

from .reconstruction import (
    Comparison, Episode, Second, _TIMING, _action, _fork_time, _frame_id, _json, _open,
    _replay_prefix, _validate_source, compare_seconds,
)


@dataclass(frozen=True)
class Branch:
    id: str
    source_id: str
    decision_index: int
    start_s: int
    end_s: int
    start_state_sha256: str
    prefix_verified_seconds: int
    source_action: int
    action: int
    action_sequence: tuple[int, ...]
    source_seconds: tuple[Second, ...]
    reference_action_sequence: tuple[int, ...]
    reference_seconds: tuple[Second, ...]
    seconds: tuple[Second, ...]
    comparison: Comparison
    signal_differs_during_first_decision: bool
    clock_differs_during_first_decision: bool

    @property
    def reward_delta(self) -> float:
        """Branch reward minus matched reference reward over the same seconds."""
        return sum(actual.reward - original.reward for actual, original in zip(
            self.seconds, self.reference_seconds, strict=True,
        ))


def sample_decisions(
    source: Episode, *, count: int, seed: int, horizon_s: int, minimum_queue: int = 0,
    require_switch_opportunity: bool = False,
) -> tuple[int, ...]:
    """Sample decision boundaries with a complete matched horizon and sufficient queues."""
    _validate_source(source)
    for name, value, minimum in (
        ("count", count, 1), ("seed", seed, 0), ("horizon_s", horizon_s, 1),
        ("minimum_queue", minimum_queue, 0),
    ):
        if type(value) is not int or value < minimum:
            raise ValueError(f"{name} must be an integer of at least {minimum}.")
    if type(require_switch_opportunity) is not bool:
        raise ValueError("require_switch_opportunity must be a boolean.")
    eligible = [
        index for index, time_s in enumerate(source.decision_times_s[:-1])
        if time_s + horizon_s <= source.config.duration_s
        and sum(source.seconds[time_s].queues) >= minimum_queue
        and (not require_switch_opportunity or _can_switch_now(source.seconds[time_s]))
    ]
    if count > len(eligible):
        raise ValueError(f"Only {len(eligible)} decision boundaries meet the selection criteria.")
    return tuple(sorted(Random(seed).sample(eligible, count)))


def distinct_requests(source: Episode, decision_index: int) -> tuple[int, ...]:
    """Select one request per distinct clock and signal trace over the first hold."""
    from .junctions import JUNCTIONS
    from .stages import StageClock, stage_mask

    _validate_source(source)
    time_s = _fork_time(source, decision_index)
    clock = StageClock(len(JUNCTIONS[source.config.scenario].stages), _TIMING)
    clock.stage, clock.target_stage, clock.green_age_s, clock.clearance_left_s = source.seconds[time_s].clock
    seconds = source.decision_times_s[decision_index + 1] - time_s
    return tuple(i for i, admitted in enumerate(stage_mask(clock, seconds)) if admitted)


def _can_switch_now(frame):
    _, _, green_age_s, clearance_left_s = frame.clock
    return clearance_left_s == 0 and green_age_s >= _TIMING.minimum_green_s


def _continue(source, index, action, start_s, end_s, policy):
    with _open(source.config) as env:
        action = _action(action, env)
        _replay_prefix(env, source, index)
        continuation = []
        for i in range(index, len(source.actions)):
            if env.time == end_s:
                break
            if i == index:
                request = action
            elif policy is None:
                request = source.actions[i]
            else:
                request = _action(policy(env.frames[-1].observation), env)
            continuation.append(request)
            boundary = source.decision_times_s[i + 1]
            if boundary <= end_s:
                env.step(request)
            else:
                for _ in range(end_s - env.time):
                    env._second(request)
        return action, tuple(continuation), tuple(env.frames[start_s + 1:])


def _branch_identity(source_id, index, start_s, end_s, actions, reference_actions, frames, reference):
    return sha256(_json((
        source_id, index, start_s, end_s, actions, reference_actions,
        tuple(_frame_id(frame) for frame in frames), tuple(_frame_id(frame) for frame in reference),
    ))).hexdigest()


def _branch(source, index, action, start_s, end_s, policy, reference_actions, reference):
    action, continuation, frames = _continue(source, index, action, start_s, end_s, policy)
    comparison = compare_seconds(reference, frames)
    boundary = source.decision_times_s[index + 1]
    first_decision = [(expected, actual) for expected, actual in zip(reference, frames, strict=True)
                      if expected.time_s <= boundary]
    fingerprint = _frame_id(source.seconds[start_s])
    identity = _branch_identity(
        source.id, index, start_s, end_s, continuation, reference_actions, frames, reference,
    )
    return Branch(
        identity, source.id, index, start_s, end_s, fingerprint, start_s,
        source.actions[index], action, continuation, source.seconds[start_s + 1:end_s + 1],
        reference_actions, reference, frames, comparison,
        any(expected.signal != actual.signal for expected, actual in first_decision),
        any(expected.clock != actual.clock for expected, actual in first_decision),
    )


def run_counterfactual(
    source: Episode, decision_index: int, action: int, *, horizon_s: int,
    continuation_policy: Callable[[tuple[float, ...]], int] | None = None,
) -> Branch:
    """Apply a legal request once, then follow a matched continuation."""
    return compare_requests(
        source, decision_index, (action,), horizon_s=horizon_s, continuation_policy=continuation_policy,
    )[0]


def compare_requests(
    source: Episode, decision_index: int, actions: Iterable[int], *, horizon_s: int,
    continuation_policy: Callable[[tuple[float, ...]], int] | None = None,
) -> tuple[Branch, ...]:
    """Compare a selected subset of requests from the same verified source state."""
    _validate_source(source)
    start_s = _fork_time(source, decision_index)
    if type(horizon_s) is not int or not 1 <= horizon_s <= source.config.duration_s - start_s:
        raise ValueError("Choose a positive horizon within the source episode.")
    requests = tuple(actions)
    if not requests:
        raise ValueError("Provide at least one stage request.")
    if continuation_policy is not None and not callable(continuation_policy):
        raise TypeError("Provide a callable deterministic continuation policy.")
    end_s = start_s + horizon_s
    if continuation_policy is None:
        last = next(i for i, time_s in enumerate(source.decision_times_s) if time_s >= end_s)
        reference_actions = source.actions[decision_index:last]
        reference = source.seconds[start_s + 1:end_s + 1]
    else:
        _, reference_actions, reference = _continue(
            source, decision_index, source.actions[decision_index], start_s, end_s, continuation_policy,
        )
    return tuple(_branch(
        source, decision_index, request, start_s, end_s, continuation_policy, reference_actions, reference,
    ) for request in requests)


def equivalent_requests(branches: Iterable[Branch]) -> tuple[tuple[int, ...], ...]:
    """Group requests with identical measured continuations at one fork and horizon."""
    branches = tuple(branches)
    if not branches:
        return ()
    start = branches[0]
    groups = {}
    for branch in branches:
        if (branch.source_id, branch.decision_index, branch.end_s) != (
            start.source_id, start.decision_index, start.end_s,
        ):
            raise ValueError("Compare requests from the same source, decision, and horizon.")
        groups.setdefault(tuple(_frame_id(frame) for frame in branch.seconds), []).append(branch.action)
    return tuple(tuple(actions) for actions in groups.values())


def write_branch(writer, source: Episode, branch: Branch) -> bool:
    """Export the counterfactual continuation as a lineage-linked dataset episode."""
    _validate_source(source)
    start_s = _fork_time(source, branch.decision_index)
    if (branch.source_id != source.id or branch.start_s != start_s
            or branch.start_state_sha256 != _frame_id(source.seconds[start_s])):
        raise ValueError("The branch does not belong to this recorded source state.")
    if branch.id != _branch_identity(
        branch.source_id, branch.decision_index, branch.start_s, branch.end_s,
        branch.action_sequence, branch.reference_action_sequence, branch.seconds, branch.reference_seconds,
    ) or branch.action != branch.action_sequence[0]:
        raise ValueError("The branch does not match its recorded identity.")

    rows = _rows(source, branch.decision_index, branch.end_s, branch.action_sequence, branch.seconds)
    return writer.write_episode(
        branch.id, rows, seed=source.config.seed, family=source.id, parent=source.id,
        branch={"decision_index": branch.decision_index, "start_s": start_s, "end_s": branch.end_s,
                "start_state_sha256": branch.start_state_sha256, "action": branch.action},
    )


def write_source(writer, source: Episode) -> bool:
    """Store the reference under the same split key as its alternatives."""
    _validate_source(source)
    rows = _rows(source, 0, source.config.duration_s, source.actions, source.seconds[1:])
    return writer.write_episode(source.id, rows, seed=source.config.seed, family=source.id)


def _rows(source, index_start, end, actions, frames):
    start_s = source.decision_times_s[index_start]
    rows = []
    initial = source.seconds[start_s]
    for index, action in enumerate(actions, start=index_start):
        end_s = min(source.decision_times_s[index + 1], end)
        seconds = frames[initial.time_s - start_s:end_s - start_s]
        final = seconds[-1]
        executed = []
        for frame in seconds:
            state = [frame.signal]
            if executed and executed[-1][1] == state:
                executed[-1][0] += 1
            else:
                executed.append([1, state])
        terminated = end_s == source.config.duration_s
        counts = [frame.queues for frame in seconds]
        rows.append({
            "measurements": {
                "version": 1, "queues": final.queues, "previous_queues": initial.queues,
                "duration_seconds": len(seconds), "queue_seconds": sum(map(sum, counts)),
                "queue_squared_seconds": sum(q*q for row in counts for q in row),
                "queue_total_squared_seconds": sum(sum(row)**2 for row in counts),
                "empty_seconds": sum(row.count(0) for row in counts),
            },
            "time_s": initial.time_s, "duration_s": len(seconds), "action": action,
            "observation": initial.observation, "next_observation": final.observation,
            "executed": executed, "reward": sum(frame.reward for frame in seconds),
            "terminated": terminated, "truncated": end_s == end and not terminated,
            "traffic": dict(zip(
                ("queue_vehicle_seconds", "teleports", "colliding_vehicles"),
                (end - begin for begin, end in zip(initial.history, final.history, strict=True)),
                strict=True,
            )),
            "signal_constraints": dict(zip(
                ("stage", "target_stage", "green_age_s", "clearance_left_s"), initial.clock,
                strict=True,
            )),
        })
        initial = final
    return rows


def branch_recording(directory, dataset, episode_id, decision_index, *, horizon_s,
                     requests=None, byte_limit=1_000_000_000):
    """Check a saved trajectory, then export a source and matched alternatives."""
    from pathlib import Path
    from .dataset import Dataset, DatasetWriter
    from .reconstruction import qualify_recording, save_recipe

    source = qualify_recording(dataset, episode_id)
    if requests is None:
        requests = distinct_requests(source, decision_index)
    _fork_time(source, decision_index)
    control = source.actions[decision_index]
    requests = tuple(dict.fromkeys(requests))
    if not requests:
        raise ValueError("Provide a nonempty subset of requests")
    matched = compare_requests(source, decision_index, dict.fromkeys((control, *requests)), horizon_s=horizon_s)
    if not matched[0].comparison.equal:
        raise RuntimeError("Source request did not reproduce the reference")
    branches = [branch for branch in matched if branch.action in requests]
    writer = DatasetWriter(directory, dict(
        scenario=source.config.scenario, simulator=source.simulator, duration=source.config.duration_s,
        decision_s=source.config.decision_s, controller="replay", reward="queue_integral",
        recorded_episode=episode_id, source_id=source.id, continuation="recorded_requests",
        network_sha256=source.network_sha256, routes_sha256=source.routes_sha256,
    ), byte_limit=byte_limit)
    save_recipe(source, Path(directory) / "source.json")
    write_source(writer, source)
    for branch in branches:
        write_branch(writer, source, branch)
    return dict(source_id=source.id, source_request=control, start_s=matched[0].start_s,
                decision_index=decision_index, horizon_s=horizon_s,
                equivalent_requests=equivalent_requests(branches),
                reward_deltas={b.action: b.reward_delta for b in branches},
                dataset=Dataset(directory).validate())
