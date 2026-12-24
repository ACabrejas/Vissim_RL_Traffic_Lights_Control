"""One-use local investigations. Reading a record never submits or retries work."""
from contextlib import closing
from copy import deepcopy
import json
import re
from uuid import NAMESPACE_URL, uuid4, uuid5

from . import draft_store, execution, notebook, research_agent, runner


_PREVIEW = {"noteId", "entryId", "draftId", "token", "alternative", "metric", "reviewer", "target"}
_FIELDS = {"preview": _PREVIEW, "propose": {"planId"}, "run": {"planId", "confirm"},
           "decide": {"id", "revision", "decision", "reviewer", "reason"},
           "detail": {"id"}, "commentary": {"id"}}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _connect(server):
    db = notebook._connect(server.notebook)
    db.execute("CREATE TABLE IF NOT EXISTS investigations (id TEXT PRIMARY KEY, plan TEXT, detail TEXT)")
    return db


def _save(db, item):
    detail = {k: v for k, v in item.items() if k != "plan"}
    db.execute("UPDATE investigations SET detail=? WHERE id=?", (notebook._json(detail), item["id"]))


def _preview(server, db, data):
    from .research_plan import make_plan

    _require(data["target"] == "local", "Only local investigations are supported.")
    plan = make_plan(server, data)
    key = plan["planId"]
    _require(re.fullmatch("[a-f0-9]{64}", key), "Invalid preview identity.")
    raw = notebook._json(plan)
    db.execute("INSERT OR IGNORE INTO investigations (id, plan) VALUES (?, ?)", (key, raw))
    _require(db.execute("SELECT plan FROM investigations WHERE id=?", (key,)).fetchone()[0] == raw,
             "Preview identity conflicts with saved material.")
    return plan


def _recheck(server, plan):
    from .research_plan import make_plan

    current = make_plan(server, {k: plan[k] for k in _PREVIEW})
    _require(plan["target"] == "local" and notebook._json(current) == notebook._json(plan),
             "Study, evidence or workload changed. Preview again.")


def _proposal(plan, correction=""):
    # No draft store, server, token or execution context crosses the agent boundary.
    try:
        response = research_agent.propose(deepcopy(plan["request"]), correction=correction)
    except (OSError, RuntimeError, ImportError) as error:
        raise ValueError("Local proposal unavailable. No job was started.") from error
    return research_agent.validate_proposal(plan["request"], response)


def _child(server, item, draft):
    plan, proposal = item["plan"], item["proposal"]
    # If the process stopped between the file rename and SQLite commit, the
    # same approval can only recover that exact child, never create a sibling.
    key = str(uuid5(NAMESPACE_URL, "junctionrl:investigation:" + item["id"]))
    child = dict(draft, id=key, revision=draft["revision"] + 1, comparison=proposal["comparison"],
                 name=draft["name"][:230] + " · Follow-up")
    origin = dict(author=proposal["author"], reason=proposal["rationale"], investigationId=item["id"],
                  parentId=draft["id"], parentRevision=draft["revision"],
                  noteId=plan["noteId"], entryId=plan["entryId"])
    if (server.library / (key + ".json")).exists():
        existing = [r for r in draft_store.read_entries(server.library, draft["source"])["items"]
                    if r["draft"].get("id") == key]
        _require(len(existing) == 1 and existing[0]["draft"] == child and existing[0]["origin"] == origin,
                 "The reserved child draft differs from the reviewed proposal.")
    else:
        draft_store.save_entry(server.library, dict(draft=child, origin=origin))
    item["childId"] = key


def _context(item):
    plan = item["plan"]
    return dict(id=item["id"], noteId=plan["noteId"], entryId=plan["entryId"],
                childId=item["childId"], question=plan["question"], metric=plan["metric"],
                definitionId=plan["definition"]["definitionId"])


def _commit(server, db, item):
    plan = item["plan"]
    with draft_store.pinned(server.library, plan["draftId"], plan["token"]) as draft:
        _recheck(server, plan)
        proposal = research_agent.validate_proposal(plan["request"], item["proposal"])
        configs, texts, digest = execution.validated(plan["definition"])
        expected = [draft["config"]]
        for seconds in proposal["comparison"]["values"]:
            other = deepcopy(draft["config"])
            other["environment"]["decision_s"] = seconds
            expected.append(other)
        _require(execution.canonical(configs) == execution.canonical(expected)
                 and plan["workload"]["workers"] == 1 and all(c["algorithm"]["device"] == "cpu" for c in configs),
                 "Validated study differs from the permitted local comparison.")
        if item["mode"] == "propose" or plan["alternative"] is not None:
            _child(server, item, draft)
        if item["mode"] == "propose":
            item["status"] = "accepted"
            return

        # Commit the spent permission and the sole job ID BEFORE calling the
        # launcher. A crash leaves a recoverable reservation, never a replay.
        item.update(jobId=uuid4().hex, status="blocked",
                    error="Submission unconfirmed. Check Local jobs. No automatic retry.")
        _save(db, item)
        db.commit()
        try:
            runner.submit(server.jobs_root, item["jobId"], configs, texts, digest,
                          investigation=_context(item))
        except (OSError, ValueError, RuntimeError):
            return
        item.update(status="submitted", error=None)


