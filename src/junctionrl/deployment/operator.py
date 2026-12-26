"""Optional single-job Google Batch operator. No provider activity on import or preview."""

from contextlib import contextmanager
from datetime import datetime, timezone
from functools import wraps
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import budget, build_plan, evidence, journals
from ..experiments.algorithms import REGISTRY
from ..experiments.receipts import _REQUIRED

_ACTIVE = {"QUEUED", "SCHEDULED", "RUNNING"}
_TERMINAL = {"FAILED", "CANCELLED", "SUCCEEDED"}

# Per retrieval, independent of the project-wide storage allowance.
MAX_DOWNLOAD_BYTES = 1_000_000_000
MAX_EXPANDED_BYTES = 4_000_000_000
MAX_ARCHIVE_MEMBERS = 100_000
_MAX_METADATA_BYTES = 64 << 20


def _now():
    return datetime.now(timezone.utc).isoformat()


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _validate(value, pattern, field):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid {field}")
    return value


def _gcloud():
    # CreateProcess does not append .cmd when starting the Windows Cloud SDK.
    executable = "gcloud.cmd" if os.name == "nt" else "gcloud"
    path = shutil.which(executable)
    if not path:
        raise FileNotFoundError(f"Install the Google Cloud CLI and put {executable} on PATH.")
    return path


def _check_training(config, prefix, documents, payloads, *, require_scores=False):
    """Require retained checkpoints and every recording due through the final episode."""
    training = config["training"]
    algorithm = config["algorithm"]["name"]
    required = {prefix + "manifest.json", prefix + "validation.json"}
    if require_scores:
        required.add(prefix + "checkpoint-validation.json")
    histories = {}
    for seed in training["policy_seeds"]:
        policy = f"{prefix}policies/{seed}"
        pointer = documents.get(f"{policy}/latest.json")
        if not isinstance(pointer, dict):
            raise ValueError(f"Missing checkpoint pointer for {policy}")
        final = pointer.get("checkpoint")
        history = pointer.get("history", [final])
        if not isinstance(history, list) or not history or history[-1] != final:
            raise ValueError(f"Inconsistent checkpoint pointer for {policy}")
        histories[seed] = []
        completed = 0
        for name in history:
            match = isinstance(name, str) and re.fullmatch(r"episode-([0-9]+)-[a-zA-Z0-9]+", name)
            if not match or int(match[1]) <= completed:
                raise ValueError(f"Invalid checkpoint history for {policy}")
            completed = int(match[1])
            histories[seed].append((name, completed))
            checkpoint = f"{policy}/checkpoints/{name}"
            required.update({f"{checkpoint}/model.zip", f"{checkpoint}/state.json"})
            if REGISTRY[algorithm].off_policy:
                required.add(f"{checkpoint}/replay.pkl.gz")
        if completed < training["episodes"]:
            raise ValueError(f"Incomplete training for {policy}")
        if "recording" in training:
            every = training["recording"]["every_episodes"]
            required.add(f"{policy}/experience/manifest.json")
            if completed // every > len(payloads):
                raise ValueError(f"Missing recording payload for {policy}")
            for number in range(every, completed + 1, every):
                key = _digest(f"{algorithm}:{seed}:{number}")
                if f"{policy}/experience/{key}.episode" not in payloads:
                    raise ValueError(f"Missing recording payload for {policy} episode {number}")
    if not required <= payloads:
        raise ValueError(f"Missing training payload at {prefix or 'results'}")
    return histories


def _check_task(task, row, documents, payloads):
    base = f"task-{task['id']}"
    if (documents.get(f"{base}/result.json") != row or row.get("kind") != task["kind"]
            or not isinstance(row.get("result"), dict) or not row["result"]):
        raise ValueError(f"Missing or inconsistent task receipt for {base}")
    if task["kind"] == "collect":
        scenario = task["settings"]["scenario"]
        required = {f"{base}/data/manifest.json"}
        for seed in task["seeds"]["collection"]:
            key = _digest(f"{scenario}:{seed}")
            required.add(f"{base}/data/{key}.episode")
    elif task["kind"] == "train":
        return _check_training(task["config"], f"{base}/run/", documents, payloads)
    else:
        required = {f"task-{task['train_task']}/run/{file}"
                    for file in _REQUIRED | {"report-checksums.json"}}
    if not required <= payloads:
        raise ValueError(f"Missing task payload for {base}")


