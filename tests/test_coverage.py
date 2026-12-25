"""Cross-check the contributor inventory without importing optional providers."""

import ast
from importlib import metadata
from inspect import signature
from pathlib import Path
import re
import sys

import pytest

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib  # pytest dependency on Python 3.10

from junctionrl import cli, collection
from junctionrl.experiments import config
from junctionrl.experiments.algorithms import REGISTRY

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "junctionrl"
DOCS = ROOT / "docs"
PAGE = (DOCS / "coverage.md").read_text(encoding="utf8")
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))


def section(title):
    return re.split(r"^#{2,3} ", PAGE.split(f"## {title}\n", 1)[1], 1, flags=re.M)[0]


def names(text):
    return set(re.findall(r"`([^`\n]+)`", text))


def test_component_routes():
    rows = [row for row in section("Source map").splitlines() if row.startswith("| [")]
    documented = []
    for row in rows:
        _, chapter, modules, checks, _ = row.split("|")
        assert (DOCS / re.search(r"\]\((.+?)\)", chapter)[1]).is_file()
        assert names(checks) and all((ROOT / "tests" / name).is_file() for name in names(checks))
        documented.extend(names(modules))
    actual = set()
    for path in PACKAGE.rglob("*.py"):
        parts = path.relative_to(PACKAGE).with_suffix("").parts
        if parts[-1] == "__init__":
            # Omit package markers that only carry a docstring.
            if not any(not isinstance(n, ast.Expr) for n in ast.parse(path.read_bytes()).body):
                continue
            parts = parts[:-1]
        actual.add(".".join(parts))
    assert sorted(documented) == sorted(actual)


def test_command_routes(capsys):
    reference = section("Public commands")
    declared = PROJECT["project"]["scripts"]
    primary = {name: target for name, target in declared.items() if name.startswith("junctionrl")}
    documented = dict(re.findall(r"^\| `([\w-]+)` \| `([\w.:]+)` \|", reference, re.M))
    assert {name: target for name, target in documented.items() if name.startswith("junctionrl")} == primary
    # Only commands shipped under the original package name have aliases.
    assert declared == primary | {"rl-tsc" + suffix: primary["junctionrl" + suffix]
                                  for suffix in ("", "-compare", "-corridor")}
    for entry in declared.values():
        module, function = entry.split(":")
        base = (ROOT / "src").joinpath(*module.split("."))
        path = base / "__init__.py" if base.is_dir() else base.with_suffix(".py")
        assert function in {n.name for n in ast.parse(path.read_bytes()).body if isinstance(n, ast.FunctionDef)}
    modules = {"junctionrl." + ".".join(p.relative_to(PACKAGE).with_suffix("").parts).removesuffix(".__main__")
               for p in PACKAGE.rglob("*.py") if "__main__" in p.read_text(encoding="utf8")}
    # These scripts are invoked by the process supervisors and scheduler recipes.
    internal = {"junctionrl.gui.runner", "junctionrl.experiments.policy_worker",
                "junctionrl.deployment._storage_guard"}
    assert modules == (internal | {entry.split(":")[0] for entry in declared.values()}
                       | set(re.findall(r"python -m (junctionrl[.\w]+)", reference)))
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--help"])
    assert exit_info.value.code == 0
    commands = re.search(r"\{([\w,-]+)\}", capsys.readouterr().out)[1].split(",")
    routes = reference.split("| Under `junctionrl`", 1)[1].split("Additional modules")[0]
    command_cells = [row.split("|")[1] for row in routes.splitlines() if row.startswith("| `")]
    assert set(commands) == names("\n".join(command_cells))


def test_method_levels_and_options():
    code = ast.parse((PACKAGE / "batch_learning.py").read_bytes())
    offline = next(ast.literal_eval(n.value) for n in code.body
                   if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "METHODS" for t in n.targets))
    online_rows, batch_rows = section("Algorithm acceptance").split("| Batch methods")
    assert set(REGISTRY) == names(online_rows)
    assert set(offline) == names(batch_rows)
    options = set().union(*(algorithm.parameters for algorithm in REGISTRY.values()))
    assert options == names(section("Algorithm parameters").split("| Keys under", 1)[1])


def test_configuration_keys(monkeypatch):
    # Exercise the real validator, including optional nested mappings, without loading YAML.
    allowed = {}
    original = config._mapping

    def track(value, name, **kwargs):
        allowed[name] = kwargs["allowed"]
        return original(value, name, **kwargs)

    monkeypatch.setattr(config, "_mapping", track)
    config.normalize({
        "environment": {"kind": "junction", "scenario": "protected_cross", "duration_s": 90,
                        "demand": {d: [300] for d in "NESW"},
                        "interval_reward": {"objective": "queue", "discount_s": 90, "scale": 30}},
        "algorithm": {"name": "ppo"},
        "training": {"episodes": 1, "policy_seeds": [1], "checkpoint_every_episodes": 1,
                     "traffic_seeds": {"start": 30, "count": 1}, "recording": {}},
        "validation": {"traffic_seeds": [31]}, "evaluation": {"traffic_seeds": [32]},
    })
    page_keys = names(section("Online configuration")) | names(section("Algorithm parameters"))
    for label, choices in allowed.items():
        assert choices <= page_keys, (label, choices - page_keys)
    collect_keys = names(section("Collection and sweeps"))
    assert set(signature(collection.collect).parameters) - {"directory"} <= collect_keys
    assert set(signature(collection.collect_checkpoint).parameters) - {
        "directory", "run", "policy_seed", "checkpoint"} <= collect_keys


def test_direct_dependencies_and_terms():
    project = PROJECT["project"]
    assert project["license"] == "MIT"
    assert set(project["license-files"]) == {"LICENSE", "NOTICE"}
    assert all((ROOT / name).is_file() for name in project["license-files"])
    assert not project.get("dependencies")
    requirements = list(PROJECT["build-system"]["requires"])
    for entries in project["optional-dependencies"].values():
        requirements.extend(entries)
    packages = {re.match(r"[\w.-]+", req)[0] for req in requirements} - {project["name"]}
    assert packages == names(section("Dependencies and licence labels"))
    for package in sorted(packages, key=str.lower):
        try:
            info = metadata.metadata(package)
        except metadata.PackageNotFoundError:
            print(package, "absent")
            continue
        classifier = next((label for label in info.get_all("Classifier", []) if label.startswith("License")), None)
        label = info.get("License-Expression") or info.get("License") or classifier or "see distribution notices"
        print(package, info["Version"], label.strip().splitlines()[0])
