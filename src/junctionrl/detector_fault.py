"""Evaluation-only replacement of one incoming-lane queue observation."""

from hashlib import sha256

from .reference_control import controlled_lane_pairs
from .sumo import MAX_SEED


_FIELDS = {"lane_id", "seed", "start_s", "end_s", "duration_s", "fallback"}
AFFECTED_REFERENCES = ("queue", "max_pressure")


def normalize_detector_dropout(fault, environment):
    """Validate the preset without starting SUMO or reading any run artifacts."""
    if not isinstance(fault, dict) or fault.keys() != _FIELDS:
        raise ValueError("detector_dropout requires lane_id, seed, start_s, end_s, duration_s and fallback")
    if environment["kind"] != "junction" or environment.get("pedestrians", 0):
        raise ValueError("detector_dropout requires a vehicle-only junction")
    if "observation_profile" in environment:
        raise ValueError("detector_dropout requires the native junction observation without a custom profile")
    lanes = {incoming for incoming, _ in controlled_lane_pairs(environment["scenario"])}
    lane = fault["lane_id"]
    if not isinstance(lane, str) or lane not in lanes:
        raise ValueError("detector_dropout.lane_id must name an incoming queue lane")
    if any(type(fault[field]) is not int for field in _FIELDS - {"lane_id"}):
        raise ValueError("detector_dropout requires integer times, seed and fallback")
    start, end, duration = (fault[field] for field in ("start_s", "end_s", "duration_s"))
    if not 0 < duration <= end - start or not 0 <= start < end <= environment["duration_s"]:
        raise ValueError("detector_dropout duration must fit inside the declared evaluation window")
    if not 0 <= fault["seed"] <= MAX_SEED or fault["fallback"] != 0:
        raise ValueError("detector_dropout requires a valid seed and zero fallback")
    # Every possible offset must cover an observation used to choose a request.
    cadence = environment.get("decision_s", 3)
    last_start = end - duration
    first_boundary = (start + cadence - 1) // cadence * cadence
    last_boundary = (last_start + cadence - 1) // cadence * cadence
    if (last_boundary >= environment["duration_s"]
            or (duration < cadence and not first_boundary - duration < start <= last_start <= first_boundary)):
        raise ValueError("detector_dropout must cover a decision boundary for every possible offset")
    return dict(fault)


def dropout_interval(fault, traffic_seed):
    """Return the inclusive start and exclusive end for one matched demand draw."""
    span = fault["end_s"] - fault["start_s"] - fault["duration_s"] + 1
    key = f"junctionrl:detector_dropout:v1:{fault['seed']}:{traffic_seed}"
    offset = int.from_bytes(sha256(key.encode("ascii")).digest(), "big") % span
    start = fault["start_s"] + offset
    return start, start + fault["duration_s"]


class QueueDropout:
    """Substitute one lane at a decision boundary and count observed changes."""

    def __init__(self, fault, traffic_seed, lane_index):
        self.start_s, self.end_s = dropout_interval(fault, traffic_seed)
        self.lane_id = fault["lane_id"]
        self.lane_index = lane_index
        self.fallback = fault["fallback"]
        self.unavailable = self.changed = self.actual_queue_sum = 0

    def queues(self, time_s, queues):
        if not self.start_s <= time_s < self.end_s:
            return queues
        index = self.lane_index
        return (*queues[:index], self.fallback, *queues[index + 1:])

    def record(self, time_s, queues):
        if self.start_s <= time_s < self.end_s:
            actual = queues[self.lane_index]
            self.unavailable += 1
            self.changed += int(actual != self.fallback)
            self.actual_queue_sum += actual

    def evidence(self):
        return dict(schema_version=1, lane_id=self.lane_id, channel="incoming_lane_halting_count",
                    start_s=self.start_s, end_s=self.end_s, fallback=self.fallback,
                    unavailable_decisions=self.unavailable, changed_decisions=self.changed,
                    actual_queue_sum=self.actual_queue_sum)
