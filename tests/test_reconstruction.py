from dataclasses import replace
from importlib.util import find_spec
import json
import os
from random import Random
import subprocess
import sys

import pytest

pytest.importorskip("gymnasium")

from junctionrl.counterfactual import (
    compare_requests, equivalent_requests, run_counterfactual, sample_decisions, write_branch, write_source,
)
from junctionrl.dataset import Dataset, DatasetWriter
from junctionrl.reconstruction import ReplayConfig, check_reconstruction, compare_seconds, record_episode, save_recipe


pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("RL_TSC_BACKEND", "libsumo") != "libsumo"
    or find_spec("libsumo") is None,
    reason="Recorded reconstruction is supported on Windows libsumo.",
)


@pytest.fixture(scope="module")
def fixed_episode():
    return record_episode(ReplayConfig(7, 91), "fixed")


def test_native_restore_diagnostics_and_exact_replay(fixed_episode):
    replay, default, precise, full = check_reconstruction(fixed_episode, 15)
    assert replay.checkpoint.equal and replay.continuation.equal
    assert replay.continuation.seconds_compared == 46
    assert default.checkpoint.max_position_error_m > 0
    assert precise.checkpoint.max_position_error_m < default.checkpoint.max_position_error_m
    assert "reward" in default.continuation.mismatch_seconds
    assert "vehicles" in precise.continuation.mismatch_seconds
    assert "time_loss_s" in full.continuation.vehicle_field_mismatch_seconds
    assert full.departed_after_checkpoint == replay.departed_after_checkpoint
    assert full.extra_departures == 0
    assert all(result.checkpoint_bytes > 0 and result.restore_wall_s >= 0
               for result in (replay, default, precise, full))


def test_random_policy_replay_through_congested_lane_changes():
    rng = Random(49)
    episode = record_episode(ReplayConfig(733, 112), lambda _: rng.randrange(8))
    repeated = record_episode(episode.config, episode.actions)
    assert repeated == episode
    assert any(frame.pending for frame in episode.seconds)
    lane_changes = [
        (previous, vehicle)
        for first, second in zip(episode.seconds[:-1], episode.seconds[1:], strict=True)
        for previous in first.vehicles for vehicle in second.vehicles
        if vehicle.id == previous.id and vehicle.road == previous.road and vehicle.lane != previous.lane
    ]
    assert lane_changes


def test_branch_preserves_source_and_compares_exact_simulated_horizon(fixed_episode):
    before = fixed_episode
    reference, alternative = compare_requests(before, 18, (before.actions[18], 4), horizon_s=29)
    assert reference.comparison.equal
    assert reference.reward_delta == 0
    assert reference.id != alternative.id
    assert alternative.source_id == before.id
    assert alternative.start_s == 54 and alternative.end_s == 83
    assert alternative.prefix_verified_seconds == 54
    assert alternative.start_state_sha256 == reference.start_state_sha256
    assert tuple(frame.time_s for frame in alternative.seconds) == tuple(range(55, 84))
    assert alternative.source_seconds == before.seconds[55:84]
    assert alternative.action_sequence[1:] == before.actions[19:28]
    assert alternative.clock_differs_during_first_decision
    assert not alternative.signal_differs_during_first_decision
    assert alternative.reward_delta != 0
    assert fixed_episode == record_episode(before.config, before.actions)


def test_equivalence_selection_and_tamper_rejection(fixed_episode):
    equivalent = compare_requests(fixed_episode, 11, (0, 1, 2), horizon_s=29)
    assert equivalent_requests(equivalent) == ((0, 1, 2),)
    chosen = sample_decisions(
        fixed_episode, count=2, seed=313, horizon_s=29, minimum_queue=5,
        require_switch_opportunity=True,
    )
    assert chosen == tuple(sorted(set(chosen)))
    for index in chosen:
        state = fixed_episode.seconds[fixed_episode.decision_times_s[index]]
        assert sum(state.queues) >= 5
        assert state.clock[2] >= 6 and state.clock[3] == 0

    with pytest.raises(ValueError, match="identity"):
        run_counterfactual(replace(fixed_episode, routes_sha256="edited"), 11, 0, horizon_s=29)
    with pytest.raises(ValueError, match="stage request"):
        run_counterfactual(fixed_episode, 11, True, horizon_s=29)
    with pytest.raises(ValueError, match="horizon"):
        run_counterfactual(fixed_episode, 30, 0, horizon_s=2)
    with pytest.raises(ValueError, match="same absolute"):
        compare_seconds(fixed_episode.seconds[:2], fixed_episode.seconds[1:3])


