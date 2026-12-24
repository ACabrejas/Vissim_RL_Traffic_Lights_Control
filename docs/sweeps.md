# Orchestrate local sweeps across workers

Once a single saved run works reliably, studies typically combine several training jobs, their held-out evaluations and standalone baseline data collection. Running them sequentially wastes idle CPU cores, while launching multiple ad-hoc terminals risks reusing traffic seeds across jobs or exhausting disk space. `junctionrl.sweep` schedules independent jobs in spawned Python processes from one versioned JSON plan, derives disjoint seeds from a master seed and writes portable receipts so interrupted sweeps can pick up cleanly.

Install the experiment extra before launching a sweep.

```sh
python -m pip install -e ".[experiment]"
```

## Write a sweep plan and allocate disjoint seeds

Save the plan below as `sweep.json`. It uses short two-episode jobs so you can confirm that parallel execution, dependency ordering, evaluation and collection all finish cleanly before committing to a long study.

```json
{
  "root": "sweep-results",
  "seed": 6421,
  "tasks": [
    {
      "id": "short-dqn",
      "kind": "train",
      "seed_counts": {
        "policies": 1,
        "training": 2,
        "validation": 1,
        "evaluation": 1
      },
      "config": {
        "environment": {
          "kind": "single_cross",
          "scenario": "short_blocks",
          "duration_s": 30
        },
        "algorithm": {"name": "dqn", "device": "cpu"},
        "training": {"episodes": 2, "checkpoint_every_episodes": 1}
      }
    },
    {"id": "held-out", "kind": "evaluate", "train_task": "short-dqn"},
    {
      "id": "protected-data",
      "kind": "collect",
      "settings": {
        "scenario": "protected_cross",
        "duration": 60,
        "episodes": 2
      }
    }
  ]
}
```

Launch the sweep with two concurrent worker processes.

```sh
python -m junctionrl.sweep sweep.json --workers 2
```

Every task requires a unique `id` matching 1 to 64 lowercase letters, digits, hyphens or underscores, starting with a letter or digit. The three allowed task kinds are `train`, `evaluate` and `collect`. For `train`, follow the [single-junction training guide](agents.md) inside `config`, supply positive integer counts in `seed_counts` (`policies`, `training`, `validation`, `evaluation`) and omit explicit `policy_seeds` or `traffic_seeds` from `config`. Supplying explicit seeds inside a sweep training config raises a value error so the scheduler can guarantee separation across every task in the plan.

The scheduler expands the master `seed` (an integer from 0 to 2,147,483,647) in two stages. First it reserves one contiguous range covering the total episode count across all `collect` tasks, because the collector consumes sequential traffic seeds. Next it samples disjoint integers from the remaining range for every `train` task's policy, training, validation and evaluation groups. The resolved plan is saved to `sweep-results/sweep.json` before any worker starts.

Each `evaluate` task names one `train_task` in the same sweep, and each training task may have at most one evaluation task. During execution, `train` and `collect` tasks run first inside a `ProcessPoolExecutor` using the `spawn` start method, bounded by `min(workers, len(tasks))`. Only after all primary tasks finish does the scheduler submit `evaluate` tasks whose training dependency reported status `complete`. Any evaluation whose training task failed is marked `blocked` without wasting worker time.

Collection `settings` require `scenario` and optionally accept `duration`, `episodes`, `controller`, `profile`, `composition`, `pedestrians`, `byte_limit`, `demand`, `reward`, `reward_parameters` and `interventions`. Relative `root` paths resolve against the JSON file's directory when invoked from the command line. From Python, call `run_sweep(config, workers=2, base_directory=...)` inside an `if __name__ == "__main__"` guard so spawned worker processes can safely import your script on Windows and POSIX alike.

## Recover an interrupted sweep and inspect receipts

If a worker fails or the host stops mid-sweep, repeat the exact same command with the same plan and output root.

```sh
python -m junctionrl.sweep sweep.json --workers 2
```

You may change `--workers` on restart without altering the plan. Changing any task definition, seed or configuration value causes the scheduler to reject the existing `sweep.json` and ask for a new empty root directory. This safeguard prevents mixing incompatible runs under one summary.

