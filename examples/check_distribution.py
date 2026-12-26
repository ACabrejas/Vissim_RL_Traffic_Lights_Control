"""Check actual built artifacts, independent of the source checkout's import path."""
import argparse
from configparser import ConfigParser
from email import message_from_bytes
from pathlib import Path, PurePosixPath
import re
import tarfile
import zipfile


PACKAGE_FILES = {
    "junctionrl/experiments/dashboard.html",
    "junctionrl/online.py",
    "junctionrl/study.py",
    "junctionrl/study_catalog.py",
    "junctionrl/study_results.py",
    "junctionrl/deployment/budget.py",
    "junctionrl/deployment/study.py",
    "junctionrl/gui/settings.js",
    "junctionrl/gui/settings.css",
    "junctionrl/batch_learning.py",
    "junctionrl/data/single_cross.net.xml",
    "junctionrl/deployment/__init__.py",
    "junctionrl/deployment/batch.py",
    "junctionrl/deployment/runner.py",
    "junctionrl/deployment/slurm.py",
    "junctionrl/gui/__init__.py",
    "junctionrl/gui/app.js",
    "junctionrl/gui/guide.html",
    "junctionrl/gui/mark.svg",
    "junctionrl/gui/workbench.css",
    "junctionrl/gui/workbench.html",
    "junctionrl/gui/workbench.js",
    "rl_tsc/__init__.py",
}


def check_public_files(names):
    for name in names:
        parts = PurePosixPath(name).parts
        if (set(parts) & {"runs", "private", ".local-history", ".git", "__pycache__", ".ipynb_checkpoints"}
                or name.endswith((".pyc", ".pth", ".pt", ".zip", ".episode", ".inpx", ".layx"))):
            raise ValueError(f"Unexpected local file in distribution: {name}")


def check(directory):
    (wheel,) = directory.glob("junctionrl-*.whl")
    (sdist,) = directory.glob("junctionrl-*.tar.gz")
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        if PACKAGE_FILES - names:
            raise ValueError(f"Missing wheel resources: {sorted(PACKAGE_FILES - names)}")
        if {name for name in names if name.startswith("rl_tsc/")} != {"rl_tsc/__init__.py"}:
            raise ValueError("The wheel must contain only the rl_tsc compatibility import")
        check_public_files(names)
        metadata_name, = (name for name in names if name.endswith(".dist-info/METADATA"))
        metadata = message_from_bytes(archive.read(metadata_name))
        requirements = metadata.get_all("Requires-Dist", [])
        if metadata["Name"] != "junctionrl" or any(req.lower().startswith("rl-tsc") for req in requirements):
            raise ValueError("The wheel must describe JunctionRL without depending on rl-tsc")
        if any(not re.search(r";.*\bextra\s*==", req) for req in requirements):
            raise ValueError("The core wheel must remain dependency-free")
        for extra in ("gui", "deploy"):
            yaml_requirement = rf"pyyaml\b[^;]*;\s*extra\s*==\s*['\"]{extra}['\"]"
            if extra not in metadata.get_all("Provides-Extra", []) or not any(
                re.fullmatch(yaml_requirement, req, re.IGNORECASE) for req in requirements
            ):
                raise ValueError(f"The {extra} extra must provide PyYAML for configuration editing")
        scripts = ConfigParser()
        scripts.read_string(archive.read(metadata_name.replace("METADATA", "entry_points.txt")).decode())
        primary = {"junctionrl": "junctionrl.cli:main", "junctionrl-compare": "junctionrl.experiment:main",
                   "junctionrl-corridor": "junctionrl.corridor_run:main"}
        aliases = {name.replace("junctionrl", "rl-tsc", 1): entry for name, entry in primary.items()}
        commands = {"junctionrl-gui": "junctionrl.gui:main", "junctionrl-deploy": "junctionrl.deployment:main"}
        if dict(scripts["console_scripts"]) != primary | aliases | commands:
            raise ValueError("The wheel must include the primary commands, aliases, GUI and deployment commands")
    with tarfile.open(sdist) as archive:
        names = {n.split("/", 1)[-1] for n in archive.getnames()}
        check_public_files(names)
        expected = {
            "docs/deployment.md",
            "docs/study.md",
            "docs/cloud-budget.md",
            "docs/gui/cloud-settings.png",
            "docs/gui/home.png",
            "examples/study.json",
            "tests/gui-analysis.cjs",
            "tests/gui-authoring.cjs",
            "tests/gui-batch.cjs",
            "tests/gui-evidence.cjs",
            "tests/gui-execution.cjs",
            "tests/gui-operator.cjs",
            "tests/gui-research.cjs",
            "tests/gui-study.cjs",
            "tests/gui-journeys.cjs",
            "docs/gui.md",
            "docs/gui/overview.png",
            "docs/install.md",
            "docs/reward-reference.md",
            "examples/configs/recorded-junction.yaml",
            "examples/films/__main__.py",
            "examples/verify_container.py",
            "tests/test_dashboard.py",
        }
        expected.update(f"src/{name}" for name in PACKAGE_FILES)
        if expected - names:
            raise ValueError(f"Missing source archive files: {sorted(expected - names)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("dist"))
    check(parser.parse_args().directory)
