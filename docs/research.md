# Investigating a recorded decision

At 36 seconds the controller asks for stage 7. At 45 seconds stage 7 turns green, just as the controller asks for stage 6. Which request did the signal serve? Would asking every six seconds instead of every nine shorten the wait?

This lesson uses the **Notebook** in the [graphical workbench](gui.md). You will record what happened, decide how to measure the wait and prepare one local study. You can stop after reviewing the proposal. If you choose to run the study, the workbench returns the measurements and a separate interpretation to your note. You decide whether to investigate further.

The **offline comparison helper** uses fixed rules to prepare one decision interval comparison and summarise verified measurements. Your written question records the purpose. Your settings determine what runs. This workflow needs no AI model, hosted account or scheduler.

For planning and interpretation by an external AI agent, use the [study interface](study.md). To inspect its local results in the same workspace, open **Execution → Inspect study**.

[Open an example note](gui/research-note.png) or [inspect the comparison screen](gui/research-plan.png). The screenshots use three learner seeds. This lesson uses two, so the preview will show a smaller training budget.

## 1. Save a baseline

Install the [workbench and experiment dependencies](install.md) in a Python environment of their own. To write notes and review proposals without training, the `gui` extra is sufficient. The following commands also install the software needed for the optional local run.

```sh
python -m pip install "junctionrl[gui,experiment]==0.6.0"
junctionrl-gui --workspace signal-study
```

Keep this workspace in a private directory. It holds the notebook, drafts and job history. Return to the same directory when you reopen the workbench. If you have completed the [workbench lesson](gui.md), you can use its workspace instead.

In **Designer**, start with the protected crossing and PPO on the CPU. Name the draft *Nine seconds*. Use the following settings for a short check of the workflow.

| Setting | Value for this lesson |
| --- | --- |
| Junction and traffic | `protected_cross`, arterial demand |
| Duration and decision interval | 108 seconds, one request every 9 seconds |
| Learner seeds | 11, 12 |
| Training traffic | 101, 102, 103, 104, 105, 106 |
| Validation traffic | 23 |
| Held-out traffic | 24, 25 |
| Training episodes and checkpoint spacing | 6 episodes, save every 2 |
| Recording | Research profile, every episode, 1,000,000 bytes per learner |
| Local workers | 1 |

In **Study**, leave the alternative interval empty and choose **Save draft**. You will add the comparison when you plan the investigation. If the saved revision already contains both intervals, keep it and skip adding a second alternative later.

The baseline reserves different traffic for training, checkpoint selection and final evaluation. Changing a decision interval changes how often a controller acts. Keeping the horizon fixed gives both settings the same duration of traffic exposure. Over 108 seconds the controller makes 12 requests at nine seconds and 18 requests at six seconds.

## 2. Record a question

You can start before you have any recordings. Choose **Notebook → New note** and use the question and fields below. Leave out claims about specific events until you can cite them. If you already have a recorded run, follow the next steps to attach evidence.

### Trace the wait

Choose **Execution → Open results**, select a learner and open **Decisions** for a recorded training episode. To use a run you copied from elsewhere, reopen the same workspace with its run directory. For example, replace `runs/lesson` with the folder that contains the run manifest.

```sh
junctionrl-gui --workspace signal-study runs/lesson
```

Choose a decision that requested a change. Select its first executed interval and choose **Cite interval**. Advance through the recorded intervals until the requested stage first receives green. Cite that interval too. Check the actual signal colours even when the latest request names a different stage.

The timing below is a worked example. Your run may produce different requests and timings. Record the values you actually see.

| Time in the episode | What the recording shows |
| --- | --- |
| 36–39 s | Stage 7 requested. Stage 1 still has green. |
| 39–42 s | Amber |
| 42–45 s | All red |
| 45 s | Stage 7 receives green. The new request is for stage 6. |

The interval at 36 seconds establishes the request. The one at 45 seconds establishes the first matching green. Together they give a signal response of 45 − 36 = 9 seconds. The trace alone tells you little about the delay experienced by individual vehicles.

### Write the note

Choose **Write note** if you selected intervals. Enter your name under **Author**. A suitable first entry might read as follows.

