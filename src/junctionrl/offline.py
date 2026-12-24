"""Offline views of recorded traffic decisions, using only the standard library."""

from collections import Counter, defaultdict, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import islice
import json
from math import isfinite
from pathlib import Path
from random import Random

from .corridor_network import SCENARIOS as CORRIDORS
from .dataset import Dataset
from .junctions import JUNCTIONS
from .reward_catalog import REWARD_CATALOG, RewardMeasurements, score_reward
from .scenarios import SCENARIOS as CROSSROADS


TRAFFIC_CONDITIONS = ("scenario", "demand", "composition", "pedestrians")
OBSERVATION_PROJECTIONS = ("recorded", "queues", "queue_presence", "queues_stage")
_MISSING_RECORD = "measurements"


def _key(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True, slots=True)
class OfflineEpisode:
    source: Path
    metadata: Mapping
    header: Mapping
    rows: tuple[dict, ...]


@dataclass(frozen=True, slots=True)
class FamilySplit:
    train: frozenset[str]
    validation: frozenset[str]
    evaluation: frozenset[str]

    @property
    def held_out(self) -> frozenset[str]:
        return self.evaluation


def project_observation(observation, projection, *, scenario=None):
    """Project a recorded SUMO state onto a queue or queue-and-stage view."""
    if projection not in OBSERVATION_PROJECTIONS:
        raise ValueError(f"Unknown observation projection {projection!r}")
    if projection == "recorded":
        return tuple(observation)
    if scenario in CROSSROADS and len(observation) == 6:
        queues, stages = observation[:4], (observation[4],)
    elif scenario in JUNCTIONS and len(observation) > 5:
        queues, stages = observation[:-5], (observation[-5],)
    elif scenario in CORRIDORS and len(observation) == CORRIDORS[scenario] * 12 + 1:
        blocks = range(0, len(observation) - 1, 12)
        queues = tuple(value for start in blocks for value in observation[start:start + 4])
        stages = tuple(observation[start + 8] for start in blocks)
    else:
        raise ValueError(f"Projection {projection!r} requires a recognized observation layout for {scenario!r}")
    if projection == "queue_presence":
        return tuple(int(value > 0) for value in queues)
    if projection == "queues_stage":
        return (*queues, *stages)
    return tuple(queues)


def signal_seconds(episode: OfflineEpisode):
    """Reconstruct the active signal indications at each recorded second."""
    signal_count = None
    for row in episode.rows:
        elapsed = row["time_s"]
        end = elapsed + row["duration_s"]
        for duration, indications in row["executed"]:
            if (type(duration) is not int or duration <= 0 or
                    elapsed + duration > end or not isinstance(indications, (tuple, list)) or
                    not indications or any(not isinstance(state, str) for state in indications)):
                raise ValueError(f"Invalid signal interval at {elapsed} s")
            if signal_count is None:
                signal_count = len(indications)
            if signal_count != len(indications):
                raise ValueError(f"Signal count changed at {elapsed} s")
            for time in range(elapsed, elapsed + duration):
                yield time, tuple(indications)
            elapsed += duration
        if elapsed != end:
            raise ValueError(f"Signal intervals do not cover the decision at {row['time_s']} s")


def _fields(measurements):
    if measurements is None:
        return frozenset()
    return RewardMeasurements.from_dict(measurements).available_fields


def _required(name):
    spec = REWARD_CATALOG[name]
    # The historical callable supports missing native readings. An offline
    # comparison needs the native measure to distinguish missing from observed zero.
    return spec.required_fields | ({"delay"} if name == "total_delay" else set())


def _positive(count, label):
    if type(count) is not int or count < 1:
        raise ValueError(f"{label} must be a positive integer")


def _seed(seed):
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    return Random(seed)


def _reservoir(rows, row, size, seen, rng):
    if len(rows) < size:
        rows.append(row)
    else:
        index = rng.randrange(seen)
        if index < size:
            rows[index] = row


def _stratified_take(strata, count, rng):
    total = sum(map(len, strata.values()))
    allocations = {}
    remainders = []
    for stratum, groups in sorted(strata.items()):
        rng.shuffle(groups)
        size, remainder = divmod(count * len(groups), total)
        allocations[stratum] = size
        remainders.append((remainder, rng.random(), stratum))
    for _, _, stratum in sorted(remainders, reverse=True)[:count - sum(allocations.values())]:
        allocations[stratum] += 1
    taken = set()
    for stratum, groups in strata.items():
        size = allocations[stratum]
        taken.update(groups[:size])
        del groups[:size]
    return taken


