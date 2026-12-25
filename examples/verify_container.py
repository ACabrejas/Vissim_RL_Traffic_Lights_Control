"""Run python examples/verify_container.py junctionrl:ci on a Linux Docker host."""

import argparse
import json
import os
from pathlib import Path
from shutil import copytree
import subprocess
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

EPISODES = 12


def plan(failure=False):
    # Eight decisions per episode and per rollout keep saves frequent.
    train = {
        "id": "ppo", "kind": "train",
        "seed_counts": {"policies": 1, "training": EPISODES, "validation": 1, "evaluation": 1},
        "config": {
            "environment": {"kind": "junction", "scenario": "protected_cross",
                            "duration_s": 72, "decision_s": 9},
            "algorithm": {"name": "ppo", "device": "unknown-device" if failure else "cpu",
                          "parameters": {"n_steps": 8, "batch_size": 8, "n_epochs": 1}},
            "training": {"episodes": EPISODES, "checkpoint_every_episodes": 1,
                         "recording": {"profile": "research", "byte_limit": 10_000_000}},
        },
    }
    tasks = [train, {"id": "test", "kind": "evaluate", "train_task": "ppo"}]
    if not failure:
        tasks.append({"id": "sample", "kind": "collect",
                      "settings": {"scenario": "protected_cross", "duration": 36,
                                   "episodes": 1, "byte_limit": 10_000_000}})
    return {"root": "failure" if failure else "results", "seed": 6421, "tasks": tasks}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def docker_run(image, host, mount, *args, entrypoint=None):
    command = [
        "docker", "run", "--rm", "--pull=never", "--name", "junctionrl-" + uuid4().hex,
        "--network=none", "--user", f"{os.getuid()}:{os.getgid()}", "--env", "HOME=/tmp",
        "--cpus=2", "--mount", f"type=bind,source={host},target={mount}",
    ]
    if entrypoint is not None:
        command.extend(["--entrypoint", entrypoint])
    return [*command, image, *args]


def await_checkpoint(process, root):
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Sweep exited before interruption ({process.returncode})")
        if any(root.glob("task-ppo/run/policies/*/latest.json")):
            return
        time.sleep(0.02)
    raise TimeoutError("No PPO checkpoint published within 150 seconds")


def launch(image, host, mount, *, workers, failure=False, interrupt=False):
    config = plan(failure)
    (host / "plan.json").write_text(json.dumps(config), encoding="utf-8")
    command = docker_run(image, host, mount, f"{mount}/plan.json", "--workers", str(workers))
    name = command[command.index("--name") + 1]
    print(f"Running {config['root']} at {mount} with {workers} worker(s)", flush=True)
    process = subprocess.Popen(command)
    try:
        if interrupt:
            await_checkpoint(process, host / config["root"])
            subprocess.run(["docker", "kill", name], timeout=20, check=True)
            assert process.wait(timeout=20) == 137, "Expected a killed container"
            return
        code = process.wait(timeout=180)
        assert code == int(failure), f"Unexpected container exit {code}"
    finally:
        if process.poll() is None:
            try:
                subprocess.run(["docker", "rm", "-f", name], timeout=20)
            finally:
                process.kill()
                process.wait(timeout=10)
    return read(host / config["root"] / "summary.json")


def verify(root, summary, mount, resumes):
    assert summary["counts"] == {"complete": 3, "failed": 0, "blocked": 0}
    results = {t["id"]: t["result"] for t in summary["tasks"]}
    run = root / "task-ppo/run"
    config = read(run / "manifest.json")["config"]
    assert config["algorithm"]["name"] == "ppo"
    seed, = config["training"]["policy_seeds"]
    policy = run / "policies" / str(seed)
    latest = read(policy / "latest.json")["checkpoint"]
    checkpoint = policy / "checkpoints" / latest
    state = read(checkpoint / "state.json")
    assert state["completed_episodes"] == EPISODES and state["resume_count"] == resumes
    assert (checkpoint / "model.zip").stat().st_size > 0
    evaluation = read(run / "evaluation.json")
    assert evaluation["checkpoints"] == {str(seed): latest}
    assert [p["traffic_seed"] for p in evaluation["pairs"]] == config["evaluation"]["traffic_seeds"]
    assert read(run / "report.json")["policies"][0]["checkpoint"] == latest

    experience = (policy / "experience").relative_to(root).as_posix()
    datasets = {experience: EPISODES, "task-sample/data": 1}
    assert sorted(summary["datasets"]) == sorted(datasets)
    for path, count in datasets.items():
        assert read(root / path / "manifest.json")["metadata"]
        assert len(list((root / path).glob("*.episode"))) == count

    target = f"{mount}/results"
    assert summary["root"] == target
    assert results["ppo"]["run"] == f"{target}/task-ppo/run"
    assert results["ppo"]["validation"] == f"{target}/task-ppo/run/validation.json"
    assert results["ppo"]["policies"][0]["experience"] == f"{target}/{experience}"
    assert results["test"]["raw_measurements"] == "evaluation.json"
    assert read(run / results["test"]["raw_measurements"]) == evaluation


