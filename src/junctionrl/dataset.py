"""Portable episode shards. The reader and validator use only the standard library."""

from collections import Counter
import os
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from .experiments.storage import lock_run, read_json, write_json
import zlib

VERSION = 2
MAX_BYTES = 100_000_000_000
_REQUIRED = {"time_s", "duration_s", "observation", "next_observation", "action",
             "executed", "reward", "terminated", "truncated"}


def _json(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)


def _check(rows):
    if not rows:
        raise ValueError("Empty episode")
    previous = None
    for row in rows:
        missing = _REQUIRED - row.keys()
        if missing:
            raise ValueError(f"Missing transition fields {sorted(missing)}")
        if (type(row["time_s"]) is not int or row["time_s"] < 0 or
                type(row["duration_s"]) is not int or row["duration_s"] <= 0 or
                type(row["reward"]) not in (int, float) or not isfinite(row["reward"]) or
                any(type(row[k]) is not bool for k in ("terminated", "truncated"))):
            raise ValueError("Invalid time, reward or episode boundary")
        if previous and (previous["terminated"] or previous["truncated"] or
                         previous["time_s"] + previous["duration_s"] != row["time_s"] or
                         previous["next_observation"] != row["observation"]):
            raise ValueError("Broken trajectory order or observation continuity")
        if "measurements" in row:
            from .reward_catalog import RewardMeasurements
            m = RewardMeasurements.from_dict(row["measurements"])
            if m.duration_seconds != row["duration_s"]:
                raise ValueError("Measurement duration differs from the transition")
        previous = row
    if not (previous["terminated"] or previous["truncated"]):
        raise ValueError("Last transition must mark termination or truncation")


def _encode(rows):
    # One copy of each boundary observation. Group like fields before compression.
    _check(rows)
    fields = sorted(set().union(*(r.keys() for r in rows)) - {"next_observation"})
    columns = {k: [r.get(k) for r in rows] for k in fields}
    readings = columns.get("measurements")
    if readings and all(m.keys() == readings[0].keys() for m in readings):
        columns["measurements"] = {k: [m[k] for m in readings] for k in readings[0]}
    return zlib.compress(_json([columns, rows[-1]["next_observation"]]).encode(), 6)


def _decode(payload):
    columns, final = json.loads(zlib.decompress(payload))
    readings = columns.get("measurements")
    if isinstance(readings, dict):
        columns["measurements"] = [dict(zip(readings, values, strict=True))
                                   for values in zip(*readings.values(), strict=True)]
    rows = [dict(zip(columns, values, strict=True)) for values in zip(*columns.values(), strict=True)]
    for i, row in enumerate(rows):
        row["next_observation"] = rows[i + 1]["observation"] if i + 1 < len(rows) else final
    _check(rows)
    return rows


def _digest(header, payload):
    return sha256(header.encode() + b"\n" + payload).hexdigest()