def _check_results(inputs, documents, hashes, payloads=None):
    if "sweep.json" in inputs:
        plan = json.loads(inputs["plan.json"])["resolved"]
        summary = documents.get("summary.json")
        if documents.get("sweep.json") != plan or not isinstance(summary, dict):
            raise ValueError("Missing or mismatched sweep results")
        tasks = plan["tasks"]
        rows = summary.get("tasks")
        if (summary.get("counts") != {"complete": len(tasks), "failed": 0, "blocked": 0}
                or not isinstance(rows, list) or len(rows) != len(tasks)
                or any(not isinstance(row, dict) or row.get("status") != "complete"
                       or row.get("id") != task["id"] for row, task in zip(rows, tasks))):
            raise ValueError("Incomplete sweep summary")
        evaluated = {task["train_task"] for task in tasks if task["kind"] == "evaluate"}
        for task, row in zip(tasks, rows):
            histories = _check_task(task, row, documents, payloads or set())
            if task["kind"] == "train":
                prefix = f"task-{task['id']}/run/"
                reported = task["id"] in evaluated
                if reported:
                    evidence.check_report_checksums(prefix, documents, hashes)
                evidence.check_training_evidence(task["config"], prefix, documents, histories, reported=reported)
    else:
        evidence.check_report_checksums("", documents, hashes)
        config = json.loads(inputs["plan.json"])["resolved"]
        histories = _check_training(config, "", documents, payloads or set(), require_scores=True)
        evidence.check_training_evidence(config, "", documents, histories, reported=True)


class _LimitedTarStream:
    """Count all inflated bytes, including tar headers, padding and gzip tails."""

    def __init__(self, source):
        self.source = source
        self.remaining = MAX_EXPANDED_BYTES

    def read(self, size):
        data = self.source.read(min(size, self.remaining + 1))
        if len(data) > self.remaining:
            raise ValueError("Expanded archive exceeds byte limit")
        self.remaining -= len(data)
        return data


class _BoundedInfo(tarfile.TarInfo):
    def _proc_member(self, archive):
        # Patched Python versions may bypass frombuf(). Check at dispatch,
        # before tarfile reads a GNU long name, sparse map or PAX body.
        if self.size < 0 or self.type == tarfile.GNUTYPE_SPARSE:
            raise ValueError("Unsupported archive member")
        if not (self.isfile() or self.isdir()) and self.size > 1024 * 1024:
            raise ValueError("Oversized tar extension")
        return super()._proc_member(archive)


@contextmanager
def _bounded_archive(path):
    with gzip.open(path, "rb") as source:
        stream = _LimitedTarStream(source)
        with tarfile.open(fileobj=stream, mode="r|", tarinfo=_BoundedInfo) as archive:
            yield archive
        # Check the gzip trailer even if tar found its end marker early.
        while stream.read(1024 * 1024):
            pass


_RESULT_METADATA = re.compile(
    r"(?:task-[^/]+/run/)?(?:manifest|validation|checkpoint-validation|evaluation|report|report-checksums)\.json"
    r"|(?:task-[^/]+/run/)?policies/\d+/(?:latest|checkpoints/episode-[0-9]+-[a-zA-Z0-9]+/state)\.json"
    r"|task-[^/]+/result\.json|(?:sweep|summary)\.json"
)
_REPORT_PATH = re.compile(r"(?:task-[^/]+/run/)?([^/]+)")


def _unique_json_object(items):
    value = dict(items)
    if len(value) != len(items):
        raise ValueError("Duplicate field in Batch evidence")
    return value


