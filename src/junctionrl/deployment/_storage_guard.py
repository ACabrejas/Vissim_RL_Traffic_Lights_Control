"""Standalone storage guard embedded in the Batch and Slurm recipes."""

import argparse
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys


def footprint(path):
    """Count logical bytes in regular files, without following symlinks."""
    try:
        info = path.lstat()
        if stat.S_ISREG(info.st_mode):
            return info.st_size
        if stat.S_ISDIR(info.st_mode):
            return sum(footprint(child) for child in path.iterdir())
    except FileNotFoundError:
        # A writer can rename or remove a staged file during a scan.
        pass
    return 0


def check(volumes, measured, reserve, ceiling, *, staged=(), copy=None):
    """Check live volume capacity, projected writes of known size and the job footprint."""
    pending = sum(footprint(path) for path in staged)
    used = sum(footprint(path) for path in measured)
    if copy is not None:
        source, destination = copy
        copied = footprint(destination)
        used += copied
        pending = max(0, source.stat().st_size - copied)
    if used + pending > ceiling:
        raise ValueError(f"Job storage needs {used + pending} bytes, exceeding the {ceiling}-byte ceiling.")
    for volume, additional in volumes:
        free = shutil.disk_usage(volume).free
        required = reserve + (pending if additional else 0)
        if free < required:
            raise ValueError(f"Insufficient free space on {volume}: {free} bytes free, "
                             f"{required} bytes required.")


def run(command, verify):
    """Keep checking while the command runs; terminate the process group on a guard failure."""
    verify()
    if not command:
        return 0
    process = subprocess.Popen(command, start_new_session=True)
    try:
        while True:
            try:
                status = process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                verify()
                continue
            verify()
            return status if status >= 0 else 128 - status
    finally:
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            except ProcessLookupError:
                pass


def _interrupted(signum, _frame):
    raise SystemExit(128 + signum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reserve", type=int, required=True)
    parser.add_argument("--ceiling", type=int, required=True)
    parser.add_argument("--volume", action="append", type=Path, default=[])
    parser.add_argument("--measure", action="append", type=Path, default=[])
    parser.add_argument("--staged", action="append", type=Path, default=[])
    parser.add_argument("--copy", nargs=2, type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.reserve < 0 or args.ceiling < 0:
        parser.error("Expected a nonnegative reserve and storage ceiling.")
    volumes = [(path, False) for path in args.volume]
    if args.staged:
        volumes.append((args.volume[0], True))
    if args.copy:
        volumes.append((args.copy[1].parent, True))
    command = args.command
    if command[:1] == ["--"]:
        command = command[1:]
    signal.signal(signal.SIGTERM, _interrupted)
    try:
        return run(command, lambda: check(volumes, args.measure, args.reserve, args.ceiling,
                                          staged=args.staged, copy=args.copy))
    except (OSError, ValueError) as error:
        print(f"JunctionRL storage check: {error}", file=sys.stderr)
        return 74


if __name__ == "__main__":
    sys.exit(main())