class DatasetWriter:
    """Commit one complete episode per transaction. Repeating identical work is safe."""

    def __init__(self, directory, metadata, *, byte_limit=1_000_000_000):
        if type(byte_limit) is not int or not 65536 <= byte_limit <= MAX_BYTES:
            raise ValueError("Choose a byte_limit from 65,536 to 100,000,000,000")
        self.limit = byte_limit
        self.path = Path(directory)
        self.path.mkdir(parents=True, exist_ok=True)
        manifest = {"version": VERSION, "metadata": metadata}
        manifest["digest"] = sha256(_json(manifest).encode()).hexdigest()
        with lock_run(self.path, initializing=True):
            location = self.path / "manifest.json"
            if location.exists():
                if _json(read_json(location)) != _json(manifest):
                    raise ValueError("Dataset metadata changed. Choose an empty directory.")
            else:
                if len(_json(manifest)) * 2 > self.limit - 32768:
                    raise ValueError("Metadata exceeds dataset byte limit")
                write_json(location, manifest)
            self.used = sum(f.stat().st_size for f in self.path.iterdir() if f.is_file())
            self._stamp = self.path.stat().st_mtime_ns

    def write_episode(self, episode_id, rows, *, seed, family=None, parent=None, branch=None):
        if not isinstance(episode_id, str) or not episode_id or type(seed) is not int:
            raise ValueError("Provide an episode name and integer traffic seed")
        if (parent is None) != (branch is None) or (parent is not None and not family):
            raise ValueError("Branches need parent, branch and family identifiers")
        rows = list(rows)
        header = _json(dict(episode_id=episode_id, seed=seed, family=family or episode_id,
                            parent=parent, branch=branch, count=len(rows)))
        payload = _encode(rows)
        digest = _digest(header, payload)
        block = digest.encode() + b" " + header.encode() + b"\n" + payload
        target = self.path / (sha256(episode_id.encode()).hexdigest() + ".episode")
        with lock_run(self.path):
            if target.exists():
                if target.read_bytes() != block:
                    raise ValueError(f"Conflicting or damaged episode {episode_id}")
                return False
            if self._stamp != self.path.stat().st_mtime_ns:
                self.used = sum(f.stat().st_size for f in self.path.iterdir() if f.is_file())
            if self.used + len(block) + 32768 > self.limit:
                raise ValueError("Dataset byte limit reached before writing the episode")
            staging = self.path / ".episode.partial"
            with staging.open("wb") as handle:
                handle.write(block)
                handle.flush()
                os.fsync(handle.fileno())
            staging.replace(target)
            self.used += len(block)
            self._stamp = self.path.stat().st_mtime_ns
        return True


class Dataset:
    """Read complete episodes one compressed block at a time."""

    def __init__(self, directory):
        self.path = Path(directory)
        manifest = read_json(self.path / "manifest.json")
        digest = manifest.pop("digest")
        if sha256(_json(manifest).encode()).hexdigest() != digest:
            raise ValueError("Damaged dataset manifest")
        if manifest["version"] not in (1, VERSION):
            raise ValueError("Unsupported dataset version")
        self.metadata = manifest["metadata"]

    def _blocks(self):
        for path in sorted(self.path.glob("*.episode")):
            prefix, payload = path.read_bytes().split(b"\n", 1)
            digest, header = prefix.decode().split(" ", 1)
            if digest != _digest(header, payload):
                raise ValueError(f"Checksum failed for {path.name}")
            meta = json.loads(header)
            if sha256(meta["episode_id"].encode()).hexdigest() != path.stem:
                raise ValueError("Episode index mismatch")
            yield meta, payload

    def ids(self):
        return {meta["episode_id"] for meta, _ in self._blocks()}

    def episodes(self):
        for meta, payload in self._blocks():
            rows = _decode(payload)
            if len(rows) != meta["count"]:
                raise ValueError("Episode length mismatch")
            yield meta, rows

    def validate(self):
        counts = Counter(episodes=0, transitions=0, simulated_seconds=0)
        for _, rows in self.episodes():
            counts.update(episodes=1, transitions=len(rows),
                          simulated_seconds=sum(r["duration_s"] for r in rows))
        return dict(counts, bytes=sum(f.stat().st_size for f in self.path.iterdir() if f.is_file()))

    def archive(self, destination, *, byte_limit=1_000_000_000):
        """Create a local ZIP of committed blocks with an internal SHA-256 inventory."""
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile

        destination = Path(destination)
        if destination.exists():
            raise FileExistsError(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with lock_run(self.path), TemporaryDirectory(dir=destination.parent) as scratch:
            self.validate()
            files = [self.path / "manifest.json", *sorted(self.path.glob("*.episode"))]
            if sum(p.stat().st_size + 512 for p in files) + 1024 > min(byte_limit, MAX_BYTES):
                raise ValueError("Reserve more space for the local archive")
            staged = Path(scratch) / "batch.zip"
            inventory = []
            with ZipFile(staged, "w") as archive:
                for path in files:
                    content = path.read_bytes()
                    inventory.append(f"{sha256(content).hexdigest()}  {path.name}")
                    archive.writestr(path.name, content)
                archive.writestr("SHA256SUMS", "\n".join(inventory) + "\n")
            with ZipFile(staged) as archive:
                if archive.testzip() is not None or staged.stat().st_size > byte_limit:
                    raise ValueError("Archive integrity or size check failed")
            os.link(staged, destination)
        return destination