class _ArchiveReader:
    """Hash the exact stored bytes consumed by the gzip reader."""

    def __init__(self, source):
        self.source = source
        self.digest = sha256()
        self.remaining = MAX_DOWNLOAD_BYTES

    def read(self, size):
        data = self.source.read(min(size, self.remaining + 1))
        if len(data) > self.remaining:
            raise ValueError("Archive exceeds transfer limit")
        self.remaining -= len(data)
        self.digest.update(data)
        return data


def verify_archive(source, inputs, attempt):
    """Verify and hash an open binary Batch archive from its current position."""
    expected = {**inputs, "exit-code.txt": "0\n", "attempt-id.txt": attempt + "\n"}
    documents, hashes = {}, {}
    found = set()
    payloads = set()
    reader = _ArchiveReader(source)
    with _bounded_archive(reader) as archive:
        metadata_bytes = payload_bytes = 0
        for count, item in enumerate(archive, start=1):
            if count > MAX_ARCHIVE_MEMBERS:
                raise ValueError("Archive exceeds member limit")
            payload_bytes += item.size
            if item.size < 0 or item.issparse() or payload_bytes > MAX_EXPANDED_BYTES:
                raise ValueError("Unsupported or oversized archive payload")
            name = item.name.removeprefix("./")
            if not (item.isfile() or item.isdir()) or ".." in name.split("/") or (
                name.startswith("/") or "\\" in name or ":" in name
            ):
                raise ValueError("Unsafe archive member")
            if not item.isfile():
                continue
            if name in found:
                raise ValueError("Duplicate archive member")
            found.add(name)
            key = name.removeprefix("results/") if name.startswith("results/") else None
            if item.size and key is not None:
                payloads.add(key)
            if name in expected:
                data = expected[name].encode("utf-8")
                if item.size != len(data) or archive.extractfile(item).read() != data:
                    raise ValueError(f"Archive differs from reviewed job at {name}")
            elif key is not None and _RESULT_METADATA.fullmatch(key):
                metadata_bytes += item.size
                if metadata_bytes > _MAX_METADATA_BYTES:
                    raise ValueError("Oversized result metadata")
                data = archive.extractfile(item).read()
                try:
                    documents[key] = json.loads(data, object_pairs_hook=_unique_json_object)
                except (UnicodeError, RecursionError) as exc:
                    raise ValueError(f"Malformed Batch metadata at {key}") from exc
                hashes[key] = sha256(data).hexdigest()
            elif key is not None and item.size:
                match = _REPORT_PATH.fullmatch(key)
                if match and evidence.report_filename(match[1]):
                    digest = sha256()
                    stream_data = archive.extractfile(item)
                    for chunk in iter(lambda: stream_data.read(1024 * 1024), b""):
                        digest.update(chunk)
                    hashes[key] = digest.hexdigest()
    if not expected.keys() <= found:
        raise ValueError("Incomplete Batch results")
    _check_results(inputs, documents, hashes, payloads)
    return reader.digest.hexdigest()


def _check_archive(path, inputs, attempt):
    with path.open("rb") as source:
        return verify_archive(source, inputs, attempt)


def _exclusive(action):
    """Keep the journal readable while one operator owns the entire CLI action."""
    @wraps(action)
    def guarded(self, *args, **kwargs):
        journal = self.journal.resolve()
        # Closing releases the OS lock, even on process exit. Keep the file
        # in place so concurrent openers always lock the same object.
        with journal.with_name(journal.name + ".lock").open("a+b") as lock:
            lock.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ValueError("Batch journal busy. Reopen the current attempt.") from exc
            return action(self, *args, **kwargs)
    return guarded


_LEGACY_REVIEW = "Prepare a new Batch review with storage safeguards before submitting."


def has_storage_guard(review):
    """Recognize the guarded recipe format without changing pinned review bytes."""
    resources = json.loads(review["files"]["plan.json"]).get("resources")
    return isinstance(resources, dict) and "minimum_free_bytes" in resources


