"""Persistent local execution for the Workbench. Only the detached worker owns child handles."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager, nullcontext
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread
import time
from uuid import uuid4


_STAGES = ("train", "validate-checkpoints", "evaluate", "report")
_ACTIVE = {"queued", "running", "cancelling"}
_RETRY = {"failed", "interrupted", "cancelled"}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _folder(root, job_id):
    if (not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", job_id)
            or re.fullmatch(r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", job_id, re.I)):
        raise ValueError("Invalid job ID.")
    path = Path(root).resolve() / job_id
    if path.resolve() != path or path.is_symlink():
        raise ValueError("Linked job directories are unsupported.")
    return path


def _read(file):
    return json.loads(file.read_text(encoding="utf-8"))


def _write(file, data):
    tmp = file.with_name(uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        for attempt in range(10):
            try:
                os.replace(tmp, file)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(.02)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def _lease(path):
    """An OS lock is released on process exit. Never send signals to a stored PID."""
    with path.open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            def acquire():
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            def acquire():
                fcntl.flock(stream, fcntl.LOCK_NB | fcntl.LOCK_EX)
        try:
            acquire()
        except OSError:
            yield False
        else:
            yield True


@contextmanager
def _edit(path):
    with _lease(path / ".edit") as acquired:
        if not acquired:
            raise ValueError("Another job update is in progress. Refresh to check its status.")
        yield


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _progress(path, record):
    try:
        run = path / ("variant-" + str(record["variant"]))
        train = _read(run / "manifest.json")["config"]["training"]
        counts = []
        for seed in train["policy_seeds"]:
            latest = run / "policies" / str(int(seed)) / "latest.json"
            ck = _read(latest)["checkpoint"] if latest.is_file() else ""
            match = re.match(r"episode-([0-9]+)-", ck)
            counts.append(int(match[1]) if match else 0)
        if counts:
            return f"{sum(counts)} / {len(counts)*train['episodes']} training episodes checkpointed"
    except (ValueError, KeyError, TypeError, OSError):
        pass
    return ""


def _record(path):
    row = _read(path / "status.json")
    if (not isinstance(row, dict) or row.get("id") != path.name
            or row["state"] not in _ACTIVE | _RETRY | {"completed"}
            or row["stage"] not in (*_STAGES, "resume", "analysis")
            or not re.fullmatch(r"[0-9a-f]{32}", row["attemptId"])
            or type(row["attempt"]) is not int or row["attempt"] < 1
            or type(row.get("workers", 1)) is not int or row.get("workers", 1) < 1
            or type(row["variant"]) is not int or type(row["total"]) is not int
            or not 1 <= row["variant"] <= row["total"] <= 6
            or not isinstance(row["results"], list)
            or not isinstance(row["yamlDigests"], list)
            or len(row["yamlDigests"]) != row["total"]
            or not isinstance(row["definitionId"], str)):
        raise ValueError("Incomplete local job record.")
    for key in ("createdAt", "updatedAt"):
        datetime.fromisoformat(row[key])
    if "queuedAt" in row and datetime.fromisoformat(row["queuedAt"]).utcoffset() is None:
        raise ValueError("Invalid local queue timestamp.")
    if "investigation" in row or row["stage"] == "analysis":
        from junctionrl.gui.completion import validate_context
        validate_context(row["investigation"], row["definitionId"])
    if "investigation" in row or "studyId" in row:
        ids = row["attempts"]
        if (not isinstance(ids, list) or len(ids) != row["attempt"]
                or ids[-1] != row["attemptId"] or len(set(ids)) != len(ids)
                or any(not re.fullmatch(r"[0-9a-f]{32}", value) for value in ids)):
            raise ValueError("Invalid job attempt history.")
    return row


def _status(path):
    row = _record(path)
    if row["state"] in _ACTIVE and not (row["state"] == "queued" and "queuedAt" in row):
        with _lease(path / ".worker") as free:
            # Re-read after acquiring the lock to avoid declaring a finished worker lost.
            if free:
                row = _record(path)
                age = time.time() - datetime.fromisoformat(row["updatedAt"]).timestamp()
                if row["state"] in _ACTIVE and (row["state"] != "queued" or age > 30):
                    row.update(state="interrupted", message="Local observer stopped. Verify the run before recovery.")
    if row["state"] in _ACTIVE and (path / ("cancel-" + row["attemptId"])).exists():
        row.update(state="cancelling", message="Cancellation requested.")
    name = 'variant-' + str(row['variant'])
    if (row['stage'] == 'report' and row['state'] in _RETRY
            and (path / name / 'evaluation.json').is_file() and name not in row['results']):
        row['results'].append(name)
    row['progress'] = _progress(path, row)
    from junctionrl.gui.job_progress import job_progress, recording_failure

    row["progressInfo"] = job_progress(path, row)
    row.pop("recordingLimit", None)
    blocked = recording_failure(path, row)
    if blocked:
        row["recordingLimit"] = blocked
        row["message"] = _cap_message(blocked)
    row.pop("measurement", None)
    row.pop("measurementDigest", None)
    row.pop("commentary", None)
    row.pop("commentaryError", None)
    if "investigation" in row and row["state"] in _RETRY:
        done = row["total"] if row["stage"] == "analysis" else row["variant"] - 1
        row["missingVariants"] = list(range(done + 1, row["total"] + 1))
        row["message"] += (f" {done}/{row['total']} variants finished."
                           f" Pending from {row['stage']}. Investigation report missing.")
    return row


def status(root, job_id):
    path = _folder(root, job_id)
    try:
        return _status(path)
    except FileNotFoundError:
        raise
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError, OSError):
        return dict(id=job_id, state="unreadable", variant="—", total="—", stage="unknown",
                    attempt=None, createdAt="", updatedAt="", results=[],
                    message="Job history is incomplete or unreadable. Check the job's status.json and refresh.")


def jobs(root):
    records = []
    if Path(root).is_dir():
        for entry in Path(root).iterdir():
            if entry.is_dir() and (entry / "status.json").is_file():
                try:
                    records.append(status(root, entry.name))
                except (OSError, KeyError, TypeError, ValueError):
                    continue
    return sorted(records, key=lambda row: row["createdAt"], reverse=True)


def logs(root, job_id):
    path = _folder(root, job_id)
    output = {}
    for name in ("stdout", "stderr"):
        file = path / (name + ".log")
        if file.is_symlink() or file.resolve().parent != path:
            raise ValueError("Linked logs are unsupported.")
        try:
            with file.open("rb") as stream:
                stream.seek(max(0, file.stat().st_size - 32768))
                output[name] = stream.read(32768).decode("utf-8", errors="replace")
        except FileNotFoundError:
            output[name] = ""
    return output


def _save(path, row, **updates):
    row.update(updatedAt=_now(), **updates)
    _write(path / "status.json", row)


def _launch(path, attempt_id):
    flags = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
             if os.name == "nt" else {"start_new_session": True})
    with (path / "stderr.log").open("ab") as errors:
        worker = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), str(path), attempt_id],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
            close_fds=True, **flags)
        Thread(target=worker.wait, daemon=True).start()


def _start(path, row):
    previous = row.get("attemptId")
    if previous:
        _write(path / ("attempt-" + previous + ".json"), row)
    attempt_id = uuid4().hex
    if "investigation" in row or "studyId" in row:
        row["attempts"] = [*row.get("attempts", []), attempt_id]
    _save(path, row, attempt=row.get("attempt", 0) + 1, attemptId=attempt_id,
          queuedAt=_now(), queueRoot=str(path.parent), previousAttemptId=previous, state="queued",
          message="Queued for local execution.",
          exitCode=None)
    try:
        _launch(path, attempt_id)
    except OSError as exc:
        _save(path, row, state="failed", message=f"Could not start local worker. {exc}")
    return row


def submit(root, job_id, configs, yaml_texts, definition_id, *, investigation=None, study=None, workers=1):
    from importlib.metadata import version
    from junctionrl.experiments.config import normalize
    from junctionrl.experiments.local_storage import check_run_headroom
    from junctionrl.experiments.worker_limits import check_worker_limit
    import yaml

    check_worker_limit(workers)
    if workers != 1 and (study is not None or investigation is not None):
        raise ValueError("Use the worker count recorded in the study approval.")
    path = _folder(root, job_id)
    if investigation is not None:
        from junctionrl.gui.completion import validate_context
        validate_context(investigation, definition_id)
        if len(configs) > 2:
            raise ValueError("An investigation supports at most two variants.")
    if not 1 <= len(configs) <= 6 or len(configs) != len(yaml_texts):
        raise ValueError("Expected one YAML document per variant.")
    for config, text in zip(configs, yaml_texts):
        if normalize(yaml.safe_load(text)) != config or config["algorithm"]["device"] != "cpu":
            raise ValueError("This runner requires matching validated CPU configurations.")
    hashes = [_digest(text) for text in yaml_texts]
    if not path.exists():
        check_run_headroom(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _edit(path):
        if (path / "status.json").exists():
            existing = status(root, job_id)
            if existing["state"] == "unreadable":
                raise ValueError(existing["message"])
            if (existing["definitionId"] != definition_id or existing["yamlDigests"] != hashes
                    or existing.get("investigation") != investigation
                    or existing.get("workers", 1) != workers
                    or existing.get("studyId") != (study and study["studyId"])):
                raise ValueError("This job ID already belongs to a different experiment.")
            return existing
        if (path / "study.json").exists():
            raise ValueError("An approved study has no status. Reconcile the existing folder before proceeding.")
        check_run_headroom(path)
        if study is not None:
            if investigation is not None or study["yamlDigests"] != hashes or study["definition"]["definitionId"] != definition_id:
                raise ValueError("Study does not match the approved training files.")
            _write(path / "study.json", dict(plan=study, approvedStudyId=study["studyId"], approvedAt=_now()))
        for i, text in enumerate(yaml_texts, 1):
            with (path / f"variant-{i}.yaml").open("x", encoding="utf-8", newline="") as stream:
                stream.write(text)
        row = dict(id=job_id, definitionId=definition_id, yamlDigests=hashes,
                   packageVersion=version("junctionrl"), target="local",
                   total=len(configs), createdAt=_now(), variant=1, stage="train", results=[])
        if investigation is not None:
            row["investigation"] = investigation.copy()
        if study is not None:
            row["studyId"] = study["studyId"]
        from ..experiments.config import evaluation_protocol

        if any(evaluation_protocol(config["evaluation"]) for config in configs):
            row["reviewedEvaluation"] = True
        if workers != 1:
            row["workers"] = workers
        return _start(path, row)


def _expected(root, job_id, expected_attempt_id):
    row = status(root, job_id)
    if row["state"] == "unreadable":
        raise ValueError(row["message"])
    if row["attemptId"] != expected_attempt_id:
        raise ValueError("The attempt has changed. Refresh and review the current attempt.")
    return row


def cancel(root, job_id, expected_attempt_id):
    path = _folder(root, job_id)
    with _edit(path):
        row = _expected(root, job_id, expected_attempt_id)
        if row["state"] in _ACTIVE:
            (path / ("cancel-" + row["attemptId"])).touch()
        return status(root, job_id)


def recover(root, job_id, expected_attempt_id):
    from importlib.metadata import version
    from junctionrl.experiments.local_storage import check_run_headroom
    from junctionrl.experiments.worker_limits import check_worker_limit
    from junctionrl.gui.job_progress import recording_failure
    path = _folder(root, job_id)
    with _edit(path):
        row = _expected(root, job_id, expected_attempt_id)
        if row["state"] in {"queued", "cancelling"} and "queuedAt" in row and _record(path)["state"] == "queued":
            resume_queue(path.parent)
            return status(root, job_id)
        if row["state"] not in _RETRY:
            raise ValueError("Only cancelled, interrupted or failed jobs can be recovered.")
        if row.get("packageVersion") and row["packageVersion"] != version("junctionrl"):
            raise ValueError("Restore the original JunctionRL version before recovering this job.")
        check_run_headroom(path)
        workers = row.get("workers", 1)
        check_worker_limit(workers)
        if "studyId" in row:
            from junctionrl.study import _check_recovery
            workers = _check_recovery(path, row)
        with _lease(path / ".worker") as free:
            if not free:
                raise ValueError("The previous worker is still stopping.")
            with (_idle_parallel_run(path, row["variant"]) if workers > 1 else nullcontext()):
                blocked = recording_failure(path, row, recheck=True)
                if blocked:
                    raise ValueError(_cap_message(blocked))
                if "investigation" in row:
                    # Recover the private checkpoint, excluding derived display fields.
                    saved = _record(path)
                    saved.update(state=row["state"], message=row["message"])
                    _start(path, saved)
                    return _status(path)
                row.pop("progressInfo", None)
                row.pop("recordingLimit", None)
                return _start(path, row)


def _cap_message(blocked):
    return (f"Recording needs at least {blocked['requiredBytes']} bytes for learner {blocked['policySeed']}. "
            f"The approved cap is {blocked['totalCapBytes']} bytes. "
            "Review available recording space or create a new reviewed copy. Saved checkpoints are preserved.")


@contextmanager
def _idle_parallel_run(path, variant):
    run = path / f"variant-{variant}"
    if run.resolve() != run:
        raise ValueError("Run directory was redirected.")
    with ExitStack() as leases:
        for lock in [run / ".lock", *(run / "policies").glob("*/.lock")]:
            if not lock.exists():
                continue
            if lock.resolve() != lock:
                raise ValueError("Run lock was redirected.")
            if not leases.enter_context(_lease(lock)):
                raise ValueError("The previous training command or learner is still stopping.")
        yield


def _execute(path, row, args, stop):
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8",
               OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               JUNCTIONRL_LOCAL_ATTEMPT=row.get("attemptId", ""))
    parallel = args[0] in {"train", "resume"} and "--workers" in args
    if parallel:
        env["JUNCTIONRL_LOCAL_CANCEL_FILE"] = str(stop)
    with (path / "stdout.log").open("ab") as out, (path / "stderr.log").open("ab") as err:
        heading = f"\n[{_now()}] Attempt {row['attempt']} / variant {row['variant']} / {row['stage']}\n"
        for stream in (out, err):
            stream.write(heading.encode())
            stream.flush()
        with subprocess.Popen([sys.executable, "-m", "junctionrl.cli", *args],
                              stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=env,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
            while child.poll() is None:
                if stop.exists():
                    _save(path, row, state="cancelling", message="Stopping the current command.")
                    if parallel:
                        # Let the actual CLI reap its learners before terminating
                        # the launcher. On Windows the launcher can be a venv shim.
                        try:
                            child.wait(timeout=8)
                            return None
                        except subprocess.TimeoutExpired:
                            pass
                    child.terminate()
                    try:
                        child.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                    return None
                time.sleep(.25)
            return None if parallel and stop.exists() else child.returncode


def _run(path, row):
    from junctionrl.experiments.config import load_config
    from junctionrl.experiments.local_storage import check_run_headroom
    from junctionrl.experiments.worker_limits import check_worker_limit

    workers = row.get("workers", 1)
    if "studyId" in row:
        from junctionrl.study import _check_recovery

        workers = _check_recovery(path, row)
    check_worker_limit(workers)
    stop = path / ("cancel-" + row["attemptId"])
    first = row["total"] + 1 if row["stage"] == "analysis" else row["variant"]
    for i in range(first, row["total"] + 1):
        run = path / f"variant-{i}"
        source = path / f"variant-{i}.yaml"
        if run.resolve() != run or source.resolve() != source:
            raise ValueError("Run or configuration was redirected.")
        check_run_headroom(run)
        if _digest(source.read_bytes().decode("utf-8")) != row["yamlDigests"][i-1]:
            raise ValueError("YAML changed since review. Start a new job.")
        config = load_config(source)
        start = "train" if row["stage"] == "resume" else row["stage"]
        for command in _STAGES[_STAGES.index(start):]:
            manifest = run / "manifest.json"
            if manifest.is_file():
                if _read(manifest)["config"] != config:
                    raise ValueError("Saved manifest differs from the reviewed configuration.")
                if command == "train":
                    command = "resume"
            elif command != "train":
                raise ValueError("Run manifest unavailable. Check the results directory.")
            args = [command, "--run", str(run)]
            if command == "train":
                args.extend(("--config", str(source)))
            if min(workers, len(config["training"]["policy_seeds"])) > 1 and command in {"train", "resume"}:
                args.extend(("--workers", str(workers)))
            _save(path, row, variant=i, stage=command, state="running", message=f"Running {command}.")
            code = None if stop.exists() else _execute(path, row, args, stop)
            if code is None:
                _save(path, row, state="cancelled", message="Cancelled. Saved checkpoints are retained.")
                return
            if code:
                _save(path, row, state="failed", exitCode=code, message=f"{command} exited with {code}. See stderr.")
                return
            if command != "report":
                next_stage = _STAGES[_STAGES.index("train" if command == "resume" else command) + 1]
                _save(path, row, stage=next_stage, message=f"Preparing {next_stage}.")
        # Carry the originating study and successful attempt with a relocated variant.
        _write(run / "job-receipt.json", {
            "schemaVersion": 1, "jobId": row["id"], "definitionId": row["definitionId"],
            "attemptId": row["attemptId"], "previousAttemptId": row.get("previousAttemptId"),
            "variant": i, "target": "local", "packageVersion": row.get("packageVersion"),
            "yamlSha256": row["yamlDigests"][i-1],
        })
        if run.name not in row['results']:
            row['results'].append(run.name)
        if i < row["total"]:
            # Commit the completed result and the next cursor in one atomic write.
            _save(path, row, variant=i+1, stage="train", message=f"Preparing variant {i+1}.")
    if "investigation" in row:
        from junctionrl.gui.completion import finish
        _save(path, row, stage="analysis", state="running", message="Preparing investigation report.")
        finish(path, row, stop)
    else:
        _save(path, row, state="completed", exitCode=0, message="All variants completed.")


def _worker(path, attempt_id):
    # Expand relative or Windows 8.3 parent paths before checking job children.
    path = _folder(path.parent, path.name)
    row = _record(path)
    if row["attemptId"] != attempt_id or row["state"] != "queued":
        return
    if "queuedAt" in row:
        _drain_queue(path.parent)
    else:
        _claim(path, attempt_id)


def _pending(root):
    if not root.is_dir():
        return []
    pending = []
    for entry in root.iterdir():
        if not entry.is_dir():
            continue
        try:
            path = _folder(root, entry.name)
            row = _record(path)
            if row["state"] == "queued" and "queuedAt" in row:
                pending.append((datetime.fromisoformat(row["queuedAt"]), path.name, row["attemptId"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(pending)


def _queue_lock(root):
    path = root / ".queue-worker"
    if path.resolve() != path or path.is_symlink():
        raise ValueError("Local queue lock was redirected.")
    return path


def resume_queue(root):
    """Restart dispatch for already approved pending attempts."""
    root = Path(root).resolve()
    pending = _pending(root)
    if not pending:
        return
    with _lease(_queue_lock(root)) as free:
        if not free:
            return
    _, job_id, attempt_id = pending[0]
    _launch(_folder(root, job_id), attempt_id)


def _drain_queue(root):
    # A competing dispatcher may be exiting after its final empty scan.
    for _ in range(40):
        with _lease(_queue_lock(root)) as free:
            if free:
                while pending := _pending(root):
                    _, job_id, attempt_id = pending[0]
                    if not _claim(_folder(root, job_id), attempt_id):
                        return
                return
        time.sleep(.05)


def _claim(path, attempt_id):
    # Polling an initial queued record can briefly hold the lease.
    for _ in range(40):
        with _lease(path / '.worker') as free:
            if not free:
                time.sleep(.05)
                continue
            row = _record(path)
            if row["attemptId"] != attempt_id or row["state"] != "queued":
                return True
            try:
                if (path / ("cancel-" + attempt_id)).exists():
                    _save(path, row, state="cancelled", message="Cancelled before execution.")
                else:
                    if "queuedAt" in row and row.get("queueRoot") != str(path.parent):
                        raise ValueError("Queued approval belongs to a different workspace.")
                    _save(path, row, state="running", message="Starting local execution.")
                    _run(path, row)
            except Exception as exc:
                _save(path, row, state="failed", message=f"{type(exc).__name__}: {exc}")
            return True
    return False


if __name__ == "__main__":
    _worker(Path(sys.argv[1]), sys.argv[2])
