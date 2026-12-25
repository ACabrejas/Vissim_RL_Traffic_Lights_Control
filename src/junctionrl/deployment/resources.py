"""Review scheduler resources without requiring a provider or a runtime benchmark."""

from importlib.resources import files
from shlex import quote
from sys import float_info

from ..estimate import MAX_GLOBAL_BYTES

WALL_TIME_LIMIT_SECONDS = 900
DEFAULT_MINIMUM_FREE_BYTES = 64 * 1024**2
BATCH_MEMORY_MIB_PER_WORKER = 3072
SLURM_MEMORY_MIB_PER_WORKER = 4096


def batch_machine(workers):
    cpus = next(cpus for cpus in (2, 4, 8) if cpus >= workers)
    return f"e2-standard-{cpus}"


def review_resources(target, workers, *, estimated_wall_seconds=None, estimated_output_bytes=None,
                     minimum_free_bytes=DEFAULT_MINIMUM_FREE_BYTES):
    """Record optional operator estimates and the storage limits used by the recipes."""
    if type(minimum_free_bytes) is not int or minimum_free_bytes < 0:
        raise ValueError("Minimum free space must be a nonnegative whole number of bytes.")
    if estimated_wall_seconds is not None and (
        type(estimated_wall_seconds) not in (int, float)
        or not 0 < estimated_wall_seconds <= float_info.max
    ):
        raise ValueError("Estimated wall time must be positive and finite.")
    if estimated_output_bytes is not None and (
        type(estimated_output_bytes) is not int or estimated_output_bytes < 0
    ):
        raise ValueError("Estimated output size must be a nonnegative whole number of bytes.")

    batch = target == "batch"
    allocation = {
        "nodes": 1,
        "cpus": workers,
        "memory_mib": workers * (BATCH_MEMORY_MIB_PER_WORKER if batch else SLURM_MEMORY_MIB_PER_WORKER),
        "machine_type": batch_machine(workers) if batch else None,
    }
    warnings = []
    if estimated_wall_seconds is None:
        warnings.append("Wall time is unknown. Use measurements from a comparable workload and allocation.")
    elif estimated_wall_seconds >= WALL_TIME_LIMIT_SECONDS:
        warnings.append("Estimated wall time reaches or exceeds the 900-second scheduler limit.")
    if estimated_output_bytes is None:
        warnings.append("Output size is unknown. The recipe checks actual capacity at runtime.")
    elif estimated_output_bytes >= MAX_GLOBAL_BYTES:
        warnings.append("Estimated output reaches or exceeds the 100 GB job storage ceiling before temporary copies.")
    if batch:
        warnings.append("Batch scratch must hold the inputs, output and local archive together. "
                        "Archive publication also needs room for the destination copy. "
                        "The mounted volume check cannot verify cloud quotas.")
    return {
        "wall_time_limit_seconds": WALL_TIME_LIMIT_SECONDS,
        "allocation": allocation,
        "minimum_free_bytes": minimum_free_bytes,
        "max_job_storage_bytes": MAX_GLOBAL_BYTES,
        "estimated_wall_seconds": estimated_wall_seconds,
        "estimated_output_bytes": estimated_output_bytes,
        "warnings": warnings,
    }


def guard_arguments(resources):
    """Embed a self-contained guard in the shell recipe for installed workers."""
    source = files(__package__).joinpath("_storage_guard.py").read_text(encoding="utf-8")
    reserve = quote(str(resources["minimum_free_bytes"]))
    return f'-I -c {quote(source)} --reserve {reserve} --ceiling {MAX_GLOBAL_BYTES}'