def _decide(server, db, item, data):
    decision, reviewer, reason = (data[k] for k in ("decision", "reviewer", "reason"))
    _require(item["mode"] == "propose" and decision in ("correct", "reject", "accept"),
             "Select a proposal for review.")
    _require(isinstance(reviewer, str) and 0 < len(reviewer.strip()) <= 256
             and isinstance(reason, str) and len(reason) <= 4000
             and (decision == "accept" or reason.strip()), "Supply a reviewer and review reason.")
    # The caller holds BEGIN IMMEDIATE, so no other tab or server can change
    # the proposal between this check and the history append.
    revision = data["revision"]
    history = item["history"]
    _require(type(revision) is int and revision >= 0, "Invalid review revision.")
    if item["status"] == "accepted" and decision == "accept":
        if revision in (len(history) - 1, len(history)) and all(
                history[-1][k] == data[k] for k in ("decision", "reviewer", "reason")):
            return
    if revision != len(history):
        raise draft_store.Conflict("Proposal changed. Reopen the latest review before deciding.")
    _require(item["status"] == "proposed", "This review has already closed.")
    event = dict(decision=decision, reviewer=reviewer, reason=reason, proposal=item["proposal"])
    if decision == "correct":
        _recheck(server, item["plan"])
        item["proposal"] = _proposal(item["plan"], reason)
    elif decision == "accept":
        _commit(server, db, item)
    else:
        item["status"] = "rejected"
    history.append(event)


def _start(server, db, plan, mode):
    item = dict(id=plan["planId"], plan=plan, mode=mode, status="proposed", history=[],
                proposal=None, childId=None, jobId=None, report=None, error=None)
    if mode == "run":
        # Spend consent before the planner can fail or the process can exit.
        # Only this invocation may advance the reservation to submission.
        item.update(status="blocked", error="Run confirmation spent. No job started. "
                    "Save the draft again and confirm a fresh preview.")
        _save(db, item)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
    _recheck(server, plan)
    try:
        item["proposal"] = _proposal(plan)
    except (ValueError, KeyError, TypeError, AttributeError):
        if mode != "run":
            raise
        item["error"] = "Proposal unavailable or invalid. " + item["error"]
        return item
    if mode == "run":
        _commit(server, db, item)
    return item


def _result(server, item, retry=False, *, summary=False):
    if not item["jobId"]:
        _require(not retry, "No local report for this investigation.")
        return item
    from . import completion

    context = _context(item)
    try:
        row = runner.status(server.jobs_root, item["jobId"])
        _require(row.get("investigation") == context and row["id"] == item["jobId"]
                 and row["definitionId"] == context["definitionId"], "Job binding changed.")
        folder = runner._folder(server.jobs_root, item["jobId"])
    except (OSError, ValueError, KeyError):
        _require(not retry, "Cannot verify the local job.")
        return dict(item, status="blocked", jobId=None, error="Cannot verify submission. Check Local jobs.")
    if summary:
        return dict(item, status="submitted", error=None)
    report = completion.retry_commentary(folder) if retry else completion.read_report(folder)
    if report is not None:
        _require(report["context"] == context and report["jobId"] == item["jobId"]
                 and report["attemptId"] == row["attemptId"], "Report does not match this attempt.")
    return dict(item, status="submitted", error=None, report=report)


def dispatch(server, action, data):
    """Return a preview or the current investigation, including any completed report."""
    _require(action in _FIELDS and isinstance(data, dict) and set(data) == _FIELDS[action],
             "Invalid investigation action or fields.")
    _require(action != "run" or data["confirm"] is True, "Explicit local run confirmation required.")
    with server.guard, closing(_connect(server)) as db, db:
        if action == "preview":
            return _preview(server, db, data)
        key = data.get("planId", data.get("id"))
        _require(isinstance(key, str) and re.fullmatch("[a-f0-9]{64}", key), "Invalid investigation ID.")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT plan, detail FROM investigations WHERE id=?", (key,)).fetchone()
        _require(row and (row[1] or action in ("propose", "run")), "Unknown investigation or preview.")
        plan = json.loads(row[0])
        _require(plan["planId"] == key, "Stored preview identity changed.")
        if row[1]:
            item = dict(json.loads(row[1]), plan=plan)
            _require(item["id"] == key, "Stored investigation identity changed.")
            if action == "decide":
                _decide(server, db, item, data)
                _save(db, item)
            elif action in ("propose", "run"):
                _require(item["mode"] == action, "Preview already used for a different action.")
        else:
            item = _start(server, db, plan, action)
            _save(db, item)
    return _result(server, item, retry=action == "commentary")


def summaries(server):
    with server.guard, closing(_connect(server)) as db:
        rows = db.execute("SELECT plan, detail FROM investigations WHERE detail IS NOT NULL ORDER BY rowid DESC")
        output = []
        for preview, raw in rows:
            plan = json.loads(preview)
            item = _result(server, dict(json.loads(raw), plan=plan), summary=True)
            output.append(dict(id=item["id"], noteId=plan["noteId"], entryId=plan["entryId"],
                               mode=item["mode"], status=item["status"], jobId=item["jobId"],
                               question=plan["question"]))
        return output