| Path inside the sweep root | What it holds |
| --- | --- |
| `sweep.json` | Versioned, fully expanded task plan with all derived seeds. |
| `summary.json` | Aggregate `counts` (`complete`, `failed`, `blocked`), per-task statuses and portable relative `datasets` paths. |
| `task-<id>/result.json` | Completion receipt written once a task finishes cleanly. On restart, tasks with a receipt return immediately. |
| `task-<id>/run/` | Complete runner directory for a `train` task. Associated `evaluate` tasks write `evaluation.json`, `report.html`, `report.json`, `report.csv` and `summary.md` here. |
| `task-<id>/data/` | Compressed episode dataset written by a `collect` task. |

Interrupted `train` tasks verify that `manifest.json["config"]` still matches the sweep plan and resume from their latest checkpoint via `junctionrl.experiments.runner.resume`. Interrupted `collect` tasks skip episode IDs already committed inside `task-<id>/data/` and finish the missing sequential seeds. An `evaluate` task that exited before writing `result.json` runs `evaluate` and `report` again cleanly. As described in the [runner reference](runner-reference.md), resuming a training task can alter its subsequent random trajectory even when it restores published weights and replay buffers.

The command prints the JSON contents of `summary.json` and exits with status `0` when every task finishes cleanly, or status `1` if any task is `failed` or `blocked`. Each task's metrics stay tied to its own configuration and derived seeds in `sweep.json`, so you should interpret results from different scenarios, horizons or reward definitions on their respective scales.

## Budget storage and load recorded datasets together

