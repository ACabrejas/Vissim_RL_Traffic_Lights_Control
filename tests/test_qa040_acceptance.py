"""Read-only acceptance for completed artifacts. Explicit paths opt into large artifacts."""
from hashlib import sha256
import json
import os
from pathlib import Path
from zipfile import ZipFile

import pytest

from junctionrl.dataset import Dataset
from junctionrl.experiments.receipts import verify_report


# The versioned protocol retains these baseline scientific values. Additional
# accounting and signal diagnostics are checked separately from legacy parity.
_ADDITIVE = {
    "not_inserted", "inserted_without_arrival", "scheduled_without_arrival",
    "admission_fraction", "completion_fraction", "inserted_departure_delay_vehicle_seconds",
    "pending_departure_delay_vehicle_seconds", "accrued_system_time_vehicle_seconds",
    "accrued_system_time_per_scheduled_vehicle_seconds", "recorded_removals",
    "traffic_accounting", "signal_execution", "recorded_removals_without_arrival", "signal_service",
}


def _legacy(value):
    if isinstance(value, dict):
        return {key: _legacy(item) for key, item in value.items() if key not in _ADDITIVE}
    if isinstance(value, (list, tuple)):
        return [_legacy(item) for item in value]
    return value

def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _scheduled_row(row):
    scheduled, inserted, arrived = (row[key] for key in ("scheduled", "inserted", "arrived"))
    assert all(type(value) is int for value in (scheduled, inserted, arrived))
    assert 0 <= arrived <= inserted <= scheduled
    assert len(row["routes_sha256"]) == 64
    counts = row.get("traffic_accounting", row)
    for key, expected in {
        "not_inserted": scheduled - inserted,
        "inserted_without_arrival": inserted - arrived,
        "scheduled_without_arrival": scheduled - arrived,
    }.items():
        if key in counts:
            assert counts[key] == expected
    if "signal_service" in row:
        signal = row["signal_service"]
        seconds = signal["observed_seconds"]
        assert sum(signal["seconds_by_phase"].values()) == seconds
        assert all(0 <= count <= seconds for count in signal["green_seconds_by_link"])
        assert 0 <= signal["single_immediately_feasible_decisions"] <= signal["decisions"]