| Field | Example |
| --- | --- |
| Question | Does a six-second decision interval shorten the wait for a requested green? |
| Hypothesis | More frequent decisions could shorten some waits. |
| Intended test | Compare nine and six seconds with the same learner seeds and scheduled journeys. Count requests that never receive green. |
| Uncertainty | Minimum green and clearance may explain the entire wait. More frequent requests could also replace pending requests. |
| Status | Inconclusive |

For a recorded event, select both sources under **Evidence and claims**. Write the elapsed time under **New claim** and set **Evidence type** to **Reconstructed**. Use **Observed** for values read directly from the recording and **Inferred** for an explanation that still needs testing. The **Role** field lets you identify evidence that supports or contradicts the hypothesis.

To record a calculation alongside the claim, expand **Add a measurement**. For this example, enter *Wait for green*, define it as *time of first matching green minus time of request*, use seconds as the unit and enter `9`. This value belongs to the cited event. The study below calculates a separate average over many events. Choose **Add claim** when the sources and text are ready.

Choose **Save note**. Use **View decision** to return to each cited interval. If a later observation changes your interpretation, choose **Append entry** and record why. The earlier entry remains available with its original evidence and status.

Choose **Export note (JSON)** to keep the revision history, claims and evidence identifiers together. Keep the source recording separately. To check a moved recording, reopen the intact run folder in the same workspace. A second identical copy can make the source ambiguous. Close the duplicate before trying again. If the recording changed, locate the original before using it as evidence. Append a correction to explain any change in interpretation.

## 3. Decide what to measure

Open the note and choose **Plan investigation**. Under **Saved revision** select *Nine seconds*. If two drafts share a name, compare the draft and source identifiers below the list. Expand **Full draft and source IDs** to check the draft against its Designer address. Verify the cited recording separately under **Source decisions**. Enter `6` in **Alternative interval in seconds**. A blank field keeps the saved study exactly as it stands. A study with one setting can produce a descriptive report. Comparing intervals requires two settings.

Choose one **Measurement** before looking at the outcomes.

### Signal response during training

Choose **Signal response · training** for the question in this lesson. Each request starts a clock. A request for a stage already receiving green has a response of zero seconds. While a request is pending, repeating it preserves the original start time.

- **Served** means the stage received green. At a decision boundary, the workbench credits a matching green before considering a different request. This is why the example at 45 seconds counts as served.
- **Superseded** means a different request replaced the pending one before its green began.
- **Unserved** means the request was still pending at the end of the episode.

Only served requests enter the mean. For each learner the workbench adds the waits from all requested training episodes and divides by the number of served requests. A lower mean can occur if the controller replaces more of its slow requests. Always compare the three counts alongside the mean. This measurement requires the research profile on every episode and supports up to 5,000 decisions per episode.

### Vehicle time loss on held-out traffic

Choose **Vehicle time loss · held-out** if the question concerns the vehicles. The unit is vehicle-seconds of total time loss per held-out traffic draw. The workbench averages draws within each learner. Check how many vehicles entered and finished their journeys in the [evaluation report](reports.md). A setting that admits fewer vehicles can accumulate less time loss.

Validation scores the retained checkpoints. The ordinary local workflow evaluates the final checkpoint. Validation traffic supplies neither measurement. If you want to change the question, update your note before previewing the study.

## 4. Review the plan

The notebook supports one local CPU worker, up to 64 learner seeds and at most one alternative decision interval. The combined recording allowance across all learner runs cannot exceed 100 GB. For other comparisons, use the [ordinary study controls](gui.md).

Enter the **Reviewer** name and choose **Preview plan**. This reads the saved settings and checks the selected evidence. You can still change the measurement or return to Designer.

1. Check the saved revision, interval order and all four seed lists. Expand **Definition and provenance** to inspect the exact settings in each variant.
2. Check the CPU workload. Two intervals × two learner seeds give four learner runs. At six episodes each, expect 24 requested training episodes and 2,592 simulated seconds. The four learner datasets together have a 4,000,000-byte allowance. Checkpoints, logs, validation and evaluation require additional resources. A learning algorithm may finish a rollout beyond the requested episode count. Simulated seconds do not predict elapsed time on your machine.
3. Under **Offline comparison helper**, expand **Inspect the exact request**. Check the question, hypothesis, intended test, uncertainty, selected citations, base revision and proposed change. Remove unwanted evidence from the entry before proceeding. After a run the helper summarises verified measurements and coverage with citations.