def supersedable_review(receipt):
    """A legacy review with no active or successful work can get a new recipe."""
    return (receipt["state"] in {"PREPARED", "FAILED", "CANCELLED"}
            and not has_storage_guard(receipt["review"]))


def _check_exposure(workspace, review):
    """A restored workspace can contain pre-ledger attempts on other targets."""
    definition = review.get("definition_id")
    root = workspace / "batch"
    if definition is None or not journals.exists(root, directory=True):
        return
    for folder in journals.folders(root):
        _, history = journals.open_job(folder)
        for entry in history:
            if (entry["review"]["definition_id"] == definition and entry["state"] != "PREPARED"
                    and not budget.reserved(workspace, entry["review_sha256"])):
                raise ValueError("Missing Batch commitment.")
        latest = history[-1]
        remote = latest["review"]
        scope = ("definition_id", "variant", "project", "region", "bucket")
        if (remote["job_id"] != review["job_id"] and not has_storage_guard(remote)
                and not supersedable_review(latest)
                and all(remote.get(key) == review.get(key) for key in scope)):
            raise ValueError("Existing Batch work must be reconciled before a new review can run.")


def allowance(workspace, receipt, prior=()):
    """Shared decision for Workbench review, direct Python and submission."""
    view = budget.view(workspace, receipt["review"], receipt["review_sha256"])
    if receipt["state"] != "PREPARED":
        view.update(allowed=False, approval=None)
        view.pop("can_reconcile_locally", None)
    elif not has_storage_guard(receipt["review"]):
        view.update(allowed=False, approval=None, reason=_LEGACY_REVIEW)
    elif view["allowed"]:
        import sqlite3
        try:
            _check_exposure(workspace, receipt["review"])
            if any(not budget.reserved(workspace, r["review_sha256"]) for r in prior):
                raise ValueError("Missing prior attempt commitment.")
        except (OSError, ValueError, KeyError, TypeError, IndexError, sqlite3.Error):
            view.update(allowed=False, approval=None, committed=None, remaining=None,
                        reason="Cannot verify prior Batch spending for this study.")
    return view


