"""Validate explicit study configurations before local launch or offline export."""
from hashlib import sha256
from importlib.util import find_spec
import json
import sys
from uuid import uuid4

from .adapter import capabilities, validate_config


def starter():
    config = dict(
        environment=dict(kind="junction", scenario="protected_cross", duration_s=108,
                         demand="arterial", reward="queue_sum", decision_s=9),
        algorithm=dict(name="ppo", device="cpu", inputs="traffic_v1",
                       parameters=dict(n_steps=6, batch_size=6)),
        training=dict(episodes=6, policy_seeds=[11], traffic_seeds=list(range(101, 107)),
                      checkpoint_every_episodes=2, tensorboard=False,
                      recording=dict(profile="research", every_episodes=1, byte_limit=1000000)),
        validation=dict(traffic_seeds=[23]), evaluation=dict(traffic_seeds=[24, 25]))
    return dict(template=True, config=config, started_at=None, learnerCount=1,
                learner=dict(algorithm="ppo", seed=11, checkpoint=None, episodes=0),
                recording={}, report=False, errors=[], training=[], validation=[], final=[],
                availableEpisodes=[], decisions=[], trainingCount=0, sparkline=[])


def canonical(value):
    """Match JSON.stringify for finite numbers used by the configuration editor."""
    if isinstance(value, dict):
        return "{" + ",".join(canonical(k) + ":" + canonical(value[k]) for k in sorted(value)) + "}"
    if isinstance(value, list):
        return "[" + ",".join(map(canonical, value)) + "]"
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e21:
            return str(int(value))
        if 1e-6 <= abs(value) < 1e21:
            from decimal import Decimal
            return format(Decimal(str(value)), "f")
        return json.dumps(value, allow_nan=False).replace("e-0", "e-")
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def validated(doc):
    try:
        import yaml
    except ImportError as exc:
        raise ValueError("Install PyYAML to prepare experiments.") from exc
    version = capabilities()["version"]
    if (not isinstance(doc, dict) or doc.get("format") != "junctionrl.workbench.definition"
            or type(doc.get("version")) is not int or doc["version"] != 1
            or doc.get("packageVersion") != version or doc.get("seedMode") != "explicit"
            or doc.get("execution") != "planning-only"):
        raise ValueError("Review this study again with the installed package.")
    variants = doc.get("variants")
    if not isinstance(variants, list) or not 1 <= len(variants) <= 6:
        raise ValueError("Choose one to six variants.")
    configs, texts = [], []
    for variant in variants:
        try:
            cfg = variant["config"]
            seeds = [cfg["training"]["policy_seeds"]] + [
                cfg[k]["traffic_seeds"] for k in ("training", "validation", "evaluation")]
        except (TypeError, KeyError) as exc:
            raise ValueError("Each variant needs training, validation and evaluation seeds.") from exc
        if not all(isinstance(s, list) and s for s in seeds) or (configs and seeds != original):
            raise ValueError("All variants must preserve explicit matching seed lists in order.")
        original = seeds
        check = validate_config(cfg)
        if check["errors"] or canonical(check["config"]) != canonical(cfg):
            raise ValueError("Settings failed validation or require normalization. Review the study.")
        text = yaml.safe_dump(check["config"], sort_keys=False, allow_unicode=True)
        if yaml.safe_load(text) != check["config"]:
            raise ValueError("YAML round trip changed the configuration.")
        configs.append(check["config"])
        texts.append(text)
    content = dict(format=doc["format"], version=1, packageVersion=version, configs=configs)
    digest = sha256(canonical(content).encode()).hexdigest()
    if digest != doc.get("definitionId"):
        raise ValueError("Study identity changed. Reopen review before proceeding.")
    return configs, texts, digest


def prepare(server, configs, texts, digest):
    modules = ["gymnasium", "torch", "stable_baselines3", "libsumo" if sys.platform=="win32" else "traci"]
    missing = [name for name in modules if find_spec(name) is None]
    reason = ("Install the experiment dependencies. Missing " + ", ".join(missing)) if missing else ""
    if any(c["algorithm"].get("device") != "cpu" for c in configs):
        reason = "Choose CPU in the controller settings before running locally."
    job_id = uuid4().hex
    with server.guard:
        while len(server.pending) >= 64:
            server.pending.pop(next(iter(server.pending)))
        if not reason:
            server.pending[job_id] = digest
    return dict(jobId=job_id, definitionId=digest, yaml=texts,
                output=str(server.jobs_root / job_id), ready=not reason, reason=reason)
