from pathlib import Path
import runpy
from collections import Counter

import pytest

from junctionrl.dataset import Dataset, DatasetWriter
from junctionrl.offline import OfflineData, project_observation, signal_seconds
from junctionrl.reward_catalog import RewardMeasurements


def _rows(offset=0, *, measured=True, action=0):
    first, second, third = ([value + offset, 0, 0, 0, 0, 1 - value / 3] for value in range(3))
    rows = [
        dict(time_s=0, duration_s=2, observation=first, next_observation=second,
             action=action, executed=[], reward=1, terminated=False, truncated=False),
        dict(time_s=2, duration_s=1, observation=second, next_observation=third,
             action=action, executed=[], reward=2, terminated=False, truncated=True),
    ]
    if measured:
        for row in rows:
            measurement = RewardMeasurements(row["duration_s"], tuple(row["next_observation"][:4]),
                                             previous_queues=tuple(row["observation"][:4]))
            row["measurements"] = measurement.to_dict()
    return rows


@pytest.fixture
def data(tmp_path):
    sources = []
    for name, demand in (("low", "light"), ("high", "heavy")):
        path = tmp_path / name
        metadata = {"scenario": "short_blocks", "demand": demand, "controller": "fixed"}
        writer = DatasetWriter(path, metadata)
        writer.write_episode(f"{name}:one", _rows(), seed=1, family=f"{name}:family-one")
        writer.write_episode(f"{name}:two", _rows(2, action=1), seed=2, family=f"{name}:family-two")
        writer.write_episode(f"{name}:branch", _rows(2, action=1), seed=1,
                             family=f"{name}:family-one", parent=f"{name}:one", branch="switch")
        sources.append(path)
    return OfflineData(sources)


def test_filters_project_relabel_and_batch_without_mutating_saved_data(data):
    subset = OfflineData(data.datasets, where={"demand": "light"})
    episodes = tuple(subset.episodes())
    assert len(episodes) == 3
    original = [row for ep in episodes for row in ep.rows]
    batches = tuple(subset.batches(4, reward="delta_queue", projection="queue_presence"))
    assert [len(batch) for batch in batches] == [4, 2]
    rows = tuple(row for batch in batches for row in batch)
    assert all(row["reward"] == -1 for row in rows)
    assert rows[0]["next_observation"] == (1, 0, 0, 0)
    assert tuple(row["time_s"] for row in rows) == (0, 2, 0, 2, 0, 2)
    assert list(subset.transitions()) == original
    assert len(OfflineData([*data.datasets, *data.datasets]).datasets) == 2


def test_missing_fields_are_reported_across_sources(tmp_path, data):
    bare = tmp_path / "minimal"
    writer = DatasetWriter(bare, {"scenario": "short_blocks"})
    writer.write_episode("unmeasured", _rows(measured=False), seed=11)
    assert "delta_queue" in data.available_rewards()
    assert "total_delay" not in data.available_rewards()
    combined = OfflineData([*data.datasets, Dataset(bare)])
    assert combined.reward_availability()["time_lost"]["missing"] == {
        "time_loss_seconds": 12, "measurements": 2,
    }
    assert combined.available_rewards() == ()
    with pytest.raises(ValueError, match="episode 'unmeasured'.*needs measurements"):
        list(combined.transitions(reward="queue_sum"))
    with pytest.raises(ValueError, match="needs time_loss_seconds"):
        list(data.transitions(reward="time_lost"))


def test_projection_corridor_and_unknown_layout():
    values = tuple(range(25))
    assert project_observation(values, "queues_stage", scenario="pair") == (
        0, 1, 2, 3, 12, 13, 14, 15, 8, 20,
    )
    with pytest.raises(ValueError, match="recognized observation layout"):
        project_observation(values, "queues", scenario="unknown")


def test_split_stratifies_without_separating_related_episodes(data):
    split = data.split(seed=13, held_out=0.5)
    assert split == OfflineData(reversed(data.datasets)).split(seed=13, held_out=0.5)
    assert split.train.isdisjoint(split.held_out)
    assert len(split.train) == len(split.held_out) == 2
    for side in (split.train, split.held_out):
        coverage = data.coverage(families=side)
        assert {entry["condition"]["demand"] for entry in coverage} == {"light", "heavy"}
        assert all(entry["families"] == 1 for entry in coverage)
    assert sum(entry["branches"] for entry in data.coverage()) == 2
    for entry in data.coverage():
        assert entry["transitions"] == 6
        assert entry["simulated_seconds"] == 9
        assert entry["requested_actions"] == {"0": 2, "1": 4}


def test_sample_does_not_repeat_row_positions_and_reproduces(data):
    sample = data.sample(8, seed=2)
    assert sample == data.sample(8, seed=2)
    assert sample != data.sample(8, seed=3)
    with pytest.raises(ValueError, match="Only 12 decisions"):
        data.sample(13, seed=2)


def test_bounded_observed_return_example(tmp_path):
    interval = dict(objective="queue", scale=1, discount_s=30)
    paths = []
    for index, kind in enumerate(("branch", "truncated", "partial", "complete", "scaled")):
        path = tmp_path / str(index)
        paths.append(path)
        writer = DatasetWriter(path, dict(reward="interval/queue", interval_reward={
            **interval, "scale": 2 if kind == "scaled" else 1,
        }))
        rows = _rows()
        if kind != "truncated":
            rows[-1].update(terminated=True, truncated=False)
        if kind == "partial":
            rows = rows[1:]
        if kind == "branch":
            writer.write_episode(kind, rows, seed=index, parent="complete", family="complete", branch="switch")
        else:
            writer.write_episode(kind, rows, seed=index)
    data = OfflineData(paths)
    example = Path(__file__).resolve().parents[1] / "examples" / "offline.py"
    observed_values = runpy.run_path(str(example))["observed_values"]
    result = observed_values(data, max_episodes=1, gamma_per_second=0.5)
    assert len(result) == 1
    assert result[0]["samples"] == 1
    assert result[0]["observed_mean_return"] == 1 + (0.5 ** 2) * 2
    assert result[0]["context"]["interval_reward"] == interval
    assert observed_values(OfflineData(paths[:3])) == []
    groups = observed_values(data)
    assert sorted(group["context"]["interval_reward"]["scale"] for group in groups) == [1, 2]
    assert sum(group["samples"] for group in groups) == 2