class BatchOperator:
    """One local SQLite journal per logical job. Each retry needs a new review.

    The default transport invokes gcloud on explicit operator actions only.
    Use a trusted local journal. Keep it outside the export and result folders.
    """

    def __init__(self, journal, *, run=None, workspace=None):
        # Bind aliases (including Windows short names and junctions) to the
        # actual journal before choosing a ledger or deriving a lock path.
        self.journal = Path(journal).resolve()
        journals.exists(self.journal)  # Reject multi-link files without a unique owner.
        folder = self.journal.parent
        self.workspace = folder if workspace is None else Path(workspace).resolve()
        # A Workbench receipt always belongs to its enclosing workspace, even
        # when the operator is reopened directly from Python.
        if folder.parent.name.casefold() == "batch" and re.fullmatch("[0-9a-f]{64}", folder.name, re.I):
            if workspace is not None and self.workspace != folder.parent.parent:
                raise ValueError("Batch journal belongs to a different workspace.")
            self.workspace = folder.parent.parent
        self.run = run
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS attempts (id TEXT PRIMARY KEY, receipt TEXT)")

    @contextmanager
    def _db(self):
        # Loading Python's SQLite DLL first can prevent Windows libsumo loading.
        # Evidence inspection and archive validation do not use a journal.
        import sqlite3
        db = sqlite3.connect(self.journal)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    @staticmethod
    def _read(db):
        row = db.execute("SELECT receipt FROM attempts ORDER BY rowid DESC LIMIT 1").fetchone()
        return json.loads(row[0]) if row else None

    def current(self):
        """Last known state. This never polls, cancels or resubmits a job."""
        with self._db() as db:
            return self._read(db)

    def history(self):
        """Return the latest receipt of each attempt in creation order."""
        with self._db() as db:
            return [json.loads(row[0]) for row in db.execute(
                "SELECT receipt FROM attempts ORDER BY rowid"
            )]

    def budget(self):
        """Read the current attempt's allowance without staging or contacting Batch."""
        history = self.history()
        if not history:
            raise ValueError("Prepare a Batch attempt first.")
        return allowance(self.workspace, history[-1], history[:-1])

    def prepare(self, config, *, project, region, bucket, image, service_account,
                workers=1, definition_id=None, variant=None, resources=None):
        """Prepare the first attempt and return the exact inputs for operator review."""
        _validate(project, r"[a-z][a-z0-9-]{4,28}[a-z0-9]", "project ID")
        _validate(region, r"[a-z]+-[a-z]+[0-9]+", "region")
        _validate(bucket, r"[a-z0-9][a-z0-9_-]{1,61}[a-z0-9]", "bucket")
        _validate(service_account, r"[a-z0-9-]+@[a-z0-9-]+\.iam\.gserviceaccount\.com", "service account")
        _validate(image, r"[a-z0-9-]+\.pkg\.dev/(?:[a-z0-9_-]+/){2,}[a-z0-9_.-]+@sha256:[0-9a-f]{64}", "image digest")
        if definition_id is not None or variant is not None:
            _validate(definition_id, r"[a-zA-Z0-9_.:-]{1,128}", "definition ID")
            if type(variant) is not int or variant < 1 or "tasks" in config:
                raise ValueError("Select a one-based variant of an explicit study")
        options = {} if resources is None else resources
        if not isinstance(options, dict) or options.keys() - {
            "estimated_wall_seconds", "estimated_output_bytes", "minimum_free_bytes",
        }:
            raise ValueError("Invalid resource estimates or reserve.")
        files = build_plan(config, target="batch", workers=workers, **options)
        job = json.loads(files.pop("job.json"))
        spec = job["taskGroups"][0]["taskSpec"]
        spec["volumes"][0]["gcs"]["remotePath"] = bucket
        spec["runnables"][0]["container"]["imageUri"] = image
        job["allocationPolicy"]["serviceAccount"]["email"] = service_account
        review = dict(job_id=uuid4().hex, project=project, region=region, bucket=bucket,
                      files=files, job=job, definition_id=definition_id, variant=variant)
        with self._db() as db:
            if self._read(db):
                raise ValueError("This job already exists. Reopen the journal.")
            return self._create(db, review, None)

    @staticmethod
    def _create(db, review, predecessor):
        attempt = "jr-" + uuid4().hex
        review.update(attempt=attempt, predecessor=predecessor)
        spec = review["job"]["taskGroups"][0]["taskSpec"]
        spec["environment"]["variables"]["JUNCTIONRL_RUN_ID"] = attempt
        review["job"]["labels"] = {"junctionrl-attempt": attempt}
        receipt = dict(review=review, review_sha256=_digest(json.dumps(review, sort_keys=True)),
                       state="PREPARED", updated=_now(), provider_state=None,
                       provider_observed_at=None)
        db.execute("INSERT INTO attempts VALUES (?, ?)", (attempt, json.dumps(receipt)))
        return receipt

    @_exclusive
    def reconcile(self, attempt):
        """Release an interrupted reservation only if staging never started."""
        receipt = self.current()
        if (not receipt or receipt["state"] != "PREPARED"
                or receipt["review"]["attempt"] != attempt):
            raise ValueError("Only the current unstaged Batch attempt can be reconciled locally.")
        digest = receipt["review_sha256"]
        # Require both proofs. A ledger restored independently of a STAGING
        # journal may carry a marker from before an upload actually began.
        released = budget._release_unstaged(self.workspace, receipt["review"], digest)
        if not released and budget.reserved(self.workspace, digest):
            raise ValueError("Staging cannot be ruled out. Keep the reservation and inspect the job history.")
        return receipt

    @_exclusive
    def retry(self, attempt):
        """Prepare a successor after failure, cancellation or interrupted staging."""
        # Scan siblings before taking the SQLite write lock on our own journal.
        current = self.current()
        if current:
            _check_exposure(self.workspace, current["review"])
        with self._db() as db:
            last = self._read(db)
            if (not last or last != current or last["review"]["attempt"] != attempt
                    or last["state"] not in {"FAILED", "CANCELLED", "STAGING"}):
                raise ValueError("Retry requires a failed, cancelled or interrupted upload attempt")
            if not has_storage_guard(last["review"]):
                raise ValueError(_LEGACY_REVIEW)
            if not budget.reserved(self.workspace, last["review_sha256"]):
                raise ValueError("Prior attempt cost is unknown.")
            allowance = budget.view(self.workspace, last["review"], last["review_sha256"])
            if not allowance["enabled"] or allowance["remaining"] in (None, "0"):
                raise ValueError("Cloud spending is disabled or no verified allowance remains.")
            return self._create(db, last["review"], attempt)

    def _update(self, receipt, **changes):
        with self._db() as db:
            if self._read(db) != receipt:
                raise ValueError("Stale receipt. Reopen the current attempt.")
            receipt.update(changes, updated=_now())
            db.execute("UPDATE attempts SET receipt=? WHERE id=?",
                       (json.dumps(receipt), receipt["review"]["attempt"]))
        return receipt

    def _call(self, review, *args):
        command = _gcloud() if self.run is None else "gcloud"
        return (subprocess.run if self.run is None else self.run)(
            [command, *args, "--project=" + review["project"], "--quiet"],
            check=True, capture_output=True, text=True, timeout=120
        ).stdout

    def _job(self, review, action, *args):
        return self._call(review, "batch", "jobs", action, review["attempt"],
                          "--location=" + review["region"], "--format=json", *args)

    @_exclusive
    def submit(self, approved_sha256):
        """Stage once. Any ambiguous submission must be reconciled by polling."""
        receipt = self.current()
        if not receipt or receipt["state"] != "PREPARED":
            raise ValueError("Approval must match the pending review")
        review = receipt["review"]
        digest = receipt["review_sha256"]
        if _digest(json.dumps(review, sort_keys=True)) != digest:
            raise ValueError("Review has changed")
        if not has_storage_guard(review):
            raise ValueError(_LEGACY_REVIEW)
        allowance = self.budget()
        if not allowance["allowed"] or allowance["approval"] != approved_sha256:
            raise ValueError("Approval must match the pending review and current cloud budget.")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name, data in review["files"].items():
                (root / name).write_bytes(data.encode("utf-8"))
            job = root / "job.json"
            job.write_text(json.dumps(review["job"]), encoding="utf-8")
            if self.run is None:
                _gcloud()
            # Commit exposure before the first possible transfer, including uncertain outcomes.
            budget.reserve(self.workspace, review, digest, approved_sha256, unstaged=True)
            self._update(receipt, state="STAGING", approved_sha256=approved_sha256,
                         approved_budget=allowance)
            try:
                budget.recheck(self.workspace, digest, approved_sha256, start_staging=True)
                self._call(review, "storage", "cp", "--if-generation-match=0",
                           *(str(root / name) for name in review["files"]),
                           f"gs://{review['bucket']}/runs/{review['attempt']}/")
                self._update(receipt, state="SUBMISSION_UNKNOWN")
                budget.recheck(self.workspace, digest, approved_sha256)
            except (OSError, subprocess.SubprocessError, ValueError):
                self._update(receipt, state="FAILED", failure="staging")
                raise
            self._job(review, "submit", "--config=" + str(job))
        return self._refresh()

    @_exclusive
    def refresh(self):
        """Poll the recorded namespace. On a transport error the previous receipt survives."""
        return self._refresh()

    def _refresh(self):
        receipt = self.current()
        if not receipt or receipt["state"] in {"PREPARED", "STAGING"} | _TERMINAL:
            return receipt
        review = receipt["review"]
        job = json.loads(self._job(review, "describe"))
        if not isinstance(job, dict) or not isinstance(job.get("status"), dict):
            raise ValueError("Missing Batch status")
        state = job["status"].get("state")
        if not isinstance(job.get("labels"), dict) or job["labels"].get("junctionrl-attempt") != review["attempt"]:
            raise ValueError("Batch job does not match this attempt")
        if not isinstance(state, str) or state not in _ACTIVE | _TERMINAL | {"CANCELLATION_IN_PROGRESS"}:
            raise ValueError("Unknown Batch state")
        # A late active observation is evidence of contact, but must not
        # re-enable cancellation while an accepted cancellation is pending.
        pending = receipt["state"] in {"CANCEL_REQUESTED", "CANCELLATION_IN_PROGRESS"}
        observed = _now()
        return self._update(receipt, state=receipt["state"] if pending and state in _ACTIVE else state,
                            provider_state=state, provider_observed_at=observed)

    @_exclusive
    def cancel(self, attempt):
        receipt = self.current()
        if not receipt or receipt["review"]["attempt"] != attempt or receipt["state"] not in _ACTIVE:
            raise ValueError("Only the current active attempt can be cancelled")
        if self.run is None:
            _gcloud()
        self._update(receipt, state="CANCEL_UNCERTAIN", cancel_outcome="unknown")
        try:
            self._job(receipt["review"], "cancel")
        except (OSError, subprocess.CalledProcessError):
            self._update(receipt, state="CANCEL_FAILED", cancel_outcome="command failed")
            raise
        self._update(receipt, state="CANCEL_REQUESTED", cancel_outcome="accepted")
        return self._refresh()

    def _object_version(self, review, uri):
        """Bind the download to the exact generation whose stored size was checked."""
        try:
            raw = self._call(review, "storage", "objects", "describe", uri, "--raw", "--format=json")
            info = json.loads(raw)
            size, generation = str(info["size"]), str(info["generation"])
        except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError, RecursionError):
            raise ValueError("Cannot verify archive size and generation") from None
        if not all(re.fullmatch(r"[1-9][0-9]{0,19}", field) for field in (size, generation)):
            raise ValueError("Invalid archive size or generation")
        if int(size) > MAX_DOWNLOAD_BYTES:
            raise ValueError("Archive exceeds transfer limit")
        return generation, int(size)

    @_exclusive
    def retrieve(self, attempt, archive, destination):
        """Fetch a successful run's archive into a fresh directory. Record its digest and source version."""
        _validate(archive, r"artifacts-[0-9a-f]{32}\.tar\.gz", "archive name")
        receipt = self.current()
        if not receipt or receipt["review"]["attempt"] != attempt or receipt["state"] != "SUCCEEDED":
            raise ValueError("Select the current successful attempt")
        review = receipt["review"]
        uri = f"gs://{review['bucket']}/runs/{attempt}/{archive}"
        root = Path(destination)
        generation = expected_size = None
        if self.run is None:
            generation, expected_size = self._object_version(review, uri)
            uri = f"{uri}#{generation}"
            if shutil.disk_usage(root.parent).free < expected_size:
                raise ValueError("Insufficient space for archive download")
        # Never replace a verified source silently, even for identical bytes.
        if receipt.get("archive_generation") is not None and (
                receipt["archive_generation"] != generation or receipt["archive"] != archive):
            raise ValueError("Archive object or generation differs from the previous retrieval")
        root.mkdir()
        with TemporaryDirectory(dir=root) as folder:
            path = Path(folder) / archive
            # Existing injected transports only implement plain cp. The SDK
            # must preserve stored bytes even for objects tagged as gzip.
            flags = ("--do-not-decompress",) if expected_size is not None else ()
            self._call(review, "storage", "cp", uri, str(path), *flags)
            size = path.stat().st_size
            if not 0 < size <= MAX_DOWNLOAD_BYTES or expected_size not in (None, size):
                raise ValueError("Downloaded archive size is outside the verified bounds")
            digest = _check_archive(path, review["files"], attempt)
            if receipt.get("archive_sha256", digest) != digest:
                raise ValueError("Result archive differs from the previous retrieval")
            path.rename(root / archive)
            self._update(receipt, archive_sha256=digest, archive=archive, archive_generation=generation)
        return root / archive