Training tasks may include [training.recording](runner-reference.md#record-training-experience) inside `config.training`. Before launching any worker, the scheduler sums every collection task's `byte_limit` (default 1,000,000,000 bytes, minimum 65,536 bytes) together with `recording.byte_limit * len(policy_seeds)` for every recording training task. If that combined allowance exceeds 100,000,000,000 bytes (100 decimal GB), validation rejects the plan. Those numbers cover dataset shards alone, so reserve extra disk space for existing files, model checkpoints, full off-policy replay buffers, reports, archives and temporary staging directories.

When the sweep finishes, `summary.json` lists every completed dataset in `datasets` as a POSIX path relative to the sweep root. That list includes completed `collect` directories (`task-<id>/data`) and recorded training datasets (`task-<id>/run/policies/<seed>/experience`). Keeping paths relative lets you copy `sweep-results` to another machine and open all recorded data together.

```python
import json
from pathlib import Path
from junctionrl.offline import OfflineData

root = Path("sweep-results")
summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
data = OfflineData([root / path for path in summary["datasets"]])
for episode in data.episodes():
    print(episode.header["episode_id"], len(episode.rows))
```

In the short example above, `short-dqn` does not enable `training.recording`, so `datasets` contains only `task-protected-data/data`. When combining datasets from multiple tasks, keep different observation layouts, reward definitions and stage sets separate before building offline training batches.

## Build and run a local Linux container

Suppose the experiment must outlive the computer process that starts it. Keep the JSON plan and results on the host. A container can then finish, fail or be removed without taking the last checkpoint with it. The interface consists of a JSON file, a worker count and a writable directory. It requires no cloud account.

### Prepare an image and a working directory

Use a Linux machine with Docker and a clean source checkout. Save the plan above as `sweep.json` beside the Dockerfile. Run the following commands from that directory in Bash. The first command creates a separate directory for the job so the simulator does not need access to the entire checkout.

```sh
job=$(mktemp -d)
cp sweep.json "$job/"
git rev-parse HEAD
docker build -t junctionrl-sweep .
docker image inspect junctionrl-sweep --format '{{.Id}} {{.Size}}'
printf 'Working directory: %s\n' "$job"
```

Keep the revision, image ID and size in bytes with your run notes. A tag such as `junctionrl-sweep` can point to a new image after a rebuild. The build downloads the base image, system libraries, the CPU build of PyTorch and the [experiment dependencies](cloud.md). The build context admits the package sources, compatibility import, networks, report template and packaging documents. Checkpoints and local experiments are supplied separately.

### Run an explicit training file in the container

For a matched comparison, keep the policy and traffic seeds written in each YAML file. The following Bash commands use the small nine-second variant from [the training guide](experiments-runner.md#compare-two-decision-intervals-locally). Docker mounts only a temporary job directory. The output remains there when the containers exit.

```sh
set -e
trial=$(mktemp -d)
cp examples/configs/matched-9s.yaml "$trial/config.yaml"
local_run() {
  docker run --rm --cpus=1 --network none \
    --mount "type=bind,source=$trial,target=/work" \
    --entrypoint junctionrl junctionrl-sweep "$@"
}
local_run train --config config.yaml --run results
local_run validate-checkpoints --run results
local_run evaluate --run results
local_run report --run results
printf 'Report: %s/results/summary.md\n' "$trial"
```

If training was interrupted, use the same mounted directory and call `local_run resume --run results`. Then repeat the validation, evaluation and report commands. The image sets `OMP_NUM_THREADS`, `MKL_NUM_THREADS` and `OPENBLAS_NUM_THREADS` to one. The CPU limit on the container applies separately. For a scheduler, follow the [deployment guide](deployment.md).

### Run the plan

```sh
docker run --rm --cpus=2 --network none \
  --mount "type=bind,source=$job,target=/work" \
  junctionrl-sweep sweep.json --workers 2
```

The default command is `python -m junctionrl.sweep`, starting in `/work`. The path to the plan is relative to that directory. The plan's own `root` is relative to the directory containing the plan. In this example the host receives `$job/sweep-results/summary.json`. Use a local filesystem that supports file locks and atomic replacement. On a shared host, select an identity that can write the mounted directory. Check ownership before starting a long job.

Two workers can run two independent simulations. The CPU limit applies to the container as a whole. Each worker starts a separate SUMO process and connects over the container's loopback interface. The image sets `OMP_NUM_THREADS`, `MKL_NUM_THREADS` and `OPENBLAS_NUM_THREADS` to one. For a smaller machine, start with one worker and one CPU. Use `docker stats` during a short trial to assess memory before increasing concurrency. Allow space for the image, live datasets, checkpoints, replay buffers and any archive you intend to create. A collection byte limit covers that dataset alone.

### Inspect the result and try a restart

A successful sweep exits with status 0. A failed task or a blocked evaluation gives status 1. Read the individual task entries in `summary.json` to distinguish the two. An invalid plan can fail before a summary exists. Incorrect command-line syntax gives status 2. If the container was killed, the process may never have written a final summary. For example, a forced kill can give status 137. Check the checkpoint and task files on disk before drawing conclusions from an older summary.

Repeat the same command against the same directory. The scheduler reuses completed tasks and resumes unfinished training from the last published checkpoint. It can repeat work after that checkpoint. Read [recovery behaviour](runner-reference.md) before combining interrupted and uninterrupted runs. For a new experiment, give the plan a fresh root.

If you move the directory, keep its internal structure. Locate datasets by joining each relative `datasets` entry to the folder containing `summary.json`. An absolute path such as `/work/sweep-results` refers to the filesystem inside the container. Original receipts and reports retain paths from the process that wrote them. Rerunning the plan under a different mount refreshes the root, training paths and evaluation paths in the new summary without modifying the completed receipts. The evaluation measurements are in `evaluation.json` next to `report.json`.

### Check a build before using it for a study

From the checkout, run `python examples/verify_container.py junctionrl-sweep` on the Linux host. This short check uses disposable synthetic traffic. It exercises training, collection, evaluation, restart and failures. The [continuous integration runs](https://github.com/ACabrejas/JunctionRL/actions/workflows/tests.yml?query=branch%3Amain) record the image built from a particular source revision. Use the run for your revision when checking compatibility.

Headless Linux runs use TraCI. The verified replay and branching path still requires Windows with in-process libsumo 1.29.0 and the restrictions in [reconstruction](reconstruction.md). A dataset that is readable on both systems may describe a trajectory that cannot be regenerated on the other platform.