def test_available_measurements_can_still_need_reward_parameters(tmp_path):
    writer = DatasetWriter(tmp_path, {"scenario": "short_blocks"})
    rows = _rows()
    for row in rows:
        row["measurements"].update(vehicle_count=1, normalized_speed_sum=0.5,
                                   pedestrian_wait_seconds=2, pedestrian_queues=[1])
    writer.write_episode("mixed", rows, seed=1)
    data = OfflineData([tmp_path])
    reward = "modal_average_speed_wait"
    assert reward in data.available_rewards()
    status = data.reward_availability()
    assert status[reward]["required_parameters"] == ["max_wait_seconds"]
    assert status["modal_average_speed_occupancy"]["required_parameters"] == ["max_pedestrians"]
    with pytest.raises(ValueError, match="max_wait_seconds"):
        list(data.transitions(reward=reward))
    scored = data.transitions(reward=reward, parameters={"max_wait_seconds": 4})
    assert [row["reward"] for row in scored] == [1.0, 1.0]


def test_split_connects_branches_and_duplicate_seeds_across_sources(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    writer = DatasetWriter(first, {"scenario": "short_blocks", "demand": "low"})
    writer.write_episode("root", _rows(), seed=42, family="root")
    writer.write_episode("branch", _rows(), seed=43, family="root", parent="root", branch="switch")
    writer = DatasetWriter(second, {"scenario": "short_blocks", "demand": "heavy"})
    writer.write_episode("another-controller", _rows(), seed=43, family="another-family")
    writer.write_episode("independent", _rows(), seed=44, family="independent")
    data = OfflineData([first, second])
    split = data.split(seed=14, held_out=0.5)
    assert {split.train, split.held_out} == {
        frozenset({"root", "another-family"}), frozenset({"independent"}),
    }
    train_seeds = {ep.header["seed"] for ep in data.episodes(families=split.train)}
    held_out_seeds = {ep.header["seed"] for ep in data.episodes(families=split.held_out)}
    assert train_seeds.isdisjoint(held_out_seeds)


def test_example_collects_scores_and_reconstructs(tmp_path):
    pytest.importorskip("sumo")
    pytest.importorskip("gymnasium")
    example = Path(__file__).resolve().parents[1] / "examples" / "offline.py"
    collect_example = runpy.run_path(str(example))["collect_example"]
    directory = tmp_path / "short-research"
    report = collect_example(directory)
    assert report["collected"]["episodes"] == 2
    assert report["collected"]["simulated_seconds"] == 60
    assert report["coverage"][0]["episodes"] == 2
    timeline = report["signal_timeline"]
    assert [time for time, _ in timeline] == list(range(30))
    assert all(signals and all(signals) for _, signals in timeline)
    data = OfflineData([directory])
    episode = next(data.episodes())
    assert timeline == tuple(signal_seconds(episode))
    assert report["queue_mean_rewards"] == [
        -row["measurements"]["queue_seconds"] / row["duration_s"] for row in episode.rows
    ]


def test_three_way_split_and_rebalanced_sample(tmp_path):
    sources = []
    for demand, amount, action in (("light", 8, 0), ("peak", 2, 1)):
        directory = tmp_path / demand
        writer = DatasetWriter(directory, {"scenario": "short_blocks", "demand": demand})
        for index in range(amount):
            family = f"{demand}:{index}"
            writer.write_episode(family, _rows(action=action), seed=index + 100 * action)
        sources.append(directory)
    data = OfflineData(sources)
    split = data.split(seed=11, validation=0.2, held_out=0.2)
    partitions = split.train, split.validation, split.evaluation
    assert [len(partition) for partition in partitions] == [6, 2, 2]
    assert len(set.union(*(set(partition) for partition in partitions))) == 10
    assert split == OfflineData(reversed(sources)).split(seed=11, validation=0.2, held_out=0.2)
    options = {"seed": 28, "balance_by": ("demand",), "projection": "queue_presence"}
    balanced = data.sample(6, **options)
    assert balanced == data.sample(6, **options)
    assert Counter(row["action"] for row in balanced) == {0: 3, 1: 3}
    peak, = data.coverage(families={"peak:0", "peak:1"}, projection="queues_stage")
    assert peak["observed_state_actions"] == {
        "[[0,0,0,0,0],1]": 2, "[[1,0,0,0,0],1]": 2,
    }


def test_zero_demand_omits_rewards_with_demand_divisor(tmp_path):
    writer = DatasetWriter(tmp_path, {"scenario": "short_blocks"})
    rows = _rows()
    for row in rows:
        row["measurements"].update(demand=0, wait_seconds=0, vehicle_count=0, normalized_speed_sum=0)
    writer.write_episode("no-demand", rows, seed=1)
    status = OfflineData([tmp_path]).reward_availability()
    assert status["wait_time_ad"] == {"available": False, "missing": {}, "invalid": {"demand": 2}}
    assert status["average_speed_ad"]["available"]
