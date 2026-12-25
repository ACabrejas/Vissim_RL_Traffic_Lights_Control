"""Read synthetic interrupted study records without invoking a worker."""
import json

from junctionrl import study
from test_batch_acceptance import no_processes, session  # noqa: F401


def test_inspect_approved_study(tmp_path):
    with session(tmp_path, None, enabled=False) as api:
        configs = [v["config"] for v in api.study()["variants"]]
        request = dict(schemaVersion=1, target="local", configs=configs,
                       question="Compare queues", metrics=["mean_queue_vehicles"])
        plan = study.preview(tmp_path, request)
        signed_plan = study._preview_plan(tmp_path, request)
        key = plan["studyId"]
        job = key[:32]
        folder = tmp_path / "jobs" / job
        folder.mkdir(parents=True)
        now = "2026-12-24T00:00:00Z"
        row = dict(id=job, studyId=key, target="local", definitionId=plan["definition"]["definitionId"],
                   yamlDigests=plan["yamlDigests"], state="interrupted", stage="train", total=2, variant=1,
                   results=[], attempt=1, attempts=["a"*32], attemptId="a"*32, createdAt=now, updatedAt=now)
        (folder / "status.json").write_text(json.dumps(row), encoding="utf8")
        approval = folder / "study.json"
        approval.write_text(json.dumps(dict(plan=signed_plan, approvedStudyId=key)), encoding="utf8")
        assert api.request("/jobs")[0]["studyId"] == key
        detail = api.request("/study/inspect", dict(jobId=job))
        assert detail["plan"] == plan
        assert detail["results"]["complete"] is False
        assert not detail["results"]["comparisons"]
        api.request("/recover", dict(jobId=job, attemptId=row["attemptId"]), status=400)
        api.request("/study/inspect", dict(jobId=job, metrics=[]), status=400)
        signed_plan["question"] = "Different question"
        approval.write_text(json.dumps(dict(plan=signed_plan, approvedStudyId=key)), encoding="utf8")
        api.request("/study/inspect", dict(jobId=job), status=400)