def _snapshot(run, *, realistic=False):
    verify_report(run)
    config = _read(run / "manifest.json")["config"]
    environment, training = config["environment"], config["training"]
    if realistic:
        assert (environment["scenario"], environment["duration_s"], environment["decision_s"]) == (
            "five_leg", 3600, 6)
        assert (config["algorithm"]["name"], config["algorithm"]["device"]) == ("ppo", "cpu")
        assert (config["algorithm"]["parameters"]["n_steps"],
                config["algorithm"]["parameters"]["batch_size"]) == (6, 32)
        assert training["episodes"] == 200 and len(training["policy_seeds"]) == 1
        assert training["checkpoint_every_episodes"] == 5
        assert training["recording"]["profile"] == "research"
        assert training["recording"]["every_episodes"] == 1
    expected_scores, final_ids, states, recordings, model_entries = {}, {}, {}, {}, {}
    for seed in training["policy_seeds"]:
        policy = run / "policies" / str(seed)
        index = _read(policy / "latest.json")
        assert index["history"] and index["history"][-1] == index["checkpoint"]
        assert len(set(index["history"])) == len(index["history"])
        final_ids[str(seed)] = index["checkpoint"]
        states[seed] = []
        model_entries[seed] = []
        for checkpoint_id in index["history"]:
            assert checkpoint_id == Path(checkpoint_id).name
            checkpoint = policy / "checkpoints" / checkpoint_id
            assert checkpoint.resolve().parent == (policy / "checkpoints").resolve()
            state = _read(checkpoint / "state.json")
            count, decisions = state["completed_episodes"], state["decisions"]
            for traffic in config["validation"]["traffic_seeds"]:
                expected_scores[seed, checkpoint_id, traffic] = (count, decisions)
            states[seed].append({key: state[key] for key in
                                 ("completed_episodes", "decisions", "optimizer_updates", "episodes")})
            with ZipFile(checkpoint / "model.zip") as model:
                model_entries[seed].append(sha256(model.read("policy.pth")).hexdigest())
        final = states[seed][-1]
        assert final["completed_episodes"] >= training["episodes"]
        if realistic:
            assert final["completed_episodes"] == 200 and final["decisions"] == 120000
        if training.get("recording"):
            records = list(Dataset(policy / "experience").episodes())
            interval = training["recording"]["every_episodes"]
            assert len(records) == final["completed_episodes"] // interval
            recordings[seed] = records

    scores = _read(run / "checkpoint-validation.json")
    assert scores["phase"] == "validation" and scores["checkpoints"] == final_ids
    score_rows = {}
    for row in scores["pairs"]:
        seed, checkpoint, traffic = (row[key] for key in ("policy_seed", "checkpoint", "traffic_seed"))
        identity = seed, checkpoint, traffic
        assert identity in expected_scores, identity
        assert (row["completed_episodes"], row["decisions"]) == expected_scores.pop(identity)
        _scheduled_row(row["metrics"])
        score_rows[identity] = row["metrics"]
    assert not expected_scores, expected_scores

    phases = {}
    for phase in ("validation", "evaluation"):
        document = _read(run / f"{phase}.json")
        assert document["phase"] == phase and document["checkpoints"] == final_ids
        assert [row["traffic_seed"] for row in document["pairs"]] == config[phase]["traffic_seeds"]
        for row in document["pairs"]:
            assert set(row["policies"]) == set(final_ids)
            for seed, metric in row["policies"].items():
                _scheduled_row(metric)
                if phase == "validation":
                    assert metric == score_rows[int(seed), final_ids[seed], row["traffic_seed"]]
            for metric in row["baselines"].values():
                _scheduled_row(metric)
        phases[phase] = document["pairs"]

    # Resolve random checkpoint IDs to positions before comparing reruns.
    scores_by_position = {}
    for seed in training["policy_seeds"]:
        history = _read(run / "policies" / str(seed) / "latest.json")["history"]
        for position, checkpoint in enumerate(history):
            for traffic in config["validation"]["traffic_seeds"]:
                scores_by_position[seed, position, traffic] = score_rows[seed, checkpoint, traffic]
    return dict(config=config, states=states, recordings=recordings, scores=scores_by_position,
                measured=phases, policy_members=model_entries)


def test_acceptance_reader_on_historical_linux_artifact():
    archive = _opt_in("JRL_QA_HISTORICAL_LINUX_RUN")
    assert _snapshot(archive)["states"][15][-1]["decisions"] == 32


def _opt_in(name):
    value = os.environ.get(name)
    if not value:
        pytest.skip(f"Set {name} to a completed disposable run directory")
    return Path(value).resolve(strict=True)


def test_completed_candidate_five_leg_200():
    _snapshot(_opt_in("JRL_QA_FIVE_LEG_RUN"), realistic=True)


def test_completed_matched_serial_or_parallel_artifacts():
    baseline = _snapshot(_opt_in("JRL_QA_PARITY_BASELINE"))
    candidate = _snapshot(_opt_in("JRL_QA_PARITY_CANDIDATE"))
    for field, expected in baseline.items():
        assert _legacy(candidate[field]) == _legacy(expected), f"Parity mismatch in {field}"



def test_completed_multi_seed_comparison():
    left = _snapshot(_opt_in("JRL_QA_MULTI_LEFT"))
    right = _snapshot(_opt_in("JRL_QA_MULTI_RIGHT"))
    assert left["config"]["environment"]["reward"] == "queue_pln"
    assert right["config"]["environment"]["reward"] == "queue_integral"
    expected = dict(left["config"], environment=dict(left["config"]["environment"], reward="queue_integral"))
    assert expected == right["config"]
    seeds = left["config"]["training"]["policy_seeds"]
    assert len(set(seeds)) >= 2 and seeds == right["config"]["training"]["policy_seeds"]
    for first, second in zip(left["measured"]["evaluation"], right["measured"]["evaluation"], strict=True):
        assert first["traffic_seed"] == second["traffic_seed"]
        assert set(first["baselines"]) == set(second["baselines"]) == {"fixed", "queue"}
        assert first["baselines"] == second["baselines"]
        for seed in map(str, seeds):
            a, b = first["policies"][seed], second["policies"][seed]
            assert (a["scheduled"], a["routes_sha256"]) == (b["scheduled"], b["routes_sha256"])
