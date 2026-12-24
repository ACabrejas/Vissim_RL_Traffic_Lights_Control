"""SUMO measurement availability for configuration checks."""

from .reward_catalog import validate_reward

_FIELDS = frozenset("""
duration_seconds queues previous_queues queue_seconds queue_squared_seconds
queue_total_squared_seconds empty_seconds wait_seconds previous_wait_seconds
time_loss_seconds previous_time_loss_seconds vehicle_count speed_sum normalized_speed_sum momentum_kg_m_s stopped_age_sum_s
max_wait_seconds wait_variance_seconds_squared switches clearance_seconds throughput stops demand entry_time_loss_seconds previous_entry_time_loss_seconds
""".split())
_PED = frozenset("""
pedestrian_queues previous_pedestrian_queues pedestrian_wait_seconds
previous_pedestrian_wait_seconds pedestrian_max_wait_seconds pedestrian_throughput pedestrian_delay_seconds
""".split())


_DOWNSTREAM = {"network_pressure", "downstream_occupancy", "spillback_seconds"}


def validate_online_reward(name, pedestrians=0, parameters=None):
    if not isinstance(name, str) or name == "total_delay":
        raise ValueError("environment.reward requires an available SUMO measurement")
    try:
        validate_reward(name, _FIELDS | _DOWNSTREAM | (_PED if pedestrians else set()), **(parameters or {}))
    except (KeyError, ValueError) as error:
        raise ValueError(f"environment.reward {name!r} is unavailable. {error}") from error
