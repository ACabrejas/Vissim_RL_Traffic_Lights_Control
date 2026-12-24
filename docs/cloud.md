# Choose between local runs, containers and cloud runtimes

Start by timing a short local run. Record how long an episode takes, how many checkpoints you intend to keep and how much space the recordings occupy. Use [resource planning](performance.md) to estimate the size of the full study. If you move it to another machine, decide where the results will survive after the machine stops.

If you already have a training YAML file or a sweep, follow [Prepare a Google Cloud Batch or Slurm job](deployment.md). The scheduler recipes keep the simulation inputs separate from account details, machine allocation and storage.

### What leaves the workstation?

The default workbench runs studies locally. Exporting a deployment ZIP and [previewing one Batch variant](gui.md#6-preview-one-google-batch-job-offline) both write local files. You can compare the seeds and resource requests with the original study before anyone signs in.

For Google Batch, the Python operator and the workbench's experimental `--batch-live` mode use the signed-in Google Cloud CLI. Submission uploads the reviewed configuration, plan and run script to the chosen bucket and requests a job. The worker pulls the container image and writes the result archive to that bucket. Check who can read the storage and how long it will be retained. Compute, image storage and transfers can incur charges.

For Slurm, take the exported files to your cluster and follow the local submission procedure. The workbench cannot check the cluster's queue limits or the lifetime of its scratch directories.

## Decide where a job belongs

In JunctionRL, both SUMO traffic simulation and the default PPO training configuration execute on the CPU. A small multilayer perceptron policy stepping through microscopic intersections spends most of its wall time advancing vehicles in SUMO, so adding a GPU rarely speeds up early studies. Choose an execution environment by matching its simulator backend, installed extras and persistence model to what your task actually requires.

| Environment | Default SUMO backend | Verified status in this repository | Persistence |
| --- | --- | --- | --- |
| Local Windows | In-process `libsumo` | Benchmarks and replay verified on Python 3.11.5 with `libsumo` 1.29.0 | Local disk |
| Local Linux or Docker | Separate `traci` process | Container recipe shipped in `Dockerfile` based on `python:3.12-slim-bookworm` | Host bind mount at `/work` |
| Google Batch with the supplied CPU image | Separate `traci` process | One live collection through the Python operator. Browser submission tested with simulated responses. | Cloud Storage bucket and local attempt journal |
| Google Colab CPU runtime | Separate `traci` process | Unverified cloud launch with manual opt-in notebook cells | Temporary runtime disk |

The [Batch check](deployment.md) collected one synthetic episode in London (`europe-west2`) and verified its archive after download. The 12 seconds refer to simulated traffic. Provisioning, image transfer and shutdown add wall time and can affect the bill. For a training study, estimate these costs separately from the time spent learning.

Verified [deterministic replay and counterfactual branching](reconstruction.md) require Windows with in-process `libsumo` 1.29.0. Running those commands on Linux `traci` stops with a `RuntimeError`. When moving a run between platforms, record the simulator backend beside the evaluation results. Floating-point behaviour and backend defaults can differ across hosts.

## Understand the repository container

Choose the [Linux container](sweeps.md#build-and-run-a-local-linux-container) when you want the same entrypoint on a local Docker host and on a machine managed by someone else. Build the image once and record the image ID. A later build from the same source can pick up newer versions of dependencies.

The image uses Python 3.12 on Debian Bookworm, CPU PyTorch, the `experiment` extra and SUMO 1.29.0. It runs headless through TraCI and uses a non-interactive plotting backend. The compatibility import `rl_tsc` remains available. The image contains no commercial simulator, desktop session or scheduler client.

| Methods | Availability in the default image |
| --- | --- |
| PPO, A2C, DQN | Included through Stable-Baselines3 |
| Double DQN, Dueling DQN, Double Dueling DQN, C51, Rainbow, discrete SAC | Included through the package's PyTorch implementations |
| Recurrent PPO, Maskable PPO, TRPO, QR-DQN | Build with `docker build --build-arg JUNCTIONRL_EXTRA=advanced -t junctionrl-advanced .` to include SB3-Contrib |

The [method guide](methods.md) describes the action spaces each method can use. The default entrypoint accepts sweep plans for online training, evaluation and data collection. Notebook servers, film production and interactive playback are separate workflows. Keep the plan and outputs on external storage visible to the process, with a writable directory for each independent sweep.

## Prepare the optional Colab workflow

If you still want to try a hosted CPU notebook, open [Parallel collection and cloud training](../examples/parallel_and_cloud.ipynb). Its first two cells perform local arithmetic using `junctionrl.estimate`, and every remote action sits behind a separate boolean flag defaulting to `False`. Opening or running the notebook with its original flags starts no jobs and uploads no files.

Select a CPU runtime and review current provider limits before starting, because managed Colab runtimes impose time and resource ceilings and may terminate before a long training job finishes. Consult the [Colab FAQ](https://research.google.com/colaboratory/faq.html) for current runtime policies.

Prepare a checkout of an approved public repository inside the runtime and pin the exact commit you intend to test. Replace `replace-with-reviewed-commit` with a real commit identifier and record the output of `rev-parse HEAD` alongside your notes.

```sh
git clone https://github.com/ACabrejas/JunctionRL.git /content/JunctionRL
REVISION=replace-with-reviewed-commit
git -C /content/JunctionRL checkout "$REVISION"
git -C /content/JunctionRL rev-parse HEAD
```

Restrict hosted runtimes to public source code and synthetic traffic demand. Access tokens, private road networks, licensed Vissim material and private run outputs belong strictly in approved local or institutional environments. Placing a notebook or data file inside a hosted runtime transfers it to that service. Mount external storage only when you have explicit authorisation and genuinely need it, following the guidance on [Colab file access](https://research.google.com/colaboratory/faq.html#using-colab).

Set `CLOUD_CHECKOUT` to `/content/JunctionRL` and flip `INSTALL_ON_COLAB` to `True` to run the setup cell. That cell checks that Python is running on Linux with `/content` present and imports `google.colab` so it cannot execute by accident on a local workstation. It then installs `.[experiment]` in editable mode, pulling in the pinned SUMO 1.29.0 packages and Stable-Baselines3.

## Run the smoke test and check its scope

Once installation succeeds, enable `RUN_COLAB_SMOKE` to launch one minimal training check in `CLOUD_RUN`, which defaults to `/content/junctionrl-smoke`. The cell writes a temporary YAML configuration for one 30-second episode of `arterial` traffic on `protected_cross` with the `queue_sum` reward, CPU PPO (`n_steps` 10 and `batch_size` 5), learner seed 41, training seed 3001, validation seed 4001 and reserved evaluation seed 5001. It invokes `python -m junctionrl.cli train` with `RL_TSC_BACKEND` set to `traci` and refuses to start if `CLOUD_RUN` already exists.

A passing smoke test confirms that installation, SUMO over `traci`, one PPO rollout update, checkpoint publication and validation all connect cleanly in that runtime. It leaves long-horizon stability, wall-time scaling, control quality and exact parity with Windows `libsumo` untested. Remember that this hosted path remains unverified in the repository itself. Before investing in a larger study, measure throughput on the target machine, separate training, validation and evaluation seeds carefully and review the [experiment runner guide](experiments-runner.md).

## Preserve evidence and move runs safely

Local disk inside a hosted Colab runtime disappears when the session closes or resets. Review [Colab runtime storage](https://research.google.com/colaboratory/faq.html#where-is-my-code-executed-what-happens-to-my-execution-state-if-i-close-the-browser-window) before relying on a remote session for anything longer than a quick test.

After training exits cleanly, enable `BUILD_CLOUD_ARCHIVE` to package `CLOUD_RUN` into a ZIP file beside the directory. The cell checks for `CLOUD_RUN/validation.json` and stops immediately if it is missing. Finish or resume training before trying again. If an archive already exists, keep a separate copy of it. The cell refuses to overwrite it and prints the path and byte count on a successful build. Budget free disk space for both the live directory and the ZIP copy simultaneously. Transfer the archive down manually through the browser Files panel whenever you wish to keep a copy, because the notebook leaves every transfer decision with you.

An archive produced in this way holds `manifest.json`, `validation.json`, the `policies/` folder, saved checkpoint directories and `latest.json` pointers. Treat extracted model archives with the same caution you apply to executable code. Stable-Baselines3 checkpoints contain serialised Python objects, so extract and load them strictly from runs you trust and produced yourself. Keep the matching project commit and dependency versions recorded in `manifest.json` available when reopening a checkpoint locally.

Extract the archive into `runs/`. It already contains a top-level `junctionrl-smoke` directory. Check that `runs/junctionrl-smoke/manifest.json` exists before running this headless playback check on your local machine.

```sh
python -m junctionrl.watch --headless --run runs/junctionrl-smoke
```

To continue an interrupted experiment, keep the entire run directory intact and pass it to `junctionrl resume --run runs/junctionrl-smoke`. To compare a policy against matched baselines on held-out traffic seeds, run `junctionrl evaluate --run runs/junctionrl-smoke` under a consistent simulator setup and record any change of operating system or SUMO backend. When something behaves unexpectedly, follow the checks in [troubleshooting](troubleshooting.md), or continue exploring playback options in [watching a SUMO controller](watch.md).
