# JunctionRL graphical workbench

Prepare a matched traffic experiment, run it locally and inspect the recorded evidence. The workbench opens in a browser on the same machine. This tutorial starts with a six-episode CPU study. Its results are useful for checking the software. One learner seed cannot establish a method ranking.

## Open a workspace

If this is your first experiment, start with the short lesson below. If you already have a study, choose where to enter.

| Goal | Where to go | What to check |
|---|---|---|
| Resume edits | **Studies** → search for the draft → **Edit draft** | Name, source and saved revision |
| Check someone else's design | **Home → Import definition** | Package version, differences and ordered seeds |
| Find an approved job | **Execution** → search for its ID | Attempt number, stage and last saved checkpoint |
| Explain a reported score | **Results** → open a learner | Held-out draw, reference and number of completed trips |
| Explain a signal | **Training decisions** → **Cite interval** | Request, actual colour and time span |
| Test a detector outage | [Tempe i744 recipe](benchmark-tempe.md#run-the-editable-preset) | Same checkpoint and traffic with and without the outage |

The local **Field guide** explains the view you are using. For blocked actions, see [operator questions and recovery steps](troubleshooting.md).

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

On **Home**, choose **Start with demo**. This opens an editable example without starting a job. The question for this lesson is whether requesting a signal change more often improves traffic flow over the same 108 seconds.

![Home with starting points, recent studies and execution status](gui/home.png)

**First study walkthrough** gives you the steps before you start. Both Home and Studies offer the demo, a research preset, the Tempe public benchmark and definition import. On a return visit, **Studies** lists your drafts first. **New study…** jumps to the starting points. **Designer**, **Compare** and **Inspector** also have shortcuts in the sidebar. On smaller screens, open the menu at the top left.

An **episode** is one simulated traffic period. At the protected crossing, keep arterial demand, 108 seconds per episode and a request every nine seconds. The controller can ask for a stage 12 times. Minimum green and clearance rules decide when the signal can change.

Keep learner seed 11. This identifies the training repeat. Traffic seeds specify the demand draws. Use 101 through 106 for training, 23 for validation and 24 and 25 for held-out evaluation. Keep research recording for the Inspector. New research drafts omit the demonstration's 1 MB recording cap and rely on per-volume free-space checks (`JUNCTIONRL_LOCAL_RESERVE_BYTES`, default 512 MiB) unless you set an explicit limit.

![Designer with signal stages, timing and the starter budget](gui/designer.png)

Hover over a **?** or move keyboard focus to it for help. Activate it to keep the text open. Press Escape to dismiss it. The **Field guide** includes metric definitions. When runs are loaded, press `/` outside a form to search them. To disable single-key shortcuts, open **Settings → Display**. In **Controller**, a policy maps observations to stage requests. The input profile determines what the policy can observe. The reward determines what it learns to optimise. Keep these fixed for the timing comparison. Inspect the profile's feature order and units before changing it. A higher reward under a different formula need not mean better service. For example, the demonstration uses native `queue_sum`. It adds the negative queue counts each second. The five-leg example below uses `queue_pln`. It divides the negative final queue by the actual decision duration. The same ending queue can therefore produce different rewards. See the [catalogue formulas](reward-reference.md) for the separate snapshot and interval scores.

In **Controller → Advanced parameters**, the box shows the value saved in this draft. Clear it to restore the algorithm default. The quick demo uses six rollout decisions and a batch size of six, while JunctionRL defaults for PPO are 128 and 32. In **Study budget**, **Go to setting** opens the field mentioned in a warning.

In **Study**, enter 6 as the alternative decision interval. At the same horizon, the two intervals schedule 12 and 18 requests per episode. To repeat the study with more learners enter 11, 12, 13. Name the draft and choose **Save draft**. Return through **Studies → Edit draft** in the same workspace. If the link has no matching source, reopen the original results. The Workbench will ask you to choose explicitly if the draft is unavailable. Accepting a proposed edit updates the draft only.

## 2. Verify the inputs and start

Choose **Review study** at the end of Study. You can also use **Review & jobs**. Proposal is optional.

Try setting validation traffic to 101. When review is blocked, select the conflict to return to the field and replace 101 with 23. Evaluating checkpoints on traffic already used for training would weaken the validation check.

Designer uses the same shared study preview (`POST /study/preview`) as the CLI and Python interface, showing ordered seeds, effective learning settings, worker limits, and any reviewed `signal_timing` or `fixed_green_s` overrides. Six 108-second episodes give 648 simulated training seconds per learner. Checkpoint scoring, final validation and held-out evaluation add work. Allow disk space for checkpoints, diagnostics and logs beyond any explicit recording limit.

The example uses a discount of 0.99 per decision. At nine seconds between requests, a reward about 621 seconds in the future carries half its weight. At six seconds this falls to about 414 seconds. The reference controllers also receive more frequent requests. Keep these differences in mind when interpreting any change in performance.

![Review with two decision intervals, discount half-lives and local launch controls](gui/review.png)

Choose **Run locally**, inspect the per-variant YAML and destination, then choose **Confirm and run**. If someone saves a newer revision before confirmation, reopen it in Studies and review it again. If two tabs of the same Workbench confirm the same saved version and configuration, check the first job before preparing a deliberate repeat. A lost reply can leave work running. Open the job ID shown in Execution before trying again.

Approved jobs enter the workspace's persistent local queue and process CPU variants in sequence, running independent learners up to the approved worker limit. Each variant gets a fresh run folder and completes training, checkpoint validation, held-out evaluation and reporting. If a dependency is missing, install the required extras in the environment that launches the workbench. Some algorithms require the advanced extra.

### Before scaling up

For a long study, start from **Research preset** or review the recording limit explicitly. A demonstration cap can stop training even with ample free disk space. This larger example exercises the workflow with one learner. It is deliberately demanding and provides no estimate of the performance of PPO across independent learners.

| Setting | Five-leg example |
|---|---|
| Scenario | Five-leg junction, arterial demand, 3,600 seconds, 6-second decision interval |
| Controller | PPO on CPU, `traffic_v1` inputs, `queue_pln` reward |
| Advanced parameters | `n_steps = 6`, requested `batch_size = 32` |
| Training | 1,500 episodes, checkpoint every 5, learner 11, one worker |
| Traffic | Training 101–106 in order, validation 23, evaluation 24 and 25 |
| Recording | Research every episode, no explicit cap |
| Comparison | Baseline only, no alternative interval |

This schedules 600 decisions per episode and 900,000 across training. A PPO rollout contains six decisions in this example. The requested batch of 32 cannot fit. The learner uses the six available samples for a minibatch. This is a stress case, not a tuning recommendation. Adding workers will not split the single learner. With five episodes between checkpoints, the first recoverable save is at 3,000 decisions. Each of 300 checkpoints also needs validation. These counts describe the workload, not elapsed time or total disk usage.

## 3. Follow a job and recover an interruption

**Execution** lists the jobs in the current workspace. Open the matching job ID. The attempt identifies one try at that job. A queued job may be waiting for another run. An active attempt shows its current stage.

- **Recent activity** can move between checkpoints. It tells you that the learner has been working on this attempt.
- **Last saved checkpoint** is the recovery boundary. If activity reaches episode 11 and only 10 are saved, recovery may repeat episode 11.
- **Possible stall** means the Workbench has observed no new learner decisions for at least 30 seconds. A slow save can also cause this. Check the last observation time and **Output** and **Errors**. If the connection breaks, reconnect and refresh before you act. A missing update alone cannot establish failure.
 Closing a browser tab leaves queued or running work active. Reopen the GUI against the same workspace and select the existing job. Starting another study from Experiment Designer queues a separate job.

For a local job created by an [external study client](study.md), select **Inspect study** in **Execution**. Match the approved study ID, question and ordered seeds with the original preview. Choose a held-out metric to see its unit, learner range and coverage. Expand the evidence for file paths and SHA-256 digests. Paired differences are right minus left. An incomplete study withholds comparisons. Reopen the snapshot after more variants finish. Use the external client's recovery command with the approved study ID and current attempt to recover that job.

![Completed local job with stage history, process logs and Open results](gui/jobs.png)

Use **Cancel job** and confirm to stop the selected attempt. After it stops, inspect **Errors** and **Job IDs, timestamps and exit code**. For ordinary Workbench jobs, **Recover** starts a new attempt for the same job. Training resumes from its saved manifest and committed checkpoints where available. If a recording cap is exhausted, repeating the unchanged attempt can hit the same limit. Choose **Open Studies**, open your saved draft, duplicate it, revise the recording allowance under Study and review the new job. For an external study use the [linked copy procedure](study.md). A free-space warning requires a different remedy. Check both the job output and temporary drives before recovery. A failed post-training stage retries directly, and completed variants are retained. If the observer is interrupted, verify the process has stopped before recovery. Only recover jobs you created and trust. Never replace saved YAML or checkpoints to change a study in place.

## 4. Inspect the result

In **Execution**, choose **Open results** to add a completed job to **Results**, then select the learner. Validation scores show how the retained checkpoints performed on the validation traffic. The ordinary local workflow evaluates the final checkpoint on separate held-out traffic. It does not automatically promote the lowest point on the validation curve. Expand **Recorded software and source** for saved runtime versions, source revision and checkpoint. An unknown value means the evidence was unavailable.

Choose one held-out traffic seed to inspect a specific draw. Check the seed shown by the export button before saving JSON. The overview URL retains that selection on reload. Opening a learner from a single-draw comparison carries the draw into Final evaluation. Compare scheduled, admitted and completed trips before reading time loss. A controller can appear faster by admitting fewer vehicles. For multiple draws, the percentages average the rate on each draw with equal weight.

![Training history, validation checkpoints and held-out traffic outcomes](gui/overview.png)

Open **Inspector** or select **Training decisions** from a learner. Read the episode number and its training traffic seed. A held-out traffic seed in Overview is a different observation. Compare the requested stage with the intervals that actually ran. Minimum green, amber and all red can delay a request. Select an approach to inspect individual lane changes. The queue bars are recorded boundary snapshots. The movement arrows and destinations use catalogue geometry. Inspect **Policy inputs** for reconstructed features and **Measurements** for the reward evidence.

![Recorded decision comparing a requested stage with the stage that ran](gui/decisions.png)

### Compare the two intervals

In **Results → Run library**, select two to six learners and choose **Compare**. When you first open two folders containing three learners each, the workbench selects all six. Open **Coverage & source reports** and check that each learner has results for both traffic seeds 24 and 25. If a draw is missing, select the remaining draw to inspect its measurements. The workbench withholds paired averages until coverage is complete.

**Matched routes** means the saved route digests agree across learners, Fixed and Queue for each held-out traffic seed. Older results may show **Seeds and counts only**. The same number of scheduled vehicles can follow different routes, so treat those comparisons as provisional. A conflicting digest blocks pairing. **Export CSV** includes the route digest and pairing status for each learner and draw.

Choose **Time loss** and compare the arrivals and admissions alongside it. A controller that admits fewer vehicles can accumulate less time loss. Switch the reference from Fixed to Queue and look for a change of sign. Each difference subtracts the reference from the learner on the same traffic draw.

Even on identical routes, Fixed and Queue can produce different results for each interval. At Protected Cross the Fixed rule checks its green threshold at the next decision. A controller deciding every six seconds can request a change at 24 seconds. With nine-second decisions the same rule can request it at 18 seconds because the next decision would fall at 27. Compare each learner with the references recorded for its own interval.

On a long series, narrow the visible range first. A trailing mean reduces the influence of individual peaks. Read the raw observation as well. A missing episode interrupts the line and restarts the mean. The line may show fewer points than the source. Choose **CSV** on the chart for the observations in view. The separate comparison CSV contains evaluation results.

To investigate a point on a training curve, focus the chart, use the arrow keys to select an episode and press Enter. Choose **Decisions** beside the learner of interest. This link requires a recording of that episode. **Return to chart** restores the selection. These recordings show training traffic. A held-out score alone cannot tell you which signal changes produced it.

### Follow up a recorded decision

If you spot a request that waited through several signal changes, keep both ends of the wait in **Notebook**. The [investigation lesson](research.md) shows how to cite the intervals, save a hypothesis and compare two decision intervals with the same traffic. The offline comparison helper uses fixed rules. **Propose only** lets you review the changes without starting a worker. An external AI client can plan, correct and interpret studies through the study interface. The Notebook has no embedded model. **Run and report** authorises one local study and returns a report to the note. You can keep using the ordinary **Run locally** workflow independently.

## 5. Transfer settings or prepare an offline deployment

Use the file that matches your purpose.

| What you want to keep | What to save |
|---|---|
| Edits you may undo or continue | **Save draft** in this workspace or **More → Export draft** for a file |
| A design to share | **Review & jobs → Share or import study definition → Export definition** |
| A record of the expected workload | The resolved plan |
| An offline deployment recipe | **Export deployment plan**, once per variant |
| Measured evidence for inspection | The intact completed run directory |

**Export definition** saves a portable planning file. On another installation with the same package version choose **Home → Import definition → Check definition file**, inspect any differences and choose **Open as new draft**. The new draft starts with one local worker. Changing the worker count preserves the definition ID. Reordering the seeds changes the ID because the order can affect training. The resolved plan documents the workload. Keep the explicit seed lists when reproducing a study. A count-based sweep generates new seeds. To share measured evidence, separately copy the completed run directory.

![Offline deployment dialog for one explicit training variant](gui/offline.png)

Choose **Export deployment plan**, select Google Cloud Batch or Slurm and a variant, then choose **Prepare ZIP** and download the archive. Repeat for each variant. Inspect the explicit YAML and recipe before use. No credentials are required and nothing is submitted. Resource choices and deployment instructions are covered in the [deployment guide](deployment.md).

## 6. Preview one Google Batch job offline

The Workbench can show the exact plan for one CPU training variant. You can check the traffic and policy seeds, machine size and destination before asking for access to a cloud project. Preview works without a Google login. Without a Batch option, the Workbench keeps the local controls and offline ZIP export available.

Start the workbench with the preview option enabled.

```sh
junctionrl-gui --workspace my-study --batch-preview
```

1. Open the starter study in **Designer**. Keep the nine-second interval for the first variant and add a second with a six-second interval. Go to review and choose **Review Batch**.
2. Select the second option, **Variant 1**, and confirm the interval reads **6 s**. The first option is **Baseline**, so the receipt counts your selection as variant 2. Use the fictional identifiers below for this exercise. Keep passwords, tokens and key files out of the form.
3. Choose **Prepare review**. Expand **Reviewed YAML and deployment files**. Compare the ordered seed lists with `config.yaml`. Inspect `job.json` for the worker resources, time limit and destination. This step writes a journal under the workspace's `batch` directory. It never uploads the files.
4. Close the browser, reopen the same workspace with the preview option and find **Batch history** under **Execution**. An unchanged review reuses its job identifier. A change of variant or target requires a separate review.

| Field | Example for local review only |
| --- | --- |
| Project ID | `trial-local` |
| Region | `us-central1` |
| Bucket name | `trial-local-directory` |
| Service account email | `worker@trial-local.iam.gserviceaccount.com` |
| Container image | Copy the complete image reference below. |

```text
us-central1-docker.pkg.dev/trial-local/repo/demo@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
```

Preview does not check project permissions, credits, prices or whether the named image exists. See the [deployment guide](deployment.md) before considering a real job.

## 7. Use Google Batch with explicit approval

**Live mode can incur charges.** The experimental browser controls were tested with simulated provider responses. Review the [deployment guide](deployment.md) first. Use a trusted private workspace and a configured local Google Cloud CLI with an authorized account. Confirm the account, project, permissions, worker identity and budget with the project owner. Keep the fictional preview values out of live jobs. The Workbench checks operator estimates against a [workspace spending limit](cloud-budget.md). Actual charges can exceed estimates.

### Set the workspace policy

Open **Settings → Cloud** in the normal Workbench. **Allow cloud spending** starts off. Off blocks new cloud submissions and retries, including credit-funded work. Local work, offline review and history stay available. Switching off does not stop existing jobs or their charges. Use a live session to monitor or cancel them.

Choose the billing currency, enter **Maximum cloud spend per investigation** and select **Save changes**. You can do this while spending stays off. Only an authorised operator should turn the switch on and save again. Zero blocks submissions. Saving changes invalidates outstanding approvals and never starts a job. A saved limit survives switching off and reopening this workspace. Preview sessions always stay offline.

![Example only, showing a saved GBP limit in a temporary workspace](gui/cloud-settings.png)

The Workbench, CLI and Python share the same setting for this workspace. Study clients can read it. Keep control of the local browser, shell and workspace files with the operator. An unrestricted local process can change files or invoke operator tools.

### Review one attempt

Start a separate live session only when authorized. Choose one of `--batch-live` and `--batch-preview` per launch.

```sh
junctionrl-gui --workspace my-study --batch-live
```

1. Check the **LIVE** banner. Choose **Review Batch** and prepare one CPU variant, or open **Execution → Batch history** in the same workspace. Opening the window, reading history and preparing the review use local records only.
2. Check the YAML, ordered seeds, project, region, bucket, service account, pinned image, machine, CPU, memory and task duration. Choose **Add estimate**. Enter the gross cost before credits and explain the assumptions, including compute, disks, storage, logs and transfers. Choose **Save estimate**. Check the remaining allowance and obtain spending approval for this exact review digest and attempt. A time limit cannot bound the total bill.
3. Choose **Review live submission**. Check the details again, enter the displayed attempt ID exactly and acknowledge the spending approval. **Submit live job** uploads the reviewed files and requests execution. **Back** discards the confirmation.
4. Reopen **Batch history** and choose **Refresh status** to contact Batch. The last provider observation can be older than the saved receipt. Closing a tab or stopping the Workbench leaves the job running. If the session changes, reload and reopen the saved attempt. If submission is uncertain, refresh the original attempt and reconcile it with an administrator before considering another submission.

If an interruption left a reservation for the current attempt and the ledger can prove staging never started, Batch history offers **Reconcile local reservation…**. You can use it with spending off. Reopen the receipt after reconciliation, then review and approve the new quote before staging. If a legacy receipt lacks a storage guard, use **Prepare review** to obtain a guarded recipe after resolving any earlier provider work.
5. To stop active work, choose **Cancel attempt**, match the ID, acknowledge possible costs and lost work, then choose **Confirm cancellation**. Refresh until the provider confirms the outcome. Retained storage can still incur charges. With spending enabled after confirmed cancellation or failure, **Prepare retry** creates a new review. It starts from the beginning and needs fresh spending approval and confirmation.
6. After scheduler success, copy the exact `artifacts-…tar.gz` basename from that attempt's log into **Archive basename** and choose **Retrieve and verify**. Downloads can incur transfer costs. Check the displayed SHA-256 and storage generation. The generation identifies the specific version read from storage. Older receipts may show **Unknown**. Save any draft before choosing **Import evidence**. Use **Trust and import** only for a trusted source. The Workbench reloads **Results → Run library** with the recorded evidence and leaves models unopened.

If an action fails, reopen history before acting again. Do not reset or copy an uncertain journal to force a retry. Check remaining resources and charges with the project owner. Slurm remains available through offline ZIP export.