class OfflineData:
    """Stream episodes from one or more datasets selected by exact metadata values."""

    def __init__(self, datasets: Iterable[Dataset | Path | str], *, where: Mapping | None = None):
        sources = (item if isinstance(item, Dataset) else Dataset(item) for item in datasets)
        filters = {} if where is None else where
        paths = {}
        for source in sources:
            if all(key in source.metadata and source.metadata[key] == value
                   for key, value in filters.items()):
                paths[source.path.resolve()] = source
        self.datasets = tuple(paths[path] for path in sorted(paths))

    def episodes(self, *, families: Iterable[str] | None = None):
        """Yield complete trajectories in source order with consecutive decision rows."""
        selected = None if families is None else frozenset(families)
        for dataset in self.datasets:
            for header, rows in dataset.episodes():
                if selected is None or header["family"] in selected:
                    yield OfflineEpisode(dataset.path, dataset.metadata, header, tuple(rows))

    def reward_availability(self, *, families: Iterable[str] | None = None):
        """Report measurement coverage and any parameters without defaults."""
        total = 0
        present = 0
        fields = Counter()
        nonpositive = Counter()
        positive_fields = set().union(*(spec.positive_fields for spec in REWARD_CATALOG.values()))
        for row in self.transitions(families=families):
            total += 1
            record = row.get("measurements")
            if record is not None:
                present += 1
                fields.update(_fields(record))
                nonpositive.update(field for field in positive_fields
                                   if record.get(field) == 0)
        availability = {}
        for name in REWARD_CATALOG:
            missing = {field: present - fields[field] for field in sorted(_required(name))
                       if present != fields[field]}
            if total != present:
                missing[_MISSING_RECORD] = total - present
            invalid = {field: nonpositive[field] for field in REWARD_CATALOG[name].positive_fields
                       if nonpositive[field]}
            availability[name] = {
                "available": bool(total) and not missing and not invalid,
                "missing": missing, "invalid": invalid,
            }
            required = sorted(key for key, parameter in REWARD_CATALOG[name].parameters.items()
                              if parameter.default is None)
            if required:
                availability[name]["required_parameters"] = required
        return availability

    def available_rewards(self, *, families: Iterable[str] | None = None) -> tuple[str, ...]:
        """List rewards with sufficient measurements. Some still need parameters."""
        return tuple(name for name, status in self.reward_availability(families=families).items()
                     if status["available"])

    def transitions(self, *, families: Iterable[str] | None = None, reward: str | None = None,
                    parameters: Mapping | None = None, projection: str = "recorded"):
        """Stream decisions with optional catalog relabeling and observation projection."""
        for _, row in self._decisions(families=families, reward=reward,
                                      parameters=parameters, projection=projection):
            yield row

    def _decisions(self, *, families=None, reward=None, parameters=None, projection="recorded"):
        if projection not in OBSERVATION_PROJECTIONS:
            raise ValueError(f"Unknown observation projection {projection!r}")
        if reward is not None and reward not in REWARD_CATALOG:
            raise ValueError(f"Unknown reward {reward!r}")
        if reward is None and parameters:
            raise ValueError("Reward parameters require a reward name")
        for episode in self.episodes(families=families):
            for row in episode.rows:
                decision = dict(row)
                if reward is not None:
                    record = row.get("measurements")
                    measurements = RewardMeasurements.from_dict(record) if record is not None else None
                    missing = ({_MISSING_RECORD} if measurements is None
                               else _required(reward) - measurements.available_fields)
                    context = (f"{episode.source} episode {episode.header['episode_id']!r} "
                               f"at {row['time_s']} s")
                    if missing:
                        raise ValueError(f"{context} needs {', '.join(sorted(missing))} for {reward!r}")
                    try:
                        decision["reward"] = score_reward(reward, measurements, **(parameters or {}))
                    except ValueError as exc:
                        raise ValueError(f"{context} cannot score {reward!r}. {exc}") from exc
                if projection != "recorded":
                    for field in ("observation", "next_observation"):
                        decision[field] = project_observation(
                            row[field], projection, scenario=episode.metadata.get("scenario"),
                        )
                yield episode.metadata, decision

    def batches(self, size: int, **selection):
        """Yield consecutive batches. The final batch may have fewer decisions."""
        _positive(size, "batch size")
        rows = self.transitions(**selection)
        while batch := tuple(islice(rows, size)):
            yield batch

    def sample(self, count: int, *, seed: int, balance_by: Iterable[str] | None = None, **selection):
        """Draw decisions without replacement, optionally balancing metadata strata."""
        _positive(count, "sample count")
        rng = _seed(seed)
        if balance_by is not None:
            return self._balanced_sample(count, rng, tuple(balance_by), selection)
        sample = []
        for number, row in enumerate(self.transitions(**selection), start=1):
            _reservoir(sample, row, count, number, rng)
        if len(sample) != count:
            raise ValueError(f"Only {len(sample)} decisions match the selection")
        rng.shuffle(sample)
        return tuple(sample)

    def _balanced_sample(self, count, rng, fields, selection):
        def stratum(metadata):
            return _key([metadata.get(field) for field in fields])

        families = selection.get("families")
        if families is not None:
            selection["families"] = families = frozenset(families)
        capacities = Counter()
        for episode in self.episodes(families=families):
            capacities[stratum(episode.metadata)] += len(episode.rows)
        available = sum(capacities.values())
        if available < count:
            raise ValueError(f"Only {available} decisions match the selection")
        order = sorted(capacities)
        rng.shuffle(order)
        active = deque(order)
        quotas = Counter()
        for _ in range(count):
            key = active.popleft()
            quotas[key] += 1
            if quotas[key] < capacities[key]:
                active.append(key)
        taken = defaultdict(list)
        seen = Counter()
        for metadata, row in self._decisions(**selection):
            key = stratum(metadata)
            if quotas[key]:
                seen[key] += 1
                _reservoir(taken[key], row, quotas[key], seen[key], rng)
        sample = [row for rows in taken.values() for row in rows]
        if len(sample) != count:
            raise ValueError("The dataset changed between sampling passes")
        rng.shuffle(sample)
        return tuple(sample)

    def split(self, *, seed: int, held_out: float = 0.2, validation: float = 0.0,
              stratify_by: Iterable[str] = TRAFFIC_CONDITIONS) -> FamilySplit:
        """Keep episode families and repeated traffic seeds together across datasets."""
        if type(held_out) not in (float, int) or not isfinite(held_out) or not 0 < held_out < 1:
            raise ValueError("held_out must be a fraction between zero and one")
        if (type(validation) not in (float, int) or not isfinite(validation)
                or not 0 <= validation < 1 - held_out):
            raise ValueError("validation must be nonnegative and leave a training fraction")
        rng = _seed(seed)
        fields = tuple(stratify_by)
        family_conditions = defaultdict(set)
        family_roots = {}
        seed_families = {}

        def root(family):
            while family_roots[family] != family:
                family_roots[family] = family_roots[family_roots[family]]
                family = family_roots[family]
            return family

        for episode in self.episodes():
            family = episode.header["family"]
            family_roots.setdefault(family, family)
            seed_family = seed_families.setdefault(episode.header["seed"], family)
            first, second = sorted((root(family), root(seed_family)))
            family_roots[second] = first
            condition = _key([episode.metadata.get(field) for field in fields])
            family_conditions[family].add(condition)
        linked_families = defaultdict(set)
        linked_conditions = defaultdict(set)
        for family, conditions in family_conditions.items():
            group = root(family)
            linked_families[group].add(family)
            linked_conditions[group].update(conditions)
        count = len(linked_families)
        partitions = 3 if validation else 2
        if count < partitions:
            raise ValueError(f"Splitting requires at least {partitions} independent episode groups")
        strata = defaultdict(list)
        for group, conditions in sorted(linked_conditions.items()):
            strata[tuple(sorted(conditions))].append(group)
        evaluation_count = min(count - partitions + 1, max(1, round(count * held_out)))
        evaluation_groups = _stratified_take(strata, evaluation_count, rng)
        validation_groups = set()
        if validation:
            validation_count = min(count - evaluation_count - 1, max(1, round(count * validation)))
            validation_groups = _stratified_take(strata, validation_count, rng)
        evaluate = frozenset(family for group in evaluation_groups for family in linked_families[group])
        validate = frozenset(family for group in validation_groups for family in linked_families[group])
        return FamilySplit(frozenset(family_conditions) - evaluate - validate, validate, evaluate)

    def coverage(self, *, by: Iterable[str] = TRAFFIC_CONDITIONS,
                 families: Iterable[str] | None = None, projection: str | None = None) -> tuple[dict, ...]:
        """Count episodes, transitions, seconds, branch episodes and requested actions by stratum."""
        fields = tuple(by)
        coverage = {}
        for episode in self.episodes(families=families):
            condition = {key: episode.metadata.get(key) for key in fields}
            totals = coverage.setdefault(_key(condition), {
                "condition": condition, "episodes": 0, "branches": 0, "transitions": 0,
                "simulated_seconds": 0, "requested_actions": Counter(), "families": set(),
            })
            totals["episodes"] += 1
            totals["branches"] += int(episode.header["branch"] is not None)
            totals["transitions"] += len(episode.rows)
            totals["simulated_seconds"] += sum(row["duration_s"] for row in episode.rows)
            totals["requested_actions"].update(_key(row["action"]) for row in episode.rows)
            totals["families"].add(episode.header["family"])
            if projection is not None:
                scenario = episode.metadata.get("scenario")
                counts = totals.setdefault("observed_state_actions", Counter())
                counts.update(
                    _key([project_observation(row["observation"], projection, scenario=scenario), row["action"]])
                    for row in episode.rows
                )
        return tuple(
            {**value, "families": len(value["families"]),
             "requested_actions": dict(sorted(value["requested_actions"].items()))}
            for _, value in sorted(coverage.items())
        )
