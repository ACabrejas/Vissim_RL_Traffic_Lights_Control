"""Local proposal and one-use dispatch tests. No workers or providers."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from junctionrl.gui import completion, draft_store, investigation, notebook, research_agent, runner
from test_research_notebook import bundle, entry, offline

pytest.importorskip("yaml")


@pytest.fixture
def study(tmp_path, bundle, monkeypatch):
    server = SimpleNamespace(notebook=tmp_path / "notebook", library=tmp_path / "library",
                             jobs_root=tmp_path / "jobs", runs=[None, bundle], guard=RLock())
    note = notebook.append(server.notebook, entry(bundle), roots=[bundle])
    config = json.loads((bundle / "manifest.json").read_text())["config"]
    draft = dict(schema=1, id=str(uuid4()), name="Baseline", source="a" * 64, revision=3,
                 config=config, comparison=dict(path="environment.decision_s", values=[]), workers=1)
    saved = draft_store.save_entry(server.library, dict(draft=draft))
    data = dict(noteId=note["noteId"], entryId=note["entryId"], draftId=draft["id"],
                token=saved["token"], alternative=6, metric="response", reviewer="Beth", target="local")
    runs = {}

    def submit(root, job_id, configs, texts, digest, *, investigation):
        assert root == server.jobs_root and job_id not in runs
        completion.validate_context(investigation, digest)
        runs[job_id] = dict(id=job_id, definitionId=digest, attemptId=uuid4().hex,
                            investigation=investigation, state="running")
        return runs[job_id]

    def status(root, job_id):
        if job_id not in runs:
            raise FileNotFoundError
        return runs[job_id]

    monkeypatch.setattr(runner, "submit", Mock(side_effect=submit))
    monkeypatch.setattr(runner, "status", status)
    monkeypatch.setattr(research_agent, "propose", Mock(wraps=research_agent.propose))
    return server, data, saved, runs


def call(server, action, **data):
    return investigation.dispatch(server, action, data)


def review(server, key, decision, reason="", *, revision=0):
    return call(server, "decide", id=key, decision=decision, reviewer="Beth", reason=reason,
                revision=revision)


def test_correct_accept_restart_and_no_escalation(study):
    server, data, saved, runs = study
    plan = call(server, "preview", **data)
    assert plan == call(server, "preview", **data)
    assert not investigation.summaries(server)
    research_agent.propose.assert_not_called()
    key = plan["planId"]
    first = call(server, "propose", planId=key)
    assert first == call(server, "propose", planId=key)
    research_agent.propose.assert_called_once_with(plan["request"], correction="")
    corrected = review(server, key, "correct", "Explain how to pair traffic.")
    with pytest.raises(draft_store.Conflict):
        review(server, key, "correct", "Explain how to pair traffic.")
    assert research_agent.propose.call_count == 2
    assert corrected["history"][0]["proposal"] == first["proposal"]
    assert corrected["proposal"] != first["proposal"]
    accepted = review(server, key, "accept", revision=len(corrected["history"]))
    assert accepted["status"] == "accepted" and accepted["jobId"] is None
    reopened = SimpleNamespace(**dict(vars(server), guard=RLock()))
    assert accepted == review(reopened, key, "accept", revision=1) == call(reopened, "detail", id=key)
    with pytest.raises(draft_store.Conflict):
        review(reopened, key, "accept", revision=0)
    with pytest.raises(draft_store.Conflict):
        review(reopened, key, "accept", "Different approval", revision=1)
    assert [h["decision"] for h in accepted["history"]] == ["correct", "accept"]
    with pytest.raises(ValueError):
        call(reopened, "run", planId=key, confirm=True)
    entries = draft_store.read_entries(server.library, None)["items"]
    assert len(entries) == 2 and saved in entries
    child, = [e for e in entries if e != saved]
    d = child["draft"]
    assert d["id"] == accepted["childId"] != saved["draft"]["id"]
    assert d["revision"] == 4 and d["source"] == saved["draft"]["source"]
    assert d["config"] == saved["draft"]["config"]
    assert d["comparison"] == {"path": "environment.decision_s", "values": [6]}
    assert child["origin"]["investigationId"] == key
    assert not runs and runner.submit.call_count == 0
    exact = call(server, "preview", **dict(data, draftId=d["id"], token=child["token"], alternative=None))
    delegated = call(server, "run", planId=exact["planId"], confirm=True)
    assert delegated["childId"] is None and delegated["jobId"] in runs
    assert draft_store.read_entries(server.library, None)["items"] == entries


def test_other_tab_correction_invalidates_all_pending_decisions(study):
    server, data, saved, _ = study
    other = SimpleNamespace(**dict(vars(server), guard=RLock()))
    key = call(server, "preview", **data)["planId"]
    viewed = call(server, "propose", planId=key)
    revision = len(viewed["history"])
    changed = review(other, key, "correct", "Describe exclusions.", revision=revision)
    for decision in ("accept", "reject", "correct"):
        with pytest.raises(draft_store.Conflict, match="Proposal changed"):
            review(server, key, decision, "Saw the old version.", revision=revision)
    assert call(server, "detail", id=key) == changed
    assert draft_store.read_entries(server.library, None)["items"] == [saved]
    assert research_agent.propose.call_count == 2
    accepted = review(server, key, "accept", revision=len(changed["history"]))
    assert accepted == review(other, key, "accept", revision=1)
    assert len(draft_store.read_entries(server.library, None)["items"]) == 2
    runner.submit.assert_not_called()


def test_review_requires_exact_integer_revision(study):
    server, data, _, _ = study
    key = call(server, "preview", **data)["planId"]
    viewed = call(server, "propose", planId=key)
    with pytest.raises(ValueError):
        call(server, "decide", id=key, decision="accept", reviewer="Beth", reason="")
    for revision in (None, False, True, 0.0, "0", -1, 1):
        with pytest.raises(ValueError):
            review(server, key, "accept", revision=revision)
    assert call(server, "detail", id=key) == viewed
    runner.submit.assert_not_called()


def test_rejection_is_terminal(study):
    server, data, _, _ = study
    key = call(server, "preview", **data)["planId"]
    call(server, "propose", planId=key)
    with pytest.raises(ValueError):
        review(server, key, "reject")
    rejected = review(server, key, "reject", "Wrong question")
    assert rejected["status"] == "rejected" and rejected["history"][0]["reason"] == "Wrong question"
    with pytest.raises(ValueError):
        review(server, key, "accept")
    runner.submit.assert_not_called()


@pytest.mark.parametrize("action", ["run", "accept"])
@pytest.mark.parametrize("change", ["draft", "note", "evidence"])
def test_stale_material_is_not_approved(study, action, change):
    server, data, saved, _ = study
    key = call(server, "preview", **data)["planId"]
    if action == "accept":
        call(server, "propose", planId=key)
    root = server.runs[-1]
    if change == "draft":
        saved["draft"]["revision"] += 1
        draft_store.save_entry(server.library, saved)
    elif change == "note":
        notebook.append(server.notebook, entry(root), roots=[root], note_id=data["noteId"],
                        predecessor=data["entryId"])
    else:
        next(root.rglob("*.episode")).write_bytes(b"changed")
    with pytest.raises(ValueError):
        if action == "run":
            call(server, "run", planId=key, confirm=True)
        else:
            review(server, key, "accept")
    assert len(draft_store.read_entries(server.library, None)["items"]) == 1
    runner.submit.assert_not_called()


@pytest.mark.parametrize("bad", [{"comparison": {"path": "environment.decision_s", "values": [3]}},
                                 {"citationIds": ["fake"]}, {"shell": "do something"}])
def test_untrusted_proposal_cannot_expand_scope(study, bad):
    server, data, _, _ = study
    plan = call(server, "preview", **data)
    proposal = research_agent.propose(plan["request"])
    research_agent.propose.return_value = dict(proposal, **bad)
    refused = call(server, "run", planId=plan["planId"], confirm=True)
    assert refused["status"] == "blocked" and refused["error"]
    assert refused["proposal"] is None and refused["jobId"] is None
    assert len(draft_store.read_entries(server.library, None)["items"]) == 1
    runner.submit.assert_not_called()


def test_invalid_first_proposal_spends_confirmation_across_restart(study):
    server, data, saved, runs = study
    plan = call(server, "preview", **data)
    valid = research_agent.propose._mock_wraps(plan["request"])
    research_agent.propose.side_effect = [dict(valid, citationIds=["invented"]), valid]
    post = dict(planId=plan["planId"], confirm=True)
    refused = call(server, "run", **post)
    assert refused["id"] == plan["planId"] and refused["status"] == "blocked"
    assert "No job started" in refused["error"] and "invented" not in refused["error"]
    assert refused["jobId"] is refused["childId"] is refused["proposal"] is None
    other = SimpleNamespace(**dict(vars(server), guard=RLock()))
    assert call(other, "preview", **data) == plan
    assert call(other, "run", **post) == call(other, "detail", id=refused["id"]) == refused
    assert investigation.summaries(other)[0]["status"] == "blocked"
    research_agent.propose.assert_called_once()
    runner.submit.assert_not_called()
    fresh = draft_store.save_entry(server.library, saved)
    renewed = call(other, "preview", **dict(data, token=fresh["token"]))
    assert renewed["planId"] != plan["planId"]
    runner.submit.assert_not_called()
    approved = call(other, "run", planId=renewed["planId"], confirm=True)
    assert approved["status"] == "submitted" and approved["jobId"] in runs
    assert call(other, "run", **post) == refused
    assert research_agent.propose.call_count == 2 and runner.submit.call_count == 1


def test_interruption_inside_planner_cannot_reuse_permission(study):
    server, data, _, _ = study
    key = call(server, "preview", **data)["planId"]
    research_agent.propose.side_effect = KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        call(server, "run", planId=key, confirm=True)
    research_agent.propose.side_effect = None
    other = SimpleNamespace(**dict(vars(server), guard=RLock()))
    blocked = call(other, "run", planId=key, confirm=True)
    assert blocked["status"] == "blocked" and blocked["error"] and not blocked["jobId"]
    research_agent.propose.assert_called_once()
    runner.submit.assert_not_called()


def test_recheck_after_agent_and_explicit_confirmation(study):
    server, data, saved, _ = study
    key = call(server, "preview", **data)["planId"]
    for extra in ({}, dict(confirm=1), dict(confirm=False), dict(confirm=True, target="batch")):
        with pytest.raises(ValueError):
            call(server, "run", planId=key, **extra)
    research_agent.propose.assert_not_called()
    original = research_agent.propose._mock_wraps

    def change_during_proposal(request, correction):
        draft_store.save_entry(server.library, saved)
        return original(request, correction)

    research_agent.propose.side_effect = change_during_proposal
    with pytest.raises(ValueError):
        call(server, "run", planId=key, confirm=True)
    runner.submit.assert_not_called()


def test_one_job_for_concurrent_instructions_and_one_linked_report(study, monkeypatch):
    server, data, _, runs = study
    plan = call(server, "preview", **data)
    key = plan["planId"]
    assert plan["workload"]["episodes"] == 36
    other = SimpleNamespace(**dict(vars(server), guard=RLock()))
    with ThreadPoolExecutor(2) as pool:
        first, duplicate = pool.map(lambda s: call(s, "run", planId=key, confirm=True), (server, other))
    assert first == duplicate and first["status"] == "submitted" and first["report"] is None
    assert runner.submit.call_count == research_agent.propose.call_count == 1
    configs = runner.submit.call_args.args[2]
    assert [c["environment"]["decision_s"] for c in configs] == [9, 6]
    assert configs[0]["training"] == configs[1]["training"]
    row = runs[first["jobId"]]
    assert row["investigation"]["childId"] == first["childId"]
    assert investigation.summaries(other) == [dict(id=key, noteId=data["noteId"], entryId=data["entryId"],
        mode="run", status="submitted", jobId=first["jobId"], question=plan["question"])]
    report = dict(context=row["investigation"], jobId=row["id"], attemptId=row["attemptId"],
                  attempts=[row["attemptId"]], summary={"metric": "response"},
                  commentary=None, commentaryError="Unavailable")
    monkeypatch.setattr(completion, "read_report", lambda path: deepcopy(report))
    def interpret(path):
        report.update(commentary={"text": "Done"}, commentaryError=None)
        return deepcopy(report)

    retry = Mock(side_effect=interpret)
    monkeypatch.setattr(completion, "retry_commentary", retry)
    assert call(other, "detail", id=key)["report"] == report
    retry.assert_not_called()
    assert call(other, "commentary", id=key)["report"]["commentary"]["text"] == "Done"
    retry.assert_called_once_with(server.jobs_root / row["id"])
    report["attemptId"] = "wrong"
    with pytest.raises(ValueError):
        call(server, "detail", id=key)
    assert runner.submit.call_count == 1


@pytest.mark.parametrize("accepted", [True, False])
def test_uncertain_launch_is_never_replayed(study, accepted):
    server, data, _, runs = study
    plan = call(server, "preview", **data)
    submit = runner.submit.side_effect

    def lost(*args, **kwargs):
        if accepted:
            submit(*args, **kwargs)
        raise TimeoutError("private transport error")

    runner.submit.side_effect = lost
    first = call(server, "run", planId=plan["planId"], confirm=True)
    assert first["status"] == ("submitted" if accepted else "blocked")
    summary, = investigation.summaries(server)
    assert summary["status"] == first["status"]
    assert summary["jobId"] == first["jobId"] == next(iter(runs), None)
    assert "private" not in str(first["error"])
    assert first == call(server, "run", planId=plan["planId"], confirm=True)
    assert first == call(server, "detail", id=first["id"])
    assert runner.submit.call_count == 1 and len(runs) == int(accepted)


def test_recover_child_after_interrupted_save(study, monkeypatch):
    server, data, _, _ = study
    key = call(server, "preview", **data)["planId"]
    call(server, "propose", planId=key)
    save = draft_store.save_entry

    def interrupt(*args):
        save(*args)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(draft_store, "save_entry", interrupt)
        with pytest.raises(KeyboardInterrupt):
            review(server, key, "accept")
    assert call(server, "detail", id=key)["status"] == "proposed"
    accepted = review(server, key, "accept")
    assert accepted["status"] == "accepted"
    assert len(draft_store.read_entries(server.library, None)["items"]) == 2
    runner.submit.assert_not_called()


def test_offline_review_with_unavailable_agent(study):
    server, data, _, _ = study
    key = call(server, "preview", **data)["planId"]
    first = call(server, "propose", planId=key)
    research_agent.propose.side_effect = RuntimeError("private error")
    with pytest.raises(ValueError, match="unavailable"):
        review(server, key, "correct", "Clarify the comparison.")
    assert call(server, "detail", id=key) == first
    assert review(server, key, "accept")["status"] == "accepted"
    runner.submit.assert_not_called()
