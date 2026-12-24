"""Compare two local source trees on identical, bounded SUMO workloads."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter


def _fixture(duration, seed, episodes):
    from contextlib import redirect_stdout

    from profile_collection import _measure
    # The comparison also runs against source trees from before the rename.
    from rl_tsc.demand import PROFILES
    from rl_tsc.experiments.storage import runtime
    from rl_tsc.simulators.sumo import make_env

    rows = {}
    with TemporaryDirectory(prefix="junctionrl-costs-") as directory, redirect_stdout(sys.stderr):
        for scenario in ("protected_cross", "pair"):
            start = perf_counter()
            with make_env(scenario, duration=duration, demand=PROFILES["near_saturation"]) as env:
                env.reset(seed=seed, options={"sumo_seed": seed})
                startup = perf_counter() - start
            profiles = {}
            for profile in ("baseline", "minimal", "research", "diagnostic"):
                path = Path(directory) / scenario / profile
                row = _measure(path, scenario, profile, duration, seed, episodes)
                row["episode_digests"] = [sha256(file.read_bytes()).hexdigest()
                                          for file in sorted(path.glob("*.episode"))]
                profiles[profile] = row
            rows[scenario] = {"first_reset_seconds": startup, "profiles": profiles}
    return {"runtime": runtime(), "scenarios": rows}


def _source_digest(source):
    digest = sha256()
    modules = source / "junctionrl" if (source / "junctionrl").is_dir() else source / "rl_tsc"
    for path in sorted(modules.rglob("*")):
        if path.suffix in (".py", ".xml", ".html") and path.is_file():
            digest.update(path.relative_to(source).as_posix().encode())
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


def _timings(before, after):
    summary = {}
    for scenario, first in before[0]["scenarios"].items():
        workloads = {
            "first_reset": ([trial["scenarios"][scenario]["first_reset_seconds"] for trial in before],
                            [trial["scenarios"][scenario]["first_reset_seconds"] for trial in after])
        }
        for profile in first["profiles"]:
            left, right = ([trial["scenarios"][scenario]["profiles"][profile] for trial in side]
                           for side in (before, after))
            for key in ("simulated_seconds", "transitions", "episode_digests"):
                if any(row[key] != left[0][key] for row in left + right):
                    raise RuntimeError(f"Different {key} in {scenario}/{profile}")
            workloads[profile] = ([row["wall_seconds"] for row in left], [row["wall_seconds"] for row in right])
        summary[scenario] = {
            workload: {"before_seconds": median(left), "after_seconds": median(right),
                       "after_over_before": median(right) / median(left)}
            for workload, (left, right) in workloads.items()
        }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-src", type=Path, help="src directory of the earlier trusted checkout")
    parser.add_argument("--after-src", type=Path, default=Path(__file__).resolve().parents[1] / "src")
    parser.add_argument("--duration", type=int, default=180)
    parser.add_argument("--seed", type=int, default=1021)
    parser.add_argument("--episodes", type=int, default=4)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--fixture", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not (1 <= args.duration <= 900 and 1 <= args.episodes <= 12 and 1 <= args.repeats <= 7
            and 0 <= args.seed <= 2**31 - args.episodes):
        parser.error("Choose a bounded workload and valid consecutive traffic seeds.")
    if os.name == "nt" and os.environ.get("RL_TSC_BACKEND", "libsumo") != "libsumo":
        parser.error("The Windows benchmark uses in-process libsumo.")

    if args.fixture:
        result = _fixture(args.duration, args.seed, args.episodes)
    else:
        sources = {"before": args.before_src, "after": args.after_src}
        if any(source is None or not any((source / name / "collection.py").is_file()
                                         for name in ("junctionrl", "rl_tsc"))
               for source in sources.values()):
            parser.error("Point each source argument at a local src directory.")
        command = [sys.executable, str(Path(__file__).resolve()), "--fixture",
                   "--duration", str(args.duration), "--seed", str(args.seed),
                   "--episodes", str(args.episodes)]
        trials = {label: [] for label in sources}
        digests = {label: _source_digest(source) for label, source in sources.items()}
        for index in range(args.repeats):
            order = ("before", "after") if index % 2 == 0 else ("after", "before")
            for label in order:
                env = dict(os.environ, PYTHONPATH=str(sources[label].resolve()), PYTHONDONTWRITEBYTECODE="1")
                text = subprocess.run(command, env=env, check=True, capture_output=True, text=True, timeout=120)
                trials[label].append(json.loads(text.stdout))
        if any(_source_digest(source) != digests[label] for label, source in sources.items()):
            raise RuntimeError("A source tree changed while the comparison ran.")
        result = dict(duration_s=args.duration, seed=args.seed, episodes=args.episodes,
                      source_sha256=digests, trials=trials, summary=_timings(**trials))

    rendered = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
