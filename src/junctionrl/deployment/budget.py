"""Workspace operator controls and durable gross commitments for experimental Batch.

All money is stored as integer millionths. The transaction ends before any upload.
An ambiguous, cancelled or completed attempt still counts against the investigation.
"""
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import stat
from uuid import uuid4


def _money(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,6})?", value):
        raise ValueError("Use a nonnegative decimal string with at most six fractional digits.")
    whole, _, fraction = value.partition(".")
    return int(whole) * 1_000_000 + int(fraction.ljust(6, "0"))


def _format(units):
    if units is None:
        return None
    if type(units) is not int or units < 0:
        raise ValueError("Unknown cloud exposure.")
    whole, fraction = divmod(units, 1_000_000)
    return f"{whole}.{fraction:06d}".rstrip("0").rstrip(".")


def _currency(value):
    if value not in ("EUR", "GBP", "USD"):
        raise ValueError("Choose a supported billing currency (EUR, GBP or USD).")
    return value


def _check_file(file):
    try:
        info = file.lstat()
    except FileNotFoundError:
        return
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Unsafe cloud budget file.")


@contextmanager
def _ledger(workspace):
    # Delay importing SQLite for compatibility with in-process SUMO on Windows.
    import sqlite3
    root = Path(workspace)
    root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink() or getattr(root.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Use a trusted local workspace for the cloud budget.")
    path = root / "cloud-budget.sqlite"
    for suffix in ("", "-journal", "-shm", "-wal"):
        _check_file(path.with_name(path.name + suffix))
    try:
        db = sqlite3.connect(path)
        try:
            with db:
                # Serialize settings changes, reviews and reservations across processes.
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM sqlite_master").fetchone():
                    db.execute("CREATE TABLE settings (id INTEGER PRIMARY KEY, enabled INTEGER, "
                               "currency TEXT, cap INTEGER, revision INTEGER)")
                    db.execute("INSERT INTO settings VALUES (1, 0, 'EUR', 0, 0)")
                    db.execute("CREATE TABLE quotes (digest TEXT PRIMARY KEY, currency TEXT, "
                               "amount INTEGER, assumptions TEXT, token TEXT)")
                    db.execute("CREATE TABLE commitments (attempt TEXT PRIMARY KEY, investigation TEXT, "
                               "digest TEXT UNIQUE, currency TEXT, amount INTEGER, approval TEXT, revision INTEGER)")
                db.execute("CREATE TABLE IF NOT EXISTS unstaged (digest TEXT PRIMARY KEY)")
                yield db
        finally:
            db.close()
    except sqlite3.Error as exc:
        raise ValueError("Cannot verify cloud spending. Check the workspace budget ledger.") from exc


def _settings(db):
    row = db.execute(
        "SELECT enabled, currency, cap, revision FROM settings WHERE id=1").fetchone()
    if row is None:
        raise ValueError("Missing cloud spending settings.")
    enabled, currency, cap, revision = row
    if (type(enabled) is not int or enabled not in (0, 1) or type(cap) is not int
            or not 0 <= cap < 10**18 or type(revision) is not int or revision < 0):
        raise ValueError("Invalid cloud spending settings.")
    return dict(enabled=bool(enabled), currency=_currency(currency), limit=_format(cap), revision=revision)


def read(workspace):
    """Return the operator setting. A new workspace has spending off and a zero cap."""
    try:
        with _ledger(workspace) as db:
            return _settings(db)
    except (OSError, ValueError):
        return _disabled()


def _disabled():
    return dict(enabled=False, currency="EUR", limit="0", revision=0)


def configure(workspace, *, enabled, currency, limit, expected_revision=None):
    """Operator only. Saving settings invalidates pending approvals and never submits."""
    if type(enabled) is not bool:
        raise ValueError("Allow cloud spending must be a Boolean.")
    values = (enabled, _currency(currency), _money(limit))
    with _ledger(workspace) as db:
        saved = _settings(db)
        if expected_revision is not None and (
                type(expected_revision) is not int or expected_revision != saved["revision"]):
            raise ValueError("Cloud settings changed. Reopen them before saving.")
        db.execute("UPDATE settings SET enabled=?, currency=?, cap=?, revision=revision+1 WHERE id=1", values)
        return _settings(db)


def quote(workspace, *, review_sha256, currency, amount, assumptions):
    """Operator only. Record a gross estimate for one exact attempt before credits."""
    if not isinstance(review_sha256, str) or not re.fullmatch("[0-9a-f]{64}", review_sha256):
        raise ValueError("Expected a Batch review SHA-256.")
    if not isinstance(assumptions, str) or not assumptions.strip() or len(assumptions) > 2000:
        raise ValueError("Describe the gross estimate assumptions in 1 to 2000 characters.")
    units = _money(amount)
    if not units:
        raise ValueError("A billable attempt needs a positive gross estimate.")
    with _ledger(workspace) as db:
        if _currency(currency) != _settings(db)["currency"]:
            raise ValueError("Use the configured billing currency.")
        if db.execute("SELECT 1 FROM commitments WHERE digest=?", (review_sha256,)).fetchone():
            raise ValueError("A committed estimate cannot be changed.")
        db.execute("INSERT OR REPLACE INTO quotes VALUES (?,?,?,?,?)",
                   (review_sha256, currency, units, assumptions.strip(), uuid4().hex))


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _scope(review):
    if review.get("definition_id") is None:
        return "job:" + review["job_id"]
    return "study:" + review["definition_id"]


def _view(db, review, digest):
    if _digest(review) != digest:
        raise ValueError("Batch review has changed.")
    settings = _settings(db)
    currency, cap = settings["currency"], _money(settings["limit"])
    quote_row = db.execute("SELECT currency, amount, assumptions, token FROM quotes WHERE digest=?",
                           (digest,)).fetchone()
    price_currency, estimate, assumptions, token = quote_row or (None, None, None, None)
    entries = db.execute("SELECT currency, amount FROM commitments WHERE investigation=?", (_scope(review),))
    committed = 0
    for code, amount in entries:
        if code != currency or type(amount) is not int or amount <= 0:
            committed = None
            break
        committed += amount
    remaining = None if committed is None else max(0, cap - committed)
    if price_currency != currency or type(estimate) is not int or estimate <= 0:
        estimate = None
    reason = None
    if db.execute("SELECT 1 FROM commitments WHERE attempt=?", (review["attempt"],)).fetchone():
        reason = "This attempt is already committed. Reopen the current receipt."
    elif not settings["enabled"]:
        reason = "Cloud spending is off."
    elif cap == 0:
        reason = "The cloud spending limit is zero."
    elif remaining is None:
        reason = "Cannot assess existing commitments in this billing currency."
    elif estimate is None:
        reason = "A gross estimate in the billing currency is required."
    elif estimate > remaining:
        reason = "The estimated gross cost exceeds the remaining allowance."
    result = dict(settings, estimated=_format(estimate), assumptions=assumptions,
                  committed=_format(committed), remaining=_format(remaining),
                  allowed=reason is None, reason=reason)
    result["approval"] = _digest([digest, token, result]) if reason is None else None
    if db.execute("SELECT 1 FROM unstaged WHERE digest=?", (digest,)).fetchone():
        result["can_reconcile_locally"] = True
    return result


def view(workspace, review, review_sha256):
    """Review the current available allowance without reserving funds."""
    try:
        with _ledger(workspace) as db:
            return _view(db, review, review_sha256)
    except (ValueError, OSError):
        return dict(_disabled(), estimated=None, assumptions=None, committed=None, remaining=None,
                    allowed=False, approval=None, reason="Cannot verify the cloud budget or review.")


def reserved(workspace, review_sha256):
    """Check whether an existing receipt has a corresponding commitment."""
    with _ledger(workspace) as db:
        return db.execute("SELECT 1 FROM commitments WHERE digest=?", (review_sha256,)).fetchone() is not None


def reserve(workspace, review, review_sha256, approval, *, unstaged=False):
    """Commit once before staging. Revalidate approval and allowance atomically."""
    with _ledger(workspace) as db:
        current = _view(db, review, review_sha256)
        if not current["allowed"]:
            raise ValueError(current["reason"])
        if not isinstance(approval, str) or approval != current["approval"]:
            raise ValueError("Cloud approval is missing or stale. Review the current budget.")
        db.execute("INSERT INTO commitments VALUES (?,?,?,?,?,?,?)",
                   (review["attempt"], _scope(review), review_sha256, current["currency"],
                    _money(current["estimated"]), approval, current["revision"]))
        if unstaged:
            db.execute("INSERT INTO unstaged VALUES (?)", (review_sha256,))


def _release_unstaged(workspace, review, digest):
    """Called only with the journal lease and proof that staging never began."""
    if _digest(review) != digest:
        raise ValueError("Batch review has changed.")
    with _ledger(workspace) as db:
        released = db.execute(
            "DELETE FROM commitments WHERE digest=? AND attempt=? AND investigation=? "
            "AND digest IN (SELECT digest FROM unstaged)",
            (digest, review["attempt"], _scope(review)),
        ).rowcount
        if released:
            db.execute("DELETE FROM unstaged WHERE digest=?", (digest,))
            # A previously approved digest must stay stale after recovery.
            db.execute("UPDATE quotes SET token=? WHERE digest=?", (uuid4().hex, digest))
        return bool(released)


def recheck(workspace, review_sha256, approval, *, start_staging=False):
    """Re-read the switch and detect settings changes between staging and submission."""
    with _ledger(workspace) as db:
        settings = _settings(db)
        row = db.execute("SELECT approval, revision FROM commitments WHERE digest=?", (review_sha256,)).fetchone()
        if not settings["enabled"] or row != (approval, settings["revision"]):
            raise ValueError("Cloud spending is off or approval has changed since reservation.")
        if start_staging:
            db.execute("DELETE FROM unstaged WHERE digest=?", (review_sha256,))
