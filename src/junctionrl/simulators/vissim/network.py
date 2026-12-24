"""Validate a signal plan and resolve its explicit Vissim object keys."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import isfinite

from .session import VissimError


def _sequence(values, name: str) -> tuple:
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)) or not values:
        raise ValueError(f"{name} must be a nonempty sequence.")
    return tuple(values)


def _keys(values, name: str) -> tuple[int, ...]:
    keys = _sequence(values, name)
    if any(type(key) is not int or key < 1 for key in keys):
        raise ValueError(f"{name} must contain positive integer IDs.")
    if len(set(keys)) != len(keys):
        raise ValueError(f"{name} must contain distinct IDs.")
    return keys


@dataclass(frozen=True)
class VissimSignalConfig:
    """One controller, its complete signal-group roster, and compatible stages.

    Specify approach lanes as Vissim 'link-lane' identifiers. Each lane
    belongs to one observation approach. Signal groups omitted from every
    stage are held red.
    """

    controller_id: int
    signal_group_ids: Sequence[int]
    stages: Sequence[Sequence[int]]
    approach_lanes: Sequence[Sequence[str]]

    def __post_init__(self):
        if type(self.controller_id) is not int or self.controller_id < 1:
            raise ValueError("controller_id must be a positive integer ID.")
        group_ids = _keys(self.signal_group_ids, "signal_group_ids")
        stages = tuple(_keys(stage, "stage") for stage in _sequence(self.stages, "stages"))
        if len(stages) < 2 or len(set(map(frozenset, stages))) != len(stages):
            raise ValueError("Provide at least two distinct green stages.")
        if any(not set(stage).issubset(group_ids) for stage in stages):
            raise ValueError("All stage IDs must appear in signal_group_ids.")
        approach_lanes = tuple(
            _sequence(lanes, "approach lanes")
            for lanes in _sequence(self.approach_lanes, "approach_lanes")
        )
        lanes = tuple(lane for lanes in approach_lanes for lane in lanes)
        if any(not isinstance(lane, str) or not re.fullmatch(r"[1-9][0-9]*-[1-9][0-9]*", lane) for lane in lanes):
            raise ValueError("Each lane must use Vissim's positive link-lane identifiers, such as '12-2'.")
        if len(set(lanes)) != len(lanes):
            raise ValueError("A lane may appear only once across all approaches.")
        object.__setattr__(self, "signal_group_ids", group_ids)
        object.__setattr__(self, "stages", stages)
        object.__setattr__(self, "approach_lanes", approach_lanes)


def input_volumes(values: Mapping[int, float] | None) -> dict[int, float]:
    if values is None:
        return {}
    if not isinstance(values, Mapping):
        raise ValueError("vehicle_input_volumes must map input IDs to vehicles per hour.")
    volumes = {}
    for number, volume in values.items():
        if type(number) is not int or number < 1:
            raise ValueError("Vehicle input IDs must be positive integers.")
        if type(volume) not in (int, float) or not isfinite(volume) or volume < 0:
            raise ValueError("Vehicle input volumes must be finite and nonnegative.")
        volumes[number] = float(volume)
    return volumes


def _item(collection, number: int, kind: str):
    try:
        item = collection.ItemByKey(number)
    except Exception as error:
        raise VissimError(f"Could not find Vissim {kind} {number}.") from error
    if item is None:
        raise VissimError(f"Could not find Vissim {kind} {number}.")
    return item


class VissimNetwork:
    def __init__(self, net, config: VissimSignalConfig, volumes: dict[int, float]):
        controller = _item(net.SignalControllers, config.controller_id, "signal controller")
        available = {group.AttValue("No"): group for group in controller.SGs.GetAll()}
        if available.keys() != set(config.signal_group_ids):
            missing = sorted(available.keys() - set(config.signal_group_ids))
            unknown = sorted(set(config.signal_group_ids) - available.keys())
            raise VissimError(
                f"Controller {config.controller_id} requires its complete signal-group roster. "
                f"Unlisted groups {missing}, unknown groups {unknown}."
            )
        self.groups = {number: available[number] for number in config.signal_group_ids}
        self._lane_approaches = {}
        lane_counts = {}
        for approach, lanes in enumerate(config.approach_lanes):
            for lane in lanes:
                link, lane_number = map(int, lane.split("-"))
                if link not in lane_counts:
                    lane_counts[link] = _item(net.Links, link, "link").AttValue("NumLanes")
                if lane_number > lane_counts[link]:
                    raise VissimError(f"Link {link} has no lane {lane_number}.")
                self._lane_approaches[lane] = approach
        self._approach_count = len(config.approach_lanes)
        self._vehicles = net.Vehicles
        for number, volume in volumes.items():
            vehicle_input = _item(net.VehicleInputs, number, "vehicle input")
            vehicle_input.SetAttValue("Volume(1)", volume)
            if vehicle_input.AttValue("Volume(1)") != volume:
                raise VissimError(f"Vissim did not accept interval 1 volume for vehicle input {number}.")

    def queues(self) -> tuple[int, ...]:
        counts = [0] * self._approach_count
        try:
            rows = self._vehicles.GetMultipleAttributes(("Lane", "InQueue")) if self._vehicles.Count else ()
            for lane, queued in rows:
                if lane in self._lane_approaches:
                    if queued not in (True, False, -1):
                        raise VissimError(f"Unexpected Vissim InQueue value {queued!r} on lane {lane}.")
                    counts[self._lane_approaches[lane]] += int(bool(queued))
        except VissimError:
            raise
        except Exception as error:
            raise VissimError("Could not read Lane and InQueue from Vissim vehicles.") from error
        return tuple(counts)