### Propose only

Choose **Propose only** to review a suggestion without launching anything. Read the rationale, expected outcome and uncertainty. Compare the settings in **Comparison before and after**. Follow the source decisions if the justification depends on a recorded event.

- To add a standard coverage explanation, enter a reason such as *Explain which observations you would exclude before pairing* and choose **Request correction**. Review the revised proposal and expand **Review history** to see the earlier one. The reason stays in the history. Every correction for this comparison adds the same explanation and leaves the authorised settings unchanged. For a different study, edit and save the draft in Designer.
- To close the proposal without changing a draft, enter a reason and choose **Reject**.
- To keep it, choose **Accept as new draft**. The original stays in **Studies**. Repeating acceptance does not create a second copy.

You can end the lesson here. To run an accepted comparison later, reopen the note, start a new preview with the **new draft** and leave the alternative empty. The draft already contains both settings.

If you want to see the underlying exchange, run `python examples/research_agent.py` from the unpacked source archive. It prints a request, a proposal and a correction without reserving a job. This separate example uses three learner seeds. The accompanying `examples/research_agent.md` describes the fields in each record.

### Run and report

If you have verified the plan and want to run it now, choose **Run and report** and then **Confirm run and report**. This one confirmation authorises local configuration, execution and reporting for the displayed study. The workbench checks the saved revision, evidence, settings and workload again before starting. A different target, extra variant or change to the ordered seeds falls outside that instruction.

**Execution** follows both variants under one job ID. The worker trains each variant, validates its checkpoints, evaluates it on held-out traffic and writes the results. You can close the tab. To reconnect, reopen the same workspace and choose the existing investigation in **Notebook**. Reopening or refreshing cannot create another run. The worker stops after reporting. Only a new instruction from you can start another study.

## 5. Check the report

Start with **Measured results**. The denominator is the number of learner and traffic positions expected in each variant. In the lesson, signal response has 2 × 6 = 12 positions per variant. A held-out comparison would have 2 × 2 = 4. These counts describe the evidence used to pair settings. Each training episode can contain many requests.

| Check | What to look for |
| --- | --- |
| Expected | Every learner and requested episode or held-out draw |
| Verified | Positions with usable evidence across the variants |
| Matched | Verified positions with matching scheduled journeys |
| Coverage | Complete only when all expected positions match |

Matching seed numbers alone cannot establish that vehicles took the same routes. Missing files, unusable evidence or mismatched routes prevent a paired estimate. If a learner had no served requests, the mean response is undefined. In either case, keep the finding inconclusive and examine the counts.

For a complete pair, read **Alternative minus baseline**. The workbench calculates a mean for each learner at each interval and subtracts the nine-second result from the six-second result for that learner. It gives each learner equal weight in the final mean. A negative difference means a lower value at six seconds. Look for differences in sign between learners. One learner cannot tell you how the result varies with training seed.

Expand **Measurements and coverage** to check the numbers. Match the identifiers in **Rule-based commentary** with **Source files and hashes**. Use **Job and attempts** to identify the study and worker attempts behind the report. The interpretation is a reading of the measurements. It cannot change the observations or authorise another job. Return to the note to append your own conclusion and any contrary evidence.

## Recovering your work

| What happened | Next step |
| --- | --- |
| A citation is missing, changed or ambiguous | Reopen the same workspace with one intact copy of the original run. The workbench checks the recording and manifest against the saved citation. A genuinely different recording needs a new citation. |
| The study or note changed during review | Open the latest entry and saved revision. Preview them again and check the changes before giving a new instruction. |
| You lost the connection after confirming | Check **Execution** for the recorded job ID before taking any other action. If submission is uncertain, retain the workspace and investigate the existing attempt. |
| A job stopped or failed | Inspect the completed variants, progress and errors. Follow the [local recovery procedure](gui.md#3-follow-a-job-and-recover-an-interruption). Recovery is explicit and keeps the job ID with a new attempt. |
| Measurements are present but interpretation failed | Choose **Retry commentary**. This reuses the saved measurements without training or evaluating again. |

Keep the notebook workspace and the run folders together when backing up your work. Notes retain references and file fingerprints. A copy of the notebook alone cannot reproduce a decision recording.
