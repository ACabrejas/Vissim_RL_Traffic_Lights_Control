"""Check actual built artifacts, independent of the source checkout's import path."""
import argparse
from configparser import ConfigParser
from email import message_from_bytes
from pathlib import Path
import tarfile
import zipfile


def check_public_files(names):
    for name in names:
        parts = Path(name).parts
        if (set(parts) & {"runs", ".local-history", ".git", "__pycache__", ".ipynb_checkpoints"}
                or name.endswith((".pyc", ".pth", ".pt", ".zip", ".episode", ".inpx", ".layx"))):
            raise ValueError(f"Unexpected local file in distribution: {name}")


def check(directory):
    (wheel,) = directory.glob("junctionrl-*.whl")
    (sdist,) = directory.glob("junctionrl-*.tar.gz")
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        expected = {"junctionrl/experiments/dashboard.html", "junctionrl/online.py",
                    "junctionrl/batch_learning.py", "rl_tsc/__init__.py",
                    "junctionrl/data/single_cross.net.xml"}
        if expected - names or {name for name in names if name.startswith("rl_tsc/")} != {"rl_tsc/__init__.py"}:
            raise ValueError(f"Check wheel resources and compatibility imports: {expected - names}")
        check_public_files(names)
        metadata_name, = (name for name in names if name.endswith(".dist-info/METADATA"))
        metadata = message_from_bytes(archive.read(metadata_name))
        if metadata["Name"] != "junctionrl" or any(req.lower().startswith("rl-tsc")
                                                    for req in metadata.get_all("Requires-Dist", [])):
            raise ValueError("Wheel metadata must describe JunctionRL and its optional dependencies")
        scripts = ConfigParser()
        scripts.read_string(archive.read(metadata_name.replace("METADATA", "entry_points.txt")).decode())
        primary = {"junctionrl": "junctionrl.cli:main", "junctionrl-compare": "junctionrl.experiment:main",
                   "junctionrl-corridor": "junctionrl.corridor_run:main"}
        if dict(scripts["console_scripts"]) != primary | {name.replace("junctionrl", "rl-tsc", 1): entry
                                                          for name, entry in primary.items()}:
            raise ValueError("Wheel entry points must include all primary commands and aliases")
    with tarfile.open(sdist) as archive:
        names = {n.split("/", 1)[-1] for n in archive.getnames()}
        check_public_files(names)
        expected = {"examples/verify_container.py", "docs/reward-reference.md",
                    "docs/install.md", "examples/films/__main__.py",
                    "examples/configs/recorded-junction.yaml", "tests/test_dashboard.py",
                    "src/junctionrl/experiments/dashboard.html", "src/rl_tsc/__init__.py"}
        if expected - names:
            raise ValueError(f"Check nested examples and source contents: {expected - names}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("dist"))
    check(parser.parse_args().directory)
