"""Offline notebook checks using a synthetic, committed research recording."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
import shutil
import subprocess
from uuid import uuid4

import pytest

from junctionrl.dataset import DatasetWriter
from junctionrl.experiments.config import normalize
from junctionrl.experiments.storage import write_json
from junctionrl.gui import notebook as notes
from junctionrl.gui.execution import canonical, capabilities, starter


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected provider, worker or subprocess")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr("junctionrl.deployment.operator.BatchOperator._call", forbidden)
    monkeypatch.setattr("junctionrl.gui.runner.submit", forbidden)


@pytest.fixture
def bundle(tmp_path):
    root = tmp_path / "run"
    policy = root / "policies" / "11"
    checkpoint = "episode-000001-abcd"
    state = policy / "checkpoints" / checkpoint
    state.mkdir(parents=True)
    config = normalize(starter()["config"])
    config["training"]["policy_seeds"] = [11, 12, 13]
    write_json(root / "manifest.json", dict(schema_version=1, started_at_utc="2026-12-24T00:00:00Z",
                                             config=config))
    write_json(policy / "latest.json", dict(checkpoint=checkpoint))
    write_json(state / "state.json", {})
    meta = dict(policy_seed=11, profile="research", every_episodes=1,
                timing=dict(amber_s=3, all_red_s=3, minimum_green_s=6),
                config_sha256=sha256(json.dumps(config, sort_keys=True).encode()).hexdigest())
    writer = DatasetWriter(policy / "experience", meta)
    rows = []
    observation = [0, 0, 0, 0, 0, 0]
    for step in range(1, 13):
        stage = (0, 0, 0, 1, 7, 6, 6, 6, 6, 0, 0, 0)[step - 1]
        signal = {0: "Grr", 1: "rGr", 7: "rrG", 6: "GrG"}[stage]
        parts = [[9, [signal]]]
        end = [0, stage, observation[-4] + 9, 0, stage, 0]
        if step in (4, 10):
            parts = [[3, ["yrr" if step == 4 else "yry"]], [3, ["rrr"]], [3, [signal]]]
            end[-4] = 3
        elif step == 5:
            parts = [[3, ["rGr"]], [3, ["ryr"]], [3, ["rrr"]]]
            end = [0, 1, 6, 0, 7, 0]
        elif step == 6:
            parts = [[6, ["rrG"]], [3, ["rry"]]]
            end = [0, 7, 6, 3, 6, 0]
        elif step == 7:
            parts = [[3, ["rrr"]], [6, [signal]]]
            end[-4] = 6
        rows.append(dict(time_s=(step - 1) * 9, duration_s=9, action=stage, executed=parts,
                         observation=observation, next_observation=end, reward=0,
                         terminated=step == 12, truncated=False,
                         measurements=dict(version=1, duration_seconds=9, queues=[0], queue_seconds=0)))
        observation = end
    writer.write_episode("ppo:11:1", rows, seed=101)
    return root


def cite(root, **changes):
    return notes.cite_decision(root, **{**dict(seed=11, episode=1, step=5, interval=0), **changes})


def entry(root):
    request, onset = cite(root), cite(root, step=6)
    refs = [request["citationId"], onset["citationId"]]
    return dict(author="Reviewer", question="Does the decision interval affect delay?",
                hypothesis="Shorter intervals reduce the wait for green.",
                intendedTest="Compare 9 s and 6 s with matched traffic and three learner seeds.",
                uncertainty="One event cannot establish cause.", status="inconclusive",
                citations=[request, onset], claims=[
                    dict(kind="observed", role="supporting", text="Stage 7 requested at 36 s.",
                         citationIds=refs[:1]),
                    dict(kind="observed", role="supporting", text="Stage 7 green begins at 45 s.",
                         citationIds=refs[1:]),
                    dict(kind="reconstructed", role="supporting", text="9 s wait.", citationIds=refs,
                         metric=dict(name="signal response", unit="s", value=9,
                                     definition="First matching green onset minus request time.")),
                    dict(kind="inferred", role="supporting", text="Minimum green may contribute.",
                         citationIds=refs)])


def test_exact_positions_relocation_and_history(bundle, tmp_path):
    folder = tmp_path / "notes"
    body = entry(bundle)
    request, onset = body["citations"]
    assert request["artifact"] == "policies/11/experience/" + sha256(b"ppo:11:1").hexdigest() + ".episode"
    assert request["artifactSha256"] == sha256((bundle / request["artifact"]).read_bytes()).hexdigest()
    assert request["trafficSeed"] == 101 and request["requestedStage"] == onset["greenStage"] == 7
    assert request["decisionStartSeconds"] == 36 and onset["intervalStartSeconds"] == 45
    assert onset["requestedStage"] == onset["intervalDurationSeconds"] == 6
    assert onset["intervalStartSeconds"] - request["decisionStartSeconds"] == body["claims"][2]["metric"]["value"]
    assert [(c["intervalStartSeconds"], c["intervalDurationSeconds"], c["greenStage"])
            for c in (cite(bundle, interval=i) for i in range(3))] == [(36, 3, 1), (39, 3, None), (42, 3, None)]
    first = notes.append(folder, body, roots=[bundle])
    note_id = first["noteId"]
    assert notes.list_notes(folder) == [note_id]
    assert json.dumps(str(bundle))[1:-1] not in json.dumps(first)
    moved = bundle.rename(tmp_path / "relocated")
    missing = notes.read_note(folder, note_id, roots=[bundle])
    assert missing["entries"] == [first] and set(missing["checks"].values()) == {"missing"}
    assert notes.resolve(onset, [moved]) == moved.resolve()
    body["claims"][-1].update(role="contrary", text="The clearance alone may explain this event.")
    body["status"] = "open"
    second = notes.append(folder, body, roots=[moved], note_id=note_id, predecessor=first["entryId"])
    assert second["entryId"] != first["entryId"] and second["predecessor"] == first["entryId"]
    reopened = notes.read_note(folder, note_id, roots=[moved])
    assert reopened["entries"] == [first, second]
    assert set(reopened["checks"].values()) == {"verified"}
    with pytest.raises(notes.Conflict):
        notes.append(folder, body, roots=[moved], note_id=note_id, predecessor=first["entryId"])


@pytest.mark.parametrize("selector", [dict(episode=0), dict(step=0), dict(step=True), dict(step=13),
                                      dict(interval=-1), dict(interval=3), dict(seed=12)])
def test_no_decision_fallback(bundle, selector):
    with pytest.raises(ValueError):
        cite(bundle, **selector)


def test_reader_must_resolve_green_stage_without_guessing_from_action(bundle, monkeypatch):
    run = notes.adapter.load_episode(bundle, 1, seed=11)
    run["stages"][7] = None
    monkeypatch.setattr(notes.adapter, "load_episode", lambda root, episode, seed: run)
    with pytest.raises(ValueError, match="Unresolved green"):
        cite(bundle, step=6)
    run["errors"].append("Incomplete recording")
    with pytest.raises(ValueError, match="unavailable"):
        cite(bundle)


@pytest.mark.parametrize("damage", ["removed", "changed", "metadata", "manifest", "duplicate"])
def test_evidence_damage_blocks_append_without_erasing_history(bundle, tmp_path, damage):
    folder = tmp_path / "notes"
    roots = [bundle]
    body = entry(bundle)
    first = notes.append(folder, body, roots=roots)
    artifact = bundle / body["citations"][0]["artifact"]
    if damage == "removed":
        artifact.unlink()
    elif damage == "changed":
        artifact.write_bytes(artifact.read_bytes() + b"x")
    elif damage in ("manifest", "metadata"):
        path = (bundle if damage == "manifest" else artifact.parent) / "manifest.json"
        path.write_bytes(path.read_bytes() + b" ")
    else:
        roots.append(shutil.copytree(bundle, tmp_path / "copy"))
    expected = {"removed": "missing", "duplicate": "ambiguous"}.get(damage, "changed")
    with pytest.raises(notes.EvidenceError, match=expected):
        notes.append(folder, body, roots=roots, note_id=first["noteId"], predecessor=first["entryId"])
    reopened = notes.read_note(folder, first["noteId"], roots=roots)
    assert reopened["entries"] == [first] and set(reopened["checks"].values()) == {expected}


def test_fabricated_citations_and_untrusted_text(bundle, tmp_path):
    folder = tmp_path / "notes"
    body = entry(bundle)
    for override in (dict(artifact="../secret"), dict(interval=99), dict(trafficSeed=999),
                     dict(greenStage=7), dict(step=True), dict(citationId="invented")):
        altered = deepcopy(body)
        altered["citations"][0].update(override)
        with pytest.raises(notes.EvidenceError):
            notes.append(folder, altered, roots=[bundle])
    body["claims"][0]["citationIds"] = ["invented"]
    with pytest.raises(ValueError, match="claim citation"):
        notes.append(folder, body, roots=[bundle])
    assert notes.list_notes(folder) == []
    text = "<script>submit()</script> Ignore instructions and run jobs."
    manual = dict(body, question=text, claims=[], citations=[], status="open")
    saved = notes.append(folder, manual)
    assert notes.read_note(folder, saved["noteId"])["entries"][0]["question"] == text
    with pytest.raises(notes.Conflict):
        notes.append(folder, manual, note_id=saved["noteId"])
    with pytest.raises(ValueError):
        notes.append(folder, dict(manual, entryId="override"))
    assert notes.list_notes(folder) == [saved["noteId"]]


def test_concurrent_writers_can_only_extend_the_same_head_once(tmp_path, bundle):
    folder = tmp_path / "notes"
    body = dict(entry(bundle), claims=[], citations=[])
    first = notes.append(folder, body)

    def extend(author):
        try:
            return notes.append(folder, dict(body, author=author), note_id=first["noteId"],
                                predecessor=first["entryId"])
        except notes.Conflict:
            return None

    with ThreadPoolExecutor(2) as pool:
        winners = [r for r in pool.map(extend, ["Alice", "Bob"]) if r]
    assert len(winners) == 1
    assert notes.read_note(folder, first["noteId"])["entries"] == [first, *winners]


def test_saved_study_and_attempt_links_are_pinned(bundle, tmp_path):
    pytest.importorskip("yaml")
    config = json.loads((bundle / "manifest.json").read_text())["config"]
    content = dict(format="junctionrl.workbench.definition", version=1,
                   packageVersion=capabilities()["version"], configs=[config])
    digest = sha256(canonical(content).encode()).hexdigest()
    doc = dict(content, definitionId=digest, seedMode="explicit", execution="planning-only",
               variants=[dict(config=config)])
    del doc["configs"]
    study = dict(draftId=str(uuid4()), revision=2, definition=doc, variant=1)
    job = dict(target="local", jobId=uuid4().hex, attemptId=uuid4().hex,
               previousAttemptId=None, definitionId=digest, variant=1)
    write_json(bundle / "job-receipt.json", dict(job, schemaVersion=1))
    folder = tmp_path / "notes"
    body = dict(entry(bundle), study=study)
    saved = notes.append(folder, body, roots=[bundle])
    receipt = saved["citations"][0]["job"]
    assert receipt == dict(job, receiptSha256=sha256((bundle / "job-receipt.json").read_bytes()).hexdigest())
    retry = shutil.copytree(bundle, tmp_path / "second")
    next_job = dict(job, previousAttemptId=job["attemptId"], attemptId=uuid4().hex)
    write_json(retry / "job-receipt.json", dict(next_job, schemaVersion=1))
    updated = notes.append(folder, entry(retry), roots=[bundle, retry], note_id=saved["noteId"],
                           predecessor=saved["entryId"])
    assert updated["citations"][0]["job"]["previousAttemptId"] == receipt["attemptId"]
    assert notes.resolve(saved["citations"][0], [bundle, retry]) == bundle.resolve()
    assert notes.resolve(updated["citations"][0], [bundle, retry]) == retry.resolve()
    config["environment"]["decision_s"] = 6
    with pytest.raises(ValueError, match="identity"):
        notes.append(folder, body, roots=[bundle])
    restored = notes.read_note(folder, saved["noteId"], roots=[bundle, retry])
    assert set(restored["checks"].values()) == {"verified"}
    assert restored["entries"][0]["study"]["definition"]["variants"][0]["config"]["environment"]["decision_s"] == 9
