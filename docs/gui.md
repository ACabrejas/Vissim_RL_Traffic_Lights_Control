# JunctionRL graphical workbench

Prepare a matched traffic experiment, run it locally and inspect the recorded evidence. The workbench opens in a browser on the same machine. This tutorial starts with a six-episode CPU study. Its results are useful for checking the software. One learner seed cannot establish a method ranking.

## Open a workspace

With JunctionRL installed, use the experiment extra and the SUMO setup for your platform to train. For example, from an activated environment in a source checkout, run

```sh
python -m pip install ".[experiment]"
junctionrl-gui --workspace my-study
```

The terminal prints the local URL. Use `--no-browser` to open it yourself. Without `--workspace`, drafts and jobs go under `JunctionRL` in your home directory. Choose a trusted, private workspace. Keep that directory and its job records when you reconnect. The server listens only on the IPv4 loopback interface. Other local processes may have access.

To inspect a completed run without training, give its folder as an argument. Keep each run directory intact when moving between machines. For example, after completing the [matched training example](experiments-runner.md#compare-two-decision-intervals-locally), open both runs together.

```sh
junctionrl-gui runs/matched-9s runs/matched-6s
```

No running simulator or model loading is needed for inspection. The optional folder pickers `--choose` and `--collection` use Tk. The collection picker looks for immediate child directories with a manifest. Explicit paths work without Tk.

## 1. Design a short experiment

With no run arguments, **Designer** opens a starter PPO study. Keep the protected cross, arterial demand, 108-second horizon and 9-second request interval. In **Study**, check learner 11, training traffic 101 through 106, validation 23 and held-out traffic 24 and 25. Keep the research recording for decision inspection.

![Designer with signal stages, timing and the starter budget](gui/designer.png)

For a second variant, enter 6 as the alternative decision interval. At the same horizon, the two intervals schedule 12 and 18 requests per episode. To repeat the study with more learners enter 11, 12, 13. Save a draft before leaving. Accepting a proposed edit updates the draft only.

## 2. Verify the inputs and start

Choose **Review & jobs**. The seed table preserves the order in each variant. Reusing traffic 101 for validation should block review until corrected. Six 108-second episodes give 648 simulated training seconds per learner. Checkpoint scoring, final validation and held-out evaluation add work. Allow disk space for checkpoints and logs beyond the recording limit.

![Study review with the four seed lists and local launch controls](gui/review.png)

Choose **Run locally**, inspect the per-variant YAML and destination, then choose **Confirm and run**. The local runner processes CPU variants in sequence. Each gets a fresh run folder. Training uses all listed learners before checkpoint validation, evaluation and reporting. If a dependency is missing, install the required extras in the environment that launches the workbench. Some algorithms require the advanced extra.

## 3. Follow a job and recover an interruption

**Local jobs** shows the current attempt, stage, checkpoint progress, output and errors. Closing a browser tab leaves the local worker running. Reopen the GUI against the same workspace and select the existing job. Starting another study creates a separate job.

![Completed local job with stage history, process logs and Open results](gui/jobs.png)

Use **Cancel job** and confirm to stop the selected attempt. After it stops, inspect **Errors** and **Execution details**. **Recover** starts a new attempt for the same job. Training resumes from its saved manifest and checkpoints where available. A failed post-training stage retries directly. Completed variants are retained. If the observer is interrupted, verify the process has stopped before recovery. Only recover jobs you created and trust. Never replace saved YAML or checkpoints to change a study in place.

## 4. Inspect the result

Choose **Open results** and select the learner. Validation refers to checkpoint selection. Final evaluation uses separate held-out traffic. Expand **Recorded software and source** for saved runtime versions, source revision and checkpoint. An unknown value means the evidence was unavailable.

![Training history, validation checkpoints and held-out traffic outcomes](gui/overview.png)

Select **Decisions**. Compare the requested stage with the intervals that actually ran. Minimum green, amber and all red can delay a request. Select an approach to inspect individual lane changes. The queue bars are recorded boundary snapshots. The movement arrows and destinations use catalogue geometry. Inspect **Agent inputs** for reconstructed features and **Measurements** for the reward evidence.

![Training decision with the north approach selected](gui/decisions.png)

For a comparison select two to six learners in **Experiments**. Inspect coverage and arrivals alongside time loss. Each difference subtracts that variant's reference from the learner. Check whether its sign changes between Fixed and Queue. In the training chart, choose a point with the arrow keys and Enter to open that episode. **Return to chart** restores the selection.

Matching traffic seeds gives both variants the same scheduled journeys. The reference controller can still produce different queues. For example, at Protected Cross the Fixed rule checks its green threshold at the next decision. A controller deciding every six seconds can request a change at 24 seconds. With nine-second decisions the same rule can request it at 18 seconds because the next decision would fall at 27. Compare each learner with the references recorded for its own interval.

## 5. Transfer settings or prepare an offline deployment

**Export definition** saves a portable planning file. On another installation with the same package version choose **Check definition file** in Review, inspect any differences and open a separate draft. The resolved plan documents the workload. Neither file is a count-based sweep. To share measured evidence, separately copy the completed run directory.

![Offline deployment dialog for one explicit training variant](gui/offline.png)

Choose **Export deployment plan**, select Google Cloud Batch or Slurm and a variant, then choose **Prepare ZIP** and download the archive. Repeat for each variant. Inspect the explicit YAML and recipe before use. No credentials are required and nothing is submitted. Resource choices and deployment instructions are covered in the [deployment guide](deployment.md).
