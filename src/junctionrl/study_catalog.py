"""Describe installed study capabilities without starting SUMO or loading a learner."""

from dataclasses import asdict
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
import json
import os
from pathlib import Path
from shutil import which

from .corridor_network import SCENARIOS as CORRIDORS
from .estimate import MAX_GLOBAL_BYTES
from .experiments.algorithms import BUILTINS, REGISTRY, capabilities as methods
from .experiments.config import native_rewards
from .experiments.presets import get_preset, resolved_presets
from .gui.adapter import capabilities
from .online_rewards import validate_online_reward
from .reward_catalog import REWARD_CATALOG
from .scenarios import SCENARIOS as CROSSROADS
from .study_results import METRICS, supported_metrics
from .sumo import MAX_SEED


_MODULES = {"PyYAML": "yaml", "stable-baselines3": "stable_baselines3",
            "sb3-contrib": "sb3_contrib", "eclipse-sumo": "sumo"}


def _installed(package):
    if find_spec(_MODULES.get(package, package)) is None:
        return None
    try:
        return version(package)
    except PackageNotFoundError:
        return None


def _binary(name):
    # Importing the SUMO wheel sets process-wide environment variables.
    spec = find_spec("sumo")
    if spec is None:
        return which(name) is not None
    if os.name == "nt":
        name += ".exe"
    return bool(spec.origin and (Path(spec.origin).parent / "bin" / name).is_file())


def _local():
    default = "libsumo" if os.name == "nt" else "traci"
    backend = os.environ.get("RL_TSC_BACKEND", default)
    required = ["PyYAML", "gymnasium", "numpy", "stable-baselines3", "torch"]
    issues = []
    if backend not in ("libsumo", "traci"):
        issues.append("Set RL_TSC_BACKEND to libsumo or traci.")
        backend = None
    else:
        required.append(backend)
    if not _binary("sumo"):
        issues.append("Install junctionrl[sumo] or put the SUMO executable on PATH.")
    versions = {p: _installed(p) for p in dict.fromkeys(
        [*required, "sb3-contrib", "eclipse-sumo", "tensorboard", "traci", "libsumo"])}
    algorithms = methods()
    for name, info in algorithms.items():
        provider = REGISTRY[name].model
        advanced = isinstance(provider, str) and provider.startswith("sb3_contrib:")
        deps = required + (["sb3-contrib"] if advanced else [])
        missing = [p for p in deps if not versions[p]]
        reasons = issues.copy()
        if missing:
            extra = "advanced" if advanced else "experiment"
            reasons.append(f"Missing {', '.join(missing)}. Install junctionrl[{extra}].")
        if name not in BUILTINS:
            reasons.append("Process-local registrations do not carry over to a fresh worker.")
        info.update(locallyRunnable=not reasons, reasons=reasons, dependencies=deps)
    return backend, algorithms, versions


def _rewards():
    """Separate rewards needing pedestrian measurements or explicit scales."""
    options = {}
    for name, spec in REWARD_CATALOG.items():
        required = {k: 1.0 for k, p in spec.parameters.items() if p.default is None}
        for pedestrians in (0, 1):
            try:
                validate_online_reward(name, pedestrians, required)
            except ValueError:
                continue
            options[name] = dict(requiresPedestrians=bool(pedestrians),
                                 parameters={k: asdict(p) for k, p in spec.parameters.items()})
            break
    return options


def discover() -> dict:
    """Return editable settings and registry metadata. Availability is a preflight only."""
    catalog = capabilities()
    backend, algorithms, versions = _local()
    rewards = _rewards()
    junctions = {name: dict(stages=[stage["name"] for stage in j["stages"]],
                            approach_lanes=j["approach_lanes"])
                 for name, j in catalog["scenarios"].items()}
    scenarios = dict(junction=junctions,
                     single_cross={name: asdict(meta) for name, meta in CROSSROADS.items()},
                     corridor={name: dict(junctions=count) for name, count in CORRIDORS.items()})
    kinds = {}
    for kind, names in scenarios.items():
        kinds[kind] = dict(
            targets=["local", "batch"] if kind == "junction" else ["local"],
            scenarios=list(names), metrics=supported_metrics(kind),
            algorithms=[k for k, a in algorithms.items() if kind in a["kinds"]],
            rewards=list(dict.fromkeys([*native_rewards(kind), *rewards])),
            nativeRewards=list(native_rewards(kind)), configurableDecisionInterval=kind == "junction")
    descriptions = {name: REWARD_CATALOG[name].equation for name in rewards}
    descriptions.update(catalog["reward_descriptions"])
    descriptions.update(network="Negative queue-seconds across junctions.",
                        local="Negative queue-seconds at the focus junction.")
    targets = dict(
        local=dict(device="cpu", backend=backend, kinds=list(kinds), netconvertAvailable=_binary("netconvert"),
                   availability="Package and executable checks only. Preview the exact settings before approval."),
        batch=dict(experimental=True, kinds=["junction"], command="study batch",
                   spendingEnabledByDefault=False,
                   spendingControl="Settings > Cloud > Allow cloud spending",
                   spendingAccess="Read only. Only the operator can enable spending.",
                   operatorApprovalRequired=True))
    constraints = dict(
        minVariants=1, maxVariants=6, maxRecordingBytes=MAX_GLOBAL_BYTES, maxSeed=MAX_SEED,
        preview="Use target local for preview. For Batch, prepare one junction variant from the definition.",
        network="Corridors and pedestrian networks require SUMO netconvert.",
        decision="Only junction accepts environment.decision_s, interval_reward and stage_indices.",
        seeds="Use distinct nonnegative seeds in each ordered list. Match lists across variants and keep traffic splits disjoint.",
        algorithm="Replace parameters with the new algorithm's defaults when changing methods.",
        masked="Masked algorithms require environment.pedestrians = 0.",
        rewards="Use environment.reward_parameters for required scales. Null defaults require a value.",
        recording="The recording allowance is per learner. Include every variant when budgeting storage.")
    data = dict(
        schemaVersion=1, version=catalog["version"], template=get_preset("demo"),
        evaluationControls=catalog["evaluationControls"],
        presets=resolved_presets(),
        algorithms=algorithms, dependencies=versions, kinds=kinds, targets=targets, constraints=constraints,
        scenarios={name: dict(kind=k, **meta)
                   for k, items in scenarios.items() for name, meta in items.items()},
        demands=catalog["demands"], demand_rates=catalog["demand_rates"], timing=catalog["timing"],
        observations=catalog["inputs"], rewards=list(descriptions), reward_descriptions=descriptions,
        rewardOptions={k: v for k, v in rewards.items() if v["requiresPedestrians"] or v["parameters"]},
        metrics=METRICS, exportOnly=["slurm"])
    # Give Python callers the same JSON lists as CLI clients, independent of cached registries.
    return json.loads(json.dumps(data, allow_nan=False))