def test_frozen_policy_and_dataset_lineage(fixed_episode, tmp_path):
    baseline, alternative = compare_requests(
        fixed_episode, 18, (3, 4), horizon_s=29, continuation_policy=lambda _: 5,
    )
    assert baseline.comparison.equal
    assert baseline.action_sequence == (3,) + (5,) * 9
    assert alternative.reference_action_sequence == baseline.action_sequence
    assert baseline.seconds == alternative.reference_seconds
    assert alternative.source_seconds != alternative.reference_seconds
    assert alternative.start_s == 54 and alternative.end_s == 83

    writer = DatasetWriter(tmp_path, {"scenario": "protected_cross"})
    assert write_branch(writer, fixed_episode, alternative)
    assert not write_branch(writer, fixed_episode, alternative)
    assert write_branch(writer, fixed_episode, baseline)
    assert write_source(writer, fixed_episode)
    dataset = Dataset(tmp_path)
    assert dataset.validate()["simulated_seconds"] == 58 + fixed_episode.config.duration_s
    by_id = {meta["episode_id"]: (meta, rows) for meta, rows in dataset.episodes()}
    header, rows = by_id[alternative.id]
    assert all(meta["family"] == fixed_episode.id for meta, _ in by_id.values())
    assert header["parent"] == fixed_episode.id
    assert header["branch"]["start_state_sha256"] == alternative.start_state_sha256
    assert rows[0]["time_s"] == 54 and rows[0]["action"] == 4
    assert rows[-1]["time_s"] + rows[-1]["duration_s"] == 83
    assert rows[-1]["truncated"] and not rows[-1]["terminated"]
    assert all(sum(interval[0] for interval in row["executed"]) == row["duration_s"] for row in rows)
    assert sum(row["reward"] for row in rows) == sum(frame.reward for frame in alternative.seconds)
    with pytest.raises(ValueError, match="identity"):
        write_branch(writer, fixed_episode, replace(alternative, action=3))


def test_recipe_recreates_source_and_fork_in_new_process(fixed_episode, tmp_path):
    recipe = tmp_path / "source.json"
    save_recipe(fixed_episode, recipe)
    code = (
        "import json, sys; "
        "from junctionrl.reconstruction import load_recipe; "
        "from junctionrl.counterfactual import run_counterfactual; "
        "source = load_recipe(sys.argv[1]); "
        "branch = run_counterfactual(source, 18, 4, horizon_s=29); "
        "print(json.dumps([source.id, branch.id, branch.reward_delta]))"
    )
    expected = run_counterfactual(fixed_episode, 18, 4, horizon_s=29)
    result = subprocess.run(
        [sys.executable, "-c", code, str(recipe)], capture_output=True, text=True, check=True, timeout=30,
    )
    assert json.loads(result.stdout) == [fixed_episode.id, expected.id, expected.reward_delta]


def test_compact_recipe_roundtrip_and_shared_family(tmp_path):
    import json
    from junctionrl.reconstruction import load_recipe, save_recipe
    from junctionrl.counterfactual import write_source

    path = tmp_path / "recipe.json"
    original = record_episode(ReplayConfig(seed=703, duration_s=61), "fixed")
    save_recipe(original, path)
    source = load_recipe(path)
    assert source == original
    writer = DatasetWriter(tmp_path / "data", {"scenario": "protected_cross"})
    write_source(writer, source)
    write_branch(writer, source, run_counterfactual(source, 4, 3, horizon_s=7))
    family = list(Dataset(tmp_path / "data").episodes())
    assert len(family) == 2 and {m["family"] for m, rows in family} == {source.id}
    assert all(r["reward"] == -r["measurements"]["queue_seconds"] for _, rows in family for r in rows)
    recipe = json.loads(path.read_text())
    recipe["actions"][3] = (recipe["actions"][3] + 1) % 8
    path.write_text(json.dumps(recipe))
    with pytest.raises(ValueError, match="differs"):
        load_recipe(path)


@pytest.mark.parametrize("name, count", [("urban_t", 3), ("arterial_cross", 4), ("protected_cross", 8),
                                         ("skewed_arterial", 10), ("five_leg", 12)])
def test_generated_junction_qualification(tmp_path, name, count):
    from junctionrl.counterfactual import distinct_requests
    from junctionrl.reconstruction import load_recipe, replay_capabilities

    assert name in replay_capabilities()["scenarios"]
    source = record_episode(ReplayConfig(7, 55, scenario=name, decision_s=9), "queue")
    assert distinct_requests(source, 0) == tuple(range(count))
    assert source.decision_times_s[-2:] == (54, 55)
    save_recipe(source, tmp_path / "recipe.json")
    restored = load_recipe(tmp_path / "recipe.json")
    assert source == restored
    control = run_counterfactual(source, 2, source.actions[2], horizon_s=17)
    assert control.comparison.equal


def test_recorded_episode_qualification(tmp_path):
    from junctionrl.collection import collect
    from junctionrl.reconstruction import qualify_recording

    collect(tmp_path / "source", scenario="urban_t", duration=45, seed=12, profile="diagnostic")
    data = Dataset(tmp_path / "source")
    episode = qualify_recording(data, "urban_t:12")
    assert len(episode.actions) == 15
    head, rows = next(data.episodes())
    rows[2]["reward"] -= 1
    writer = DatasetWriter(tmp_path / "changed", data.metadata)
    writer.write_episode(head["episode_id"], rows, seed=head["seed"])
    with pytest.raises(ValueError, match="decision 2"):
        qualify_recording(tmp_path / "changed", "urban_t:12")
    data.metadata["pedestrians"] = 100
    with pytest.raises(ValueError, match="cars only"):
        qualify_recording(data, "urban_t:12")