def trial(image, host):
    root = host / "results"
    launch(image, host, "/work", workers=2, interrupt=True)
    assert not (root / "task-ppo/result.json").exists()
    pointer, = (root / "task-ppo/run/policies").glob("*/latest.json")
    checkpoint = pointer.parent / "checkpoints" / read(pointer)["checkpoint"]
    completed = read(checkpoint / "state.json")["completed_episodes"]
    assert 0 < completed < EPISODES, f"Missed interruption window at episode {completed}"
    print(f"Interrupted after {completed} committed episode(s)", flush=True)
    recovered = launch(image, host, "/work", workers=1)
    verify(root, recovered, "/work", resumes=1)
    assert (checkpoint / "model.zip").stat().st_size > 0

    receipts = [root / f"task-{task}/result.json" for task in ("ppo", "test", "sample")]
    stamps = [path.stat().st_mtime_ns for path in receipts]
    relocated = launch(image, host, "/relocated", workers=2)
    verify(root, relocated, "/relocated", resumes=1)
    assert [path.stat().st_mtime_ns for path in receipts] == stamps
    assert relocated["datasets"] == recovered["datasets"]

    failed = launch(image, host, "/work", workers=1, failure=True)
    assert failed["counts"] == {"complete": 0, "failed": 1, "blocked": 1}
    assert {t["id"]: t["status"] for t in failed["tasks"]} == {"ppo": "failed", "test": "blocked"}
    print("Verified exit codes 137 (forced stop), 0 (resume and repeat), 1 (failed and blocked).")
    print(f"Persisted {EPISODES} training episodes, one collection and one matched evaluation.")
    print("Container sweep, checkpoint recovery, relocation and failure handling passed.")


def verify_explicit_run(image, host):
    fixture = Path(__file__).resolve().parent / "configs" / "recorded-junction.yaml"
    yaml = host / "portable training.yaml"
    # The GUI's detailed episode view uses the research recording profile.
    yaml.write_text(fixture.read_text(encoding="utf-8").replace("profile: diagnostic", "profile: research"),
                    encoding="utf-8")
    run = host / "explicit run"

    def invoke(mount, *args):
        print(f"Running junctionrl {args[0]} at {mount}", flush=True)
        command = docker_run(image, host, mount, *args, entrypoint="junctionrl")
        result = subprocess.run(command, stdout=subprocess.PIPE, text=True, timeout=120, check=True)
        return json.loads(result.stdout)

    normalized = invoke("/work", "check-config", "--config", yaml.name)["config"]
    assert normalized["training"]["recording"]["profile"] == "research"
    trained = invoke("/work", "train", "--config", yaml.name, "--run", run.name)
    assert trained["run"] == f"/work/{run.name}"
    manifest = read(run / "manifest.json")
    assert manifest["config"] == normalized
    assert manifest["runtime"]["sumo_backend"] == "traci"
    assert normalized["training"]["traffic_seeds"] == [30, 31, 32, 33]
    assert normalized["validation"]["traffic_seeds"] == [40]
    assert normalized["evaluation"]["traffic_seeds"] == [50, 51]
    policy_seed, = normalized["training"]["policy_seeds"]
    policy = run / "policies" / str(policy_seed)
    latest = read(policy / "latest.json")
    checkpoint = {str(policy_seed): latest["checkpoint"]}

    mount = "/relocated"
    run_path = f"{mount}/{run.name}"
    resumed = invoke(mount, "resume", "--run", run_path)
    assert resumed["run"] == run_path
    resumed_policy, = resumed["policies"]
    assert resumed_policy["policy_seed"] == policy_seed == 15
    assert resumed_policy["completed_episodes"] == normalized["training"]["episodes"] == 4
    assert read(policy / "latest.json") == latest

    validated = invoke(mount, "validate-checkpoints", "--run", run_path)
    validation = read(run / "checkpoint-validation.json")
    assert validated["validation"] == f"{run_path}/checkpoint-validation.json"
    assert validation["checkpoints"] == checkpoint
    assert validated["measurements"] == len(validation["pairs"]) == 4
    assert {pair["traffic_seed"] for pair in validation["pairs"]} == {40}

    evaluated = invoke(mount, "evaluate", "--run", run_path)
    evaluation = read(run / "evaluation.json")
    assert evaluated["evaluation"] == f"{run_path}/evaluation.json"
    assert evaluation["checkpoints"] == checkpoint
    assert [pair["traffic_seed"] for pair in evaluation["pairs"]] == [50, 51]
    assert all(set(pair["baselines"]) == {"fixed", "queue"} for pair in evaluation["pairs"])

    report = invoke(mount, "report", "--run", run_path)
    assert report == read(run / "report.json")
    assert report["routes_verified"] is True
    checked = invoke("/verify", "verify-report", "--run", f"/verify/{run.name}")
    assert {"evaluation.json", "report.html", "manifest.json"} <= set(checked["verified"])
    assert report["policies"][0]["checkpoint"] == checkpoint[str(policy_seed)]
    assert (run / "report.html").stat().st_size > 0
    assert len(list((policy / "experience").glob("*.episode"))) == 4
    print("Container explicit YAML workflow and relocated run passed.")
    return run


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image")
    parser.add_argument("--demo-run", type=Path, help="copy the verified explicit run to a new directory")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run without Python optimisation to enable verification.")
    if args.demo_run is not None and args.demo_run.exists():
        parser.error("--demo-run must name a new directory")
    with TemporaryDirectory(prefix="junctionrl-") as directory:
        host = Path(directory).resolve()
        trial(args.image, host)
        run = verify_explicit_run(args.image, host)
        if args.demo_run is not None:
            copytree(run, args.demo_run)
