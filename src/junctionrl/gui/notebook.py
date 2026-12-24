"""Local research notes. Only caller-selected run roots are ever searched."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import stat
from uuid import uuid4

from . import adapter
from .draft_store import Conflict, MAX_BYTES
from .execution import validated


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


class EvidenceError(ValueError):
    """A saved selection no longer has exactly one matching bundle."""


def _hash(path, limit):
    adapter._local(path, path.parent)
    try:
        info = path.stat()
    except FileNotFoundError:
        raise EvidenceError("missing") from None
    _require(stat.S_ISREG(info.st_mode) and info.st_size <= limit, "Invalid or oversized evidence.")
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            limit -= len(block)
            _require(limit >= 0, "Evidence exceeds the reader limit.")
            digest.update(block)
    return digest.hexdigest()


def _job(root):
    path = adapter._local(root / "job-receipt.json", root)
    if not path.exists():
        return None
    _require(path.is_file() and path.stat().st_size <= MAX_BYTES, "Invalid job receipt.")
    receipt = adapter._bounded_json(path)
    _require(isinstance(receipt, dict) and receipt.get("schemaVersion") == 1, "Invalid job receipt.")
    job = {k: receipt[k] for k in ("target", "jobId", "attemptId", "previousAttemptId",
                                   "definitionId", "variant")}
    _require(job["target"] in ("local", "batch") and re.fullmatch("[0-9a-f]{32}", job["jobId"])
             and re.fullmatch("[0-9a-f]{64}", job["definitionId"])
             and type(job["variant"]) is int and 1 <= job["variant"] <= 6, "Invalid job identity.")
    pattern = ("jr-" if job["target"] == "batch" else "") + "[0-9a-f]{32}"
    _require(re.fullmatch(pattern, job["attemptId"]) and
             (job["previousAttemptId"] is None or re.fullmatch(pattern, job["previousAttemptId"])),
             "Invalid attempt identity.")
    return dict(job, receiptSha256=_hash(path, MAX_BYTES))


def cite_decision(root, *, seed, episode, step, interval):
    """Pin one executed part. Episode and step start at one, interval at zero."""
    from .app import source_id

    _require(all(type(n) is int and 0 <= n <= adapter.MAX_SEED
                 for n in (seed, episode, step, interval)) and episode and step,
             "Invalid decision selector.")
    root = Path(root)
    manifest = _hash(root / "manifest.json", adapter._MAX_MANIFEST)
    config = adapter._run_manifest(root)["config"]
    algorithm = config["algorithm"]["name"]
    policies = adapter._local(root / "policies", root)
    policy = adapter._local(policies / str(seed), policies)
    folder = adapter._local(policy / "experience", policy)
    path = folder / adapter._shard_name(f"{algorithm}:{seed}:", episode)
    metadata = _hash(folder / "manifest.json", adapter._MAX_JSON)
    digest = _hash(path, adapter._MAX_COMPRESSED)
    run = adapter.load_episode(root, episode, seed=seed)
    _require(not run["errors"] and step <= len(run["decisions"]), "Decision unavailable.")
    row = run["decisions"][step - 1]
    parts = row["executed"]
    _require(interval < len(parts) and all(type(s) is int and s > 0 for s, _ in parts)
             and sum(s for s, _ in parts) == row["duration_s"], "Invalid executed interval.")
    duration, states = parts[interval]
    _require(isinstance(states, list) and len(states) == 1 and isinstance(states[0], str)
             and states[0], "Invalid junction signal.")
    signal = states[0]
    stages = run["stages"]
    green = None
    if "g" in signal.lower() and "y" not in signal.lower():
        _require(stages.count(signal) == 1, "Unresolved green stage.")
        green = stages.index(signal)
    _require(type(row["action"]) is int and 0 <= row["action"] < len(stages), "Invalid stage.")
    citation = dict(sourceHint=source_id(run), startedAt=run["started_at"], manifestSha256=manifest,
                    artifact=path.relative_to(root).as_posix(), artifactSha256=digest,
                    recordingSha256=metadata, phase="training", algorithm=algorithm, learnerSeed=seed,
                    checkpoint=run["learner"]["checkpoint"],
                    episode=episode, step=step, interval=interval, trafficSeed=row["traffic_seed"],
                    decisionStartSeconds=row["time_s"], decisionDurationSeconds=row["duration_s"],
                    requestedStage=row["action"], signal=signal, greenStage=green,
                    intervalStartSeconds=row["time_s"] + sum(s for s, _ in parts[:interval]),
                    intervalDurationSeconds=duration, job=_job(root))
    citation["citationId"] = sha256(_json(citation).encode()).hexdigest()
    return citation


def resolve(citation, roots):
    """Return the matching root. Never open a path supplied in a citation."""
    _require(isinstance(citation, dict), "Invalid citation.")
    matches = set()
    reason = "missing"
    for candidate in roots:
        try:
            root = Path(candidate).resolve()
            if _hash(root / "manifest.json", adapter._MAX_MANIFEST) != citation.get("manifestSha256"):
                # A timestamp can flag a changed candidate, never verify it.
                if adapter._run_manifest(root)["started_at_utc"] == citation.get("startedAt"):
                    reason = "changed"
                continue
            actual = cite_decision(root, seed=citation["learnerSeed"], episode=citation["episode"],
                                   step=citation["step"], interval=citation["interval"])
            if _json(actual) == _json(citation):
                matches.add(root)
            else:
                reason = "changed"
        except (FileNotFoundError, EvidenceError):
            continue
        except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError,
                RuntimeError):
            reason = "changed"
    if len(matches) != 1:
        raise EvidenceError("ambiguous" if matches else reason)
    return matches.pop()


def _texts(record, fields):
    _require(all(isinstance(record[k], str) and record[k].strip() for k in fields),
             "Expected nonempty text.")


def _validate(entry, roots):
    fields = {"author", "question", "hypothesis", "intendedTest", "uncertainty"}
    required = fields | {"status", "claims", "citations"}
    _require(isinstance(entry, dict) and required <= set(entry) <= required | {"study"},
             "Invalid notebook entry fields.")
    _texts(entry, fields)
    _require(entry["status"] in ("open", "inconclusive", "supported", "contradicted"), "Invalid status.")
    if "study" in entry:
        study = entry["study"]
        _require(isinstance(study, dict) and set(study) == {"draftId", "revision", "definition", "variant"}
                 and isinstance(study["draftId"], str) and re.fullmatch("[a-f0-9-]{36}", study["draftId"])
                 and type(study["revision"]) is int and study["revision"] >= 0, "Invalid study reference.")
        configs, _, _ = validated(study["definition"])
        _require(type(study["variant"]) is int and 1 <= study["variant"] <= len(configs),
                 "Invalid study variant.")
    citations = entry["citations"]
    _require(isinstance(citations, list) and len(citations) <= 32, "Invalid citations.")
    ids = set()
    for citation in citations:
        resolve(citation, roots)
        ids.add(citation["citationId"])
    _require(len(ids) == len(citations), "Duplicate citation.")
    _require(isinstance(entry["claims"], list), "Invalid claims.")
    for claim in entry["claims"]:
        keys = {"text", "kind", "role", "citationIds"}
        _require(isinstance(claim, dict) and keys <= set(claim) <= keys | {"metric"}, "Invalid claim.")
        _texts(claim, ["text"])
        _require(claim["kind"] in ("observed", "reconstructed", "inferred")
                 and claim["role"] in ("supporting", "contrary"), "Invalid claim classification.")
        refs = claim["citationIds"]
        _require(isinstance(refs, list) and refs and all(isinstance(r, str) and r in ids for r in refs),
                 "Unresolved claim citation.")
        if "metric" in claim:
            metric = claim["metric"]
            labels = {"name", "definition", "unit"}
            _require(isinstance(metric, dict) and labels <= set(metric) <= labels | {"value"}
                     and ("value" not in metric or type(metric["value"]) in (int, float)),
                     "Invalid metric.")
            _texts(metric, labels)


def _connect(folder):
    import sqlite3

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = adapter._local(folder / "notebook.sqlite", folder)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS entries (note TEXT, id TEXT PRIMARY KEY, body TEXT NOT NULL)")
    return db


def append(folder, entry, *, roots=(), note_id=None, predecessor=None):
    """Create a thread or extend exactly its current head. Return the saved entry."""
    raw = _json(entry)
    _require(len(raw) <= MAX_BYTES, "Notebook entry exceeds 256 KiB.")
    saved = json.loads(raw)
    _validate(saved, tuple(roots))
    if note_id is None:
        _require(predecessor is None, "New notes cannot have a predecessor.")
        note_id = uuid4().hex
    elif not isinstance(note_id, str) or not isinstance(predecessor, str):
        raise Conflict("Select the latest notebook entry.")
    with closing(_connect(folder)) as db, db:
        # Reserve the writer before reading the head, including across processes.
        db.execute("BEGIN IMMEDIATE")
        last = db.execute("SELECT id FROM entries WHERE note=? ORDER BY rowid DESC LIMIT 1",
                          (note_id,)).fetchone()
        if (last[0] if last else None) != predecessor:
            raise Conflict("Stale notebook predecessor. Reopen the note.")
        saved.update(schemaVersion=1, noteId=note_id, entryId=uuid4().hex, predecessor=predecessor,
                     createdAt=datetime.now(timezone.utc).isoformat())
        db.execute("INSERT INTO entries VALUES (?, ?, ?)", (note_id, saved["entryId"], _json(saved)))
    return saved


def heads(folder):
    """List current entries without reading the cited recordings."""
    with closing(_connect(folder)) as db:
        rows = db.execute("SELECT body FROM entries WHERE rowid IN "
                          "(SELECT MAX(rowid) FROM entries GROUP BY note) ORDER BY rowid DESC")
        entries = (json.loads(body) for body, in rows)
        return [{key: entry[key] for key in ("noteId", "entryId", "question", "status")}
                for entry in entries]


def list_notes(folder):
    """Return note IDs in most recently updated order, even without any open runs."""
    with closing(_connect(folder)) as db:
        return [r[0] for r in db.execute("SELECT note FROM entries GROUP BY note ORDER BY MAX(rowid) DESC")]


def read_note(folder, note_id, *, roots=()):
    """Preserve original entries. Report current evidence availability separately."""
    _require(isinstance(note_id, str) and re.fullmatch("[0-9a-f]{32}", note_id), "Invalid note ID.")
    with closing(_connect(folder)) as db:
        entries = [json.loads(r[0]) for r in db.execute(
            "SELECT body FROM entries WHERE note=? ORDER BY rowid", (note_id,))]
    _require(entries, "Unknown notebook record.")
    roots = tuple(roots)
    checks = {}
    for entry in entries:
        for citation in entry["citations"]:
            key = citation["citationId"]
            if key not in checks:
                try:
                    resolve(citation, roots)
                    checks[key] = "verified"
                except EvidenceError as error:
                    checks[key] = str(error)
    return dict(schemaVersion=1, noteId=note_id, entries=entries, checks=checks)
