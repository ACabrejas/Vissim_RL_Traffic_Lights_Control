"""Versioned study operations for external clients. No model or provider on import."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re

from .estimate import MAX_GLOBAL_BYTES
from .experiments.config import normalize
from .gui import adapter, execution, runner


def discover():
    """Return the installed catalogue, CPU template and editable request."""
    from dataclasses import asdict
    from .experiments.observation_profile import FIELD_UNITS, MAX_HISTORY
    from .stages import JUNCTION_FIXED_GREEN_S, JUNCTION_STAGE_TIMING
    from .study_catalog import discover as catalog

    result = catalog()
    result["observationProfile"] = {
        "configField": "environment.observation_profile", "version": 1, "kind": "junction",
        "encoding": "raw", "requiredFields": ["remaining_time"], "fieldUnits": FIELD_UNITS.copy(),
        "maximumHistory": MAX_HISTORY,
    }
    result["rewardCombination"] = {
        "configField": "environment.reward_combination", "version": 1, "kind": "junction",
        "termCount": {"minimum": 2, "maximum": 8}, "weights": "positive finite coefficients",
        "example": {"version": 1, "terms": [{"name": "queue_integral", "weight": 1},
                                          {"name": "switch_penalty", "weight": 0.5}]},
    }
    result["trafficEvidence"] = {
        "coverage": "Scheduled, inserted and arrived counts accompany each held-out traffic draw.",
        "networkLoss": "Time loss covers inserted vehicles. Interpret it alongside admission and completion.",
        "departureDelay": "Time before insertion is reported separately when available.",
        "accruedSystemTime": "Time from scheduled departure to arrival or the common cutoff. "
                             "Requires reconciliation of the due vehicle IDs.",
    }
    result["junctionControls"] = {
        "environment.signal_timing": {
            "defaults": asdict(JUNCTION_STAGE_TIMING),
            "unit": "seconds",
            "description": "Optional stage timing overrides. A null maximum disables forced advance.",
        },
        "environment.fixed_green_s": {
            "default": JUNCTION_FIXED_GREEN_S, "unit": "seconds",
            "description": "Optional fixed reference threshold within the configured green range.",
        },
    }
    result["exampleRequest"] = dict(schemaVersion=1, target="local",
                                    configs=[deepcopy(result["template"])], metrics=["mean_queue_vehicles"])
    return result


def _root(workspace):
    path = Path(workspace).expanduser().resolve() / "jobs"
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("Use a workspace with a direct jobs directory.")
    return path


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _seeds(config):
    return [config["training"]["policy_seeds"]] + [
        config[p]["traffic_seeds"] for p in ("training", "validation", "evaluation")]


def _variant(raw, metrics):
    from .study_results import supported_metrics

    if not all(isinstance(s, list) and s for s in _seeds(raw)):
        raise ValueError("Supply nonempty explicit lists for policy_seeds and all three traffic_seeds.")
    config = normalize(raw)
    kind = config["environment"]["kind"]
    algorithm = config["algorithm"]
    if algorithm["device"] != "cpu":
        raise ValueError("Set algorithm.device to cpu for the local runner.")
    check = adapter.validate_config(config, junction_only=False)
    errors, warnings = check["errors"], check["warnings"]
    if errors:
        raise ValueError("; ".join(f"{e['path']}: {e['message']}" for e in errors))
    supported = supported_metrics(kind)
    missing = [m for m in metrics if m not in supported]
    if missing:
        raise ValueError(f"{kind} does not report {', '.join(missing)}. Choose from {', '.join(supported)}.")
    return config, warnings


def _changes(before, after, path=""):
    """List changed fields without turning a seed array into many rows."""
    if isinstance(before, dict) and isinstance(after, dict):
        for name in sorted(before.keys() | after.keys()):
            key = f"{path}.{name}" if path else name
            if name not in before or name not in after:
                yield key
            else:
                yield from _changes(before[name], after[name], key)
    elif before != after:
        yield path


def _yaml(configs):
    try:
        import yaml
    except ImportError:
        raise ValueError("Study files need PyYAML. Install junctionrl[gui] or junctionrl[experiment].") from None
    # Shared Python lists must serialize like their JSON copies, without YAML aliases.
    plain = json.loads(json.dumps(configs, allow_nan=False))
    texts = [yaml.safe_dump(c, sort_keys=True, allow_unicode=True) for c in plain]
    if any(yaml.safe_load(t) != c for t, c in zip(texts, configs)):
        raise ValueError("Configuration changed during YAML conversion.")
    return texts


def _rollout(config, method):
    env, training = config["environment"], config["training"]
    params = config["algorithm"]["parameters"]
    block = params.get("train_freq", 4) if method["off_policy"] else params["n_steps"]
    estimate = dict(decisionsPerRollout=block, extraDecisionsPerLearner=None, extraEpisodesPerLearner=None)
    if env["kind"] == "junction":
        interval = env.get("decision_s", 3)
        steps = (env["duration_s"] + interval - 1) // interval
        extra = (-steps * training["episodes"]) % block
        estimate.update(extraDecisionsPerLearner=extra, extraEpisodesPerLearner=extra // steps)
    return estimate


def _preview_plan(workspace, request):
    from .experiments.worker_limits import check_worker_limit

    required = {"schemaVersion", "target", "configs", "metrics"}
    if not isinstance(request, dict) or not required <= set(request) <= required | {"question", "workers", "sourceStudyId"}:
        raise ValueError("Unknown local study request fields or missing required fields.")
    if type(request["schemaVersion"]) is not int or request["schemaVersion"] != 1 or request["target"] != "local":
        raise ValueError("Choose schemaVersion 1 and target local. Use study batch for experimental Batch.")
    question = request.get("question", "")
    if not isinstance(question, str) or len(question) > 4000:
        raise ValueError("Use a question up to 4,000 characters.")
    metrics = request["metrics"]
    if (not isinstance(metrics, list) or not metrics or not all(isinstance(m, str) for m in metrics)
            or len(set(metrics)) != len(metrics)):
        raise ValueError("Choose a nonempty list of distinct held-out metric names from study discover.")
    if not isinstance(request["configs"], list) or not 1 <= len(request["configs"]) <= 6:
        raise ValueError("Provide one to six ordered configurations.")
    workers = request.get("workers", 1)
    check_worker_limit(workers)
    catalog = discover()
    variants, warnings, reasons, changes, rollouts = [], [], [], [], []
    learners = episodes = seconds = recording = 0
    uncapped_recording = False
    for i, raw in enumerate(request["configs"], 1):
        try:
            config, issues = _variant(raw, metrics)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            raise ValueError(f"Variant {i}: {exc}") from None
        if variants:
            base = variants[0]["config"]
            if _seeds(config) != _seeds(base):
                raise ValueError(f"Variant {i}: preserve the ordered policy and traffic seed lists across variants.")
            changes.append(dict(variant=i, fields=list(_changes(base, config))))
        variants.append(dict(label=f"Variant {i - 1}" if i > 1 else "Baseline", config=config))
        warnings.extend(dict(issue, variant=i) for issue in issues)
        training = config["training"]
        count = len(training["policy_seeds"])
        learners += count
        episodes += count * training["episodes"]
        seconds += count * training["episodes"] * config["environment"]["duration_s"]
        settings = training.get("recording")
        if settings is not None:
            cap = settings.get("byte_limit")
            if cap is None:
                uncapped_recording = True
            else:
                recording += count * cap
        method = catalog["algorithms"][config["algorithm"]["name"]]
        rollouts.append(dict(variant=i, **_rollout(config, method)))
        env = config["environment"]
        if (env["kind"] == "corridor" or env.get("pedestrians")) and not catalog["targets"]["local"]["netconvertAvailable"]:
            reasons.append("Install SUMO netconvert for corridors and pedestrian networks.")
        reasons.extend(method["reasons"])
        if training["tensorboard"] and not catalog["dependencies"].get("tensorboard"):
            reasons.append("Install tensorboard for training.tensorboard or disable it.")
    if recording > MAX_GLOBAL_BYTES:
        raise ValueError("Combined per-learner recording allowances exceed 100 GB. Reduce byte_limit.")
    configs = [v["config"] for v in variants]
    identity = dict(format="junctionrl.workbench.definition", version=1, packageVersion=catalog["version"])
    digest = sha256(execution.canonical(dict(identity, configs=configs)).encode()).hexdigest()
    definition = dict(identity, definitionId=digest, variants=variants, seedMode="explicit", execution="planning-only")
    workload = dict(variants=len(variants), learners=learners, episodes=episodes, seconds=seconds,
                    recordingBytes=None if uncapped_recording else recording,
                    workers=workers, wallSeconds=None, totalBytes=None,
                    rolloutEstimates=rollouts,
                    assumptions="Requested training only. Extra rollout estimates assume uninterrupted fixed "
                                "junction intervals. Null means unknown. Recording caps exclude models, "
                                "reports and logs. Wall time and total storage need local measurements.")
    if workers > 1:
        workload["effectiveLearnerWorkers"] = min(workers, len(configs[0]["training"]["policy_seeds"]))
    plan = dict(schemaVersion=1, target="local", destination=str(_root(workspace)),
                backend=catalog["targets"]["local"]["backend"], question=question, metrics=list(metrics),
                definition=definition, yamlDigests=[runner._digest(t) for t in _yaml(configs)],
                workload=workload, changes=changes, warnings=warnings,
                locallyRunnable=not reasons, reasons=list(dict.fromkeys(reasons)))
    if "sourceStudyId" in request:
        source = request["sourceStudyId"]
        if not isinstance(source, str) or not re.fullmatch("[0-9a-f]{64}", source):
            raise ValueError("Supply the full original study ID for a reviewed copy.")
        origin = _folder(workspace, source[:32])
        if _review(origin, runner._record(origin))["studyId"] != source:
            raise ValueError("The original study ID does not match its local record.")
        plan["sourceStudyId"] = source
    return dict(plan, studyId=_digest(plan))


def _with_exposure(plan):
    from .experiments.config import reference_controls
    from .experiments.exposure import exposure
    from .experiments.local_storage import check_run_headroom, reserve_bytes

    storage = {"ready": True}
    try:
        storage["reserveBytesPerVolume"] = reserve_bytes()
        check_run_headroom(plan["destination"])
    except (ValueError, OSError) as error:
        storage = {"ready": False, "reason": str(error)}
    configs = [v["config"] for v in plan["definition"]["variants"]]
    return dict(plan, storage=storage, exposure=[exposure(c) for c in configs],
                observationControls=[execution.observation_review(c) for c in configs],
                rewardControls=[execution.reward_review(c) for c in configs],
                referenceControls=[reference_controls(c) for c in configs])


def preview(workspace, request):
    """Resolve an ordered CPU study without writing files or starting a job."""
    return _with_exposure(_preview_plan(workspace, request))


def _folder(workspace, job_id):
    if not isinstance(job_id, str) or not re.fullmatch("[0-9a-f]{32}", job_id):
        raise ValueError("Supply the 32-character jobId returned by study run.")
    return runner._folder(_root(workspace), job_id)


def _review(folder, row):
    path = adapter._local(folder / "study.json", folder)
    if not path.is_file():
        raise ValueError("Missing study approval. Select a job created by study run.")
    stored = runner._read(path)
    plan = stored["plan"]
    key = plan["studyId"]
    if (key != stored["approvedStudyId"] or key != row.get("studyId") or key[:32] != folder.name
            or _digest({k: v for k, v in plan.items() if k != "studyId"}) != key
            or row["definitionId"] != plan["definition"]["definitionId"]
            or row["yamlDigests"] != plan["yamlDigests"] or row["total"] != plan["workload"]["variants"]
            or row["target"] != plan["target"] or row["id"] != folder.name):
        raise ValueError("The approved study and job record do not match.")
    return plan


def _load(workspace, job_id):
    folder = _folder(workspace, job_id)
    if not adapter._local(folder / "status.json", folder).is_file():
        raise ValueError("Missing job status. Check the workspace and reconcile any interrupted submission.")
    row = runner.status(folder.parent, job_id)
    return folder, row, _review(folder, row)


def plan(workspace, job_id):
    """Read the original approval-bound preview, including configurations."""
    return _with_exposure(_load(workspace, job_id)[2])


def comparison_artifacts(workspace, job_id, variant):
    """Read the fixed comparison exports from an approved, verified result."""
    from .study_results import _reviewed

    folder, job, _ = _comparison_job(workspace, job_id)
    if type(variant) is not int or not 1 <= variant <= job["total"]:
        raise ValueError("Select a completed study variant.")
    root, _, _, citations = _reviewed(folder, job, variant)
    verified = {item["path"]: item["sha256"] for item in citations}
    files = []
    for name, media_type in (("comparison.csv", "text/csv"), ("comparison.svg", "image/svg+xml")):
        expected = verified.get(f"{root.name}/{name}")
        if expected is None:
            continue
        artifact = adapter._local(root / name, root)
        with artifact.open("rb") as stream:
            raw = stream.read(4_194_305)
        if len(raw) > 4_194_304:
            raise ValueError("Open the comparison files in the run directory for this large report.")
        if sha256(raw).hexdigest() != expected:
            raise ValueError("Comparison export changed since report verification.")
        files.append(dict(name=name, mediaType=media_type, text=raw.decode("utf-8")))
    return dict(attemptId=job["attemptId"], definitionId=job["definitionId"], files=files)


def _comparison_job(workspace, job_id):
    folder = _folder(workspace, job_id)
    row = runner.status(folder.parent, job_id)
    if "studyId" in row:
        return folder, row, _review(folder, row)
    if row.get("reviewedEvaluation") is not True:
        raise ValueError("Choose a reviewed controller comparison.")
    return folder, row, None


def inspect_comparison(workspace, job_id):
    """Inspect external plans and normal Workbench receipts through the same readers."""
    from .study_results import results as measure

    folder, row, reviewed = _comparison_job(workspace, job_id)
    metrics = reviewed["metrics"] if reviewed else ["mean_queue_vehicles", "vehicle_time_loss_s"]
    plan = _with_exposure(reviewed) if reviewed else None
    try:
        evidence = measure(folder, row, metrics)
    except (OSError, ValueError):
        return dict(plan=plan, results=None, error="Verified results unavailable. Check job status and artifacts.")
    evidence["definitionId"] = row["definitionId"]
    if reviewed:
        evidence["studyId"] = reviewed["studyId"]
    return dict(plan=plan, results=evidence)


def copy_without_cap(workspace, job_id):
    """Draft a linked study with volume protection and no inherited recording cap."""
    _, _, previous = _load(workspace, job_id)
    configs = [deepcopy(v["config"]) for v in previous["definition"]["variants"]]
    removed = False
    for config in configs:
        recording = config["training"].get("recording")
        if recording is not None and "byte_limit" in recording:
            del recording["byte_limit"]
            removed = True
    if not removed:
        raise ValueError("The original study has no explicit recording cap to remove.")
    return dict(schemaVersion=1, target="local", configs=configs, question=previous["question"],
                metrics=previous["metrics"], workers=previous["workload"]["workers"],
                sourceStudyId=previous["studyId"])


def _status(row):
    return dict(row, schemaVersion=1, jobId=row["id"])


def run(workspace, request, approved_study_id):
    """Submit once after host approval of the exact local study ID."""
    reviewed = _preview_plan(workspace, request)
    if reviewed["studyId"] != approved_study_id:
        raise ValueError("Approval differs from the resolved study. Preview again and obtain fresh approval.")
    job_id = approved_study_id[:32]
    folder = _folder(workspace, job_id)
    if folder.exists():
        existing = status(workspace, job_id)
        if existing["studyId"] != approved_study_id:
            raise ValueError("Job ID belongs to another study.")
        return existing
    if not reviewed["locallyRunnable"]:
        raise ValueError(" ".join(reviewed["reasons"]))
    definition = reviewed["definition"]
    configs = [v["config"] for v in definition["variants"]]
    row = runner.submit(folder.parent, job_id, configs, _yaml(configs), definition["definitionId"], study=reviewed)
    return _status(row)


def status(workspace, job_id):
    """Reconnect to the current attempt without launching or recovering it."""
    return _status(_load(workspace, job_id)[1])


def logs(workspace, job_id):
    """Read local stdout and stderr tails separately from the status response."""
    folder, row, _ = _load(workspace, job_id)
    return dict(schemaVersion=1, jobId=job_id, attemptId=row["attemptId"], **runner.logs(folder.parent, job_id))


def cancel(workspace, job_id, attempt_id):
    """Request cancellation of this specific attempt."""
    folder, _, _ = _load(workspace, job_id)
    return _status(runner.cancel(folder.parent, job_id, attempt_id))


def _check_recovery(folder, row):
    reviewed = _review(folder, row)
    if reviewed["destination"] != str(folder.parent):
        raise ValueError("Recovery requires the approved workspace.")
    request = dict(schemaVersion=1, target="local", question=reviewed["question"], metrics=reviewed["metrics"],
                   workers=reviewed["workload"]["workers"],
                   configs=[v["config"] for v in reviewed["definition"]["variants"]])
    if "sourceStudyId" in reviewed:
        request["sourceStudyId"] = reviewed["sourceStudyId"]
    if _preview_plan(folder.parent.parent, request)["studyId"] != reviewed["studyId"]:
        raise ValueError("Restore the approved backend, dependencies and configuration before recovery.")
    for i, digest in enumerate(row["yamlDigests"], 1):
        source = adapter._local(folder / f"variant-{i}.yaml", folder)
        if sha256(source.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Variant {i} YAML changed after approval. Restore the reviewed file.")
    return reviewed["workload"]["workers"]


def recover(workspace, job_id, attempt_id, approved_study_id):
    """Explicitly resume a failed, interrupted or cancelled attempt."""
    folder, row, reviewed = _load(workspace, job_id)
    if approved_study_id != reviewed["studyId"]:
        raise ValueError("Recovery requires the original approved study ID.")
    if attempt_id and row.get("previousAttemptId") == attempt_id:
        return _status(row)
    return _status(runner.recover(folder.parent, job_id, attempt_id))


def results(workspace, job_id):
    """Verify available local reports and return only the approved metrics."""
    from .study_results import results as measure

    folder, row, reviewed = _load(workspace, job_id)
    return dict(measure(folder, row, reviewed["metrics"]), studyId=reviewed["studyId"])


def batch(workspace, action, data=None):
    """Use the shared experimental Batch adapter. No spending settings writes."""
    from .deployment.study import dispatch

    return dict(dispatch(Path(workspace).expanduser().resolve(), action, {} if data is None else data),
                schemaVersion=1)
