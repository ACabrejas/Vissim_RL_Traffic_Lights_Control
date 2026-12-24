import json
import os
import shutil
import subprocess
import tarfile

import pytest

from junctionrl.deployment.batch import batch_files


def _task_spec(filename="sweep.json", script=""):
    job = json.loads(batch_files(2, filename, script)["job.json"])
    return job["taskGroups"][0]["taskSpec"]


@pytest.mark.parametrize("workers, machine_cpus", [(1, 2), (2, 2), (3, 4), (4, 4), (5, 8), (8, 8)])
def test_batch_sizes_one_standard_vm(workers, machine_cpus):
    files = batch_files(workers, "sweep.json", "exit 0")
    assert set(files) == {"job.json"}
    assert files["job.json"].endswith("\n")
    job = json.loads(files["job.json"])
    (group,) = job["taskGroups"]
    assert group["taskCount"] == group["parallelism"] == 1
    spec = group["taskSpec"]
    assert spec["computeResource"] == {"cpuMilli": 1000 * workers, "memoryMib": 3072 * workers}
    assert spec["maxRunDuration"] == "900s"
    assert spec["maxRetryCount"] == 0
    (instance,) = job["allocationPolicy"]["instances"]
    assert instance["policy"] == {
        "machineType": f"e2-standard-{machine_cpus}",
        "provisioningModel": "STANDARD",
    }
    assert job["allocationPolicy"]["serviceAccount"] == {"email": "__SERVICE_ACCOUNT__"}
    assert job["logsPolicy"] == {"destination": "CLOUD_LOGGING"}
    (volume,) = spec["volumes"]
    assert volume["gcs"] == {"remotePath": "__BUCKET__"}
    assert "--implicit-dirs" in volume["mountOptions"]
    (runnable,) = spec["runnables"]
    container = runnable["container"]
    assert container["imageUri"] == "__IMAGE__"
    assert container["entrypoint"] == "/bin/sh"
    assert container["volumes"] == [f"{volume['mountPath']}:{volume['mountPath']}"]
    variables = spec["environment"]["variables"]
    assert variables["JUNCTIONRL_RUN_ID"] == "__RUN_ID__"
    assert variables["OMP_NUM_THREADS"] == variables["MKL_NUM_THREADS"] == variables["OPENBLAS_NUM_THREADS"] == "1"


@pytest.mark.parametrize("workers", [True, 0, 9, 2.0, "2"])
def test_batch_rejects_invalid_worker_counts(workers):
    with pytest.raises(ValueError, match="workers"):
        batch_files(workers, "sweep.json", "exit 0")


def test_batch_rejects_input_paths():
    with pytest.raises(ValueError, match="input"):
        batch_files(1, "staged/config.yaml", "exit 0")


@pytest.fixture
def local_batch(tmp_path):
    shell = shutil.which("sh")
    if not shell or any(not shutil.which(tool) for tool in ("mktemp", "cp", "tar")):
        pytest.skip("Batch recipe execution requires a POSIX shell and utility commands")
    mount = tmp_path / "bucket"
    source = mount / "runs" / "local-run"
    source.mkdir(parents=True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    def run(filename="sweep.json", run_id="local-run", reviewed=None):
        if reviewed is None and (source / "run.sh").exists():
            reviewed = (source / "run.sh").read_bytes().decode()
        spec = _task_spec(filename, reviewed or "")
        (volume,) = spec["volumes"]
        flags, command = spec["runnables"][0]["container"]["commands"]
        return subprocess.run(
            [shell, flags, command.replace(volume["mountPath"], mount.as_posix())],
            env={**os.environ, "JUNCTIONRL_RUN_ID": run_id, "TMPDIR": scratch.as_posix()},
            capture_output=True,
            text=True,
            timeout=20,
        )

    return source, run


@pytest.mark.parametrize("filename, status", [("config.yaml", 0), ("sweep.json", 42)])
def test_batch_executes_in_scratch_and_archives_results(local_batch, filename, status):
    source, run = local_batch
    (source / filename).write_text("input", encoding="utf-8")
    (source / "plan.json").write_text("{}", encoding="utf-8")
    (source / "extra.txt").write_text("ignore", encoding="utf-8")
    (source / "run.sh").write_bytes(
        f"""set -eu
test -f {filename}
test -f plan.json
test ! -e extra.txt
mkdir results
printf 'result' >results/example.txt
echo example-stdout
echo example-stderr >&2
exit {status}
""".encode("utf-8")
    )

    result = run(filename)

    assert result.returncode == status, (result.stdout, result.stderr)
    assert result.stdout.endswith("example-stdout\nexample-stderr\n")
    assert not (source / "results").exists()
    with tarfile.open(next(source.glob("artifacts-*.tar.gz")), "r:gz") as archive:
        archived_files = {
            member.name.removeprefix("./"): archive.extractfile(member).read()
            for member in archive.getmembers()
            if member.isfile()
        }
    assert archived_files == {
        "run.sh": (source / "run.sh").read_bytes(),
        "plan.json": b"{}",
        filename: b"input",
        "results/example.txt": b"result",
        "run.log": b"example-stdout\nexample-stderr\n",
        "exit-code.txt": f"{status}\n".encode("ascii"),
        "attempt-id.txt": b"local-run\n",
    }


def test_batch_rejects_changed_runner_before_execution(local_batch):
    source, run = local_batch
    (source / "plan.json").write_bytes(b"{}")
    (source / "sweep.json").write_bytes(b"{}")
    (source / "run.sh").write_bytes(b"echo unexpected-execution")
    result = run(reviewed="exit 0")
    assert result.returncode != 0
    assert "checksum mismatch" in result.stdout
    assert "unexpected-execution" not in result.stdout


def test_batch_archives_staging_failure(local_batch):
    source, run = local_batch
    (source / "run.sh").write_bytes(b"echo script-ran\n")
    (source / "plan.json").write_text("{}", encoding="utf-8")

    result = run()

    assert result.returncode != 0
    with tarfile.open(next(source.glob("artifacts-*.tar.gz")), "r:gz") as archive:
        contents = {
            member.name.removeprefix("./"): archive.extractfile(member).read()
            for member in archive.getmembers()
            if member.isfile()
        }
    assert contents["exit-code.txt"].strip() == str(result.returncode).encode("ascii")
    assert b"sweep.json" in contents["run.log"]
    assert b"script-ran" not in contents["run.log"]


def test_batch_rejects_invalid_run_and_preserves_previous_archive(local_batch):
    source, run = local_batch
    assert run(run_id="../escape").returncode == 64

    archive = source / "artifacts-previous.tar.gz"
    archive.write_bytes(b"existing archive")

    result = run()

    assert result.returncode != 0
    assert len(list(source.glob("artifacts-*.tar.gz"))) == 2
    assert archive.read_bytes() == b"existing archive"
