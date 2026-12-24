"""Versioned measurements for scoring a traffic signal decision."""

from collections.abc import Mapping
from dataclasses import dataclass, fields
from math import isfinite
from typing import ClassVar


_QUEUE_FIELDS = frozenset({
    "queues", "previous_queues", "downstream_queues",
    "pedestrian_queues", "previous_pedestrian_queues", "downstream_occupancy",
})
_COUNT_FIELDS = frozenset({"vehicle_count", "switches", "stops"})
_POSITIVE_FIELDS = frozenset({"duration_seconds", "max_speed"})


def number(value, name: str, *, positive: bool = False) -> float:
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError(f"{name} must be finite and numeric")
    if value < 0 or (positive and value == 0):
        bound = "positive" if positive else "nonnegative"
        raise ValueError(f"{name} must be {bound}")
    return float(value)


@dataclass(frozen=True, slots=True)
class RewardMeasurements:
    """Measurements for one completed decision and its previous boundary."""

    VERSION: ClassVar[int] = 1

    duration_seconds: float
    queues: tuple[float, ...]
    previous_queues: tuple[float, ...] | None = None
    queue_seconds: float | None = None
    queue_squared_seconds: float | None = None
    queue_total_squared_seconds: float | None = None
    empty_seconds: float | None = None
    wait_seconds: float | None = None
    previous_wait_seconds: float | None = None
    time_loss_seconds: float | None = None
    previous_time_loss_seconds: float | None = None
    speed_sum: float | None = None
    normalized_speed_sum: float | None = None
    vehicle_count: int | None = None
    momentum_kg_m_s: float | None = None
    stopped_age_sum_s: float | None = None
    fairness_deviation_abs: float | None = None
    max_speed: float | None = None
    demand: float | None = None
    throughput: float | None = None
    delay: float | None = None
    downstream_queues: tuple[float, ...] | None = None
    switches: int | None = None
    pedestrian_queues: tuple[float, ...] | None = None
    previous_pedestrian_queues: tuple[float, ...] | None = None
    pedestrian_wait_seconds: float | None = None
    previous_pedestrian_wait_seconds: float | None = None
    pedestrian_throughput: float | None = None
    entry_time_loss_seconds: float | None = None
    previous_entry_time_loss_seconds: float | None = None
    downstream_occupancy: tuple[float, ...] | None = None
    network_pressure: float | None = None
    spillback_seconds: float | None = None
    max_wait_seconds: float | None = None
    wait_variance_seconds_squared: float | None = None
    stops: int | None = None
    clearance_seconds: float | None = None
    pedestrian_delay_seconds: float | None = None
    pedestrian_max_wait_seconds: float | None = None
    person_delay_seconds: float | None = None
    person_throughput: float | None = None
    class_weighted_delay_seconds: float | None = None
    class_weighted_throughput: float | None = None

    def __post_init__(self):
        for field in fields(self):
            name = field.name
            value = getattr(self, name)
            if value is None and name not in {"duration_seconds", "queues"}:
                continue
            if name in _QUEUE_FIELDS:
                if not isinstance(value, (tuple, list)):
                    raise ValueError(f"{name} must be a sequence of queue readings")
                value = tuple(number(queue, name) for queue in value)
                if name == "downstream_occupancy" and any(reading > 1 for reading in value):
                    raise ValueError("downstream_occupancy requires fractions between zero and one")
                object.__setattr__(self, name, value)
            elif name in _COUNT_FIELDS:
                if type(value) is not int or value < 0:
                    raise ValueError(f"{name} must be a nonnegative integer")
            else:
                number(value, name, positive=name in _POSITIVE_FIELDS)
        for name, reference in (
            ("previous_queues", self.queues),
            ("downstream_queues", self.queues),
            ("previous_pedestrian_queues", self.pedestrian_queues),
        ):
            value = getattr(self, name)
            if value is not None and (reference is None or len(value) != len(reference)):
                raise ValueError(f"{name} must match the corresponding post-decision queues")
        if self.vehicle_count == 0 and (self.speed_sum or self.normalized_speed_sum or self.momentum_kg_m_s):
            raise ValueError("Speed sums must be zero when vehicle_count is zero")

    @property
    def available_fields(self) -> frozenset[str]:
        return frozenset(
            field.name for field in fields(self)
            if getattr(self, field.name) is not None
        )

    def to_dict(self) -> dict:
        """Return a compact JSON-compatible record, omitting unavailable measurements."""
        record = {"version": self.VERSION}
        for field in fields(self):
            value = getattr(self, field.name)
            if value is not None:
                record[field.name] = list(value) if field.name in _QUEUE_FIELDS else value
        return record

    @classmethod
    def from_dict(cls, record: Mapping) -> "RewardMeasurements":
        """Read a versioned record produced by to_dict."""
        if not isinstance(record, Mapping):
            raise ValueError("Reward measurements must be a mapping")
        version = record.get("version")
        if type(version) is not int or version != cls.VERSION:
            raise ValueError(f"Unsupported reward measurement version {version!r}")
        try:
            return cls(**{key: value for key, value in record.items() if key != "version"})
        except TypeError as exc:
            raise ValueError(f"Invalid reward measurement fields. {exc}") from exc
