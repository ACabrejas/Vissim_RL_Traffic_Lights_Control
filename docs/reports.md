# Read an experiment report

Training produces checkpoints and raw logs, while evaluation tests the finished policies against fixed and queue baselines on reserved traffic schedules. This chapter shows how to generate a report, verify that the plotted measurements belong to the current checkpoints, distinguish the three traffic splits and interpret every panel and paired difference inside `report.html`.

Start from a completed run such as `runs/lesson` from the [first practical exercise](first-run.md).

For the clean and dropout comparison figure and its source table, see the [Tempe i744 report workflow](benchmark-tempe.md#read-and-reproduce-the-comparison).

```sh
junctionrl evaluate --run runs/lesson
junctionrl report --run runs/lesson
```

If any learner checkpoint changes after evaluation, both `junctionrl report` and the multi-run dashboard builder refuse to proceed with a `ValueError` asking you to evaluate again. The guard compares checkpoint identifiers. It cannot detect changes made directly to the model weights under the same identifier.

## Check a copy on another computer

If a colleague sends you a report, keep its files together. A chart alone cannot tell you whether the evaluation table was replaced after the chart was drawn. From version 0.2.1, the report command writes `report-checksums.json` alongside the report. It records a SHA-256 digest for each generated chart, the HTML, CSV, JSON and Markdown summaries, the run manifest, the held-out evaluation and any validation tables present at report time.

Copy those files into a new directory, for example `review/lesson`. The following check works with the base package, without SUMO or the trained models.

```sh
junctionrl verify-report --run review/lesson
```

A successful check prints the verified filenames and exits with code 0. A missing file or changed measurement gives an error with exit code 2. If a file differs, recover the original copy before drawing conclusions. Running `report` again creates a new set of checksums and loses that comparison. For older reports without checksums, keep the original copy and ask the author for the source run.

The check covers the listed files. It cannot authenticate the sender, verify model weights or validate a recorded transition dataset. Use [the dataset checks](collection.md) for recordings. Treat the original path in `report.json` as a record of where the evaluation ran. The checksum check resolves filenames in the directory you specify.

When the Workbench finishes a local variant, it also saves `job-receipt.json`. Keep it with the report to trace that variant to its study, job, attempt and reviewed YAML. The attempt identifies the worker that finished the variant. A retry of a later variant leaves the earlier receipt in place.

## Separate training, validation and evaluation splits

Before reading a graph, confirm which traffic seeds produced it. `JunctionRL` separates traffic into three distinct roles inside the run configuration.

1. **Training traffic seeds** cycle in order across episodes inside `SeededEpisodes` while the neural network updates. A learner's return on episode 10 reflects both the changing weights and the specific arrival schedule drawn for that episode.
2. **Validation traffic seeds** test saved checkpoints on fixed traffic draws without updating the weights. Run `junctionrl validate-checkpoints --run runs/lesson` after training to score each retained checkpoint in the learner's committed history. For example, three retained checkpoints for each of four learners across five validation seeds require `3 × 4 × 5 = 60` extra simulations. An interruption can leave a saved model on disk before the learner publishes its name in `latest.json`. These extra copies are ignored. Older runs lack the history list, so JunctionRL compares their episode records. If two intermediate copies match the same history, validation stops. Use a verified backup to identify the committed copy before continuing.
3. **Evaluation traffic seeds** stay untouched until final scoring via `junctionrl evaluate`. Neither training nor checkpoint selection should inspect these draws.

Selecting a checkpoint because it scored lowest on the validation seeds consumes the independence of those validation draws. Report the final pre-committed checkpoint on the evaluation split, or reserve a separate test split whenever you perform checkpoint selection. The dashboard validator enforces basic isolation inside every run by checking that evaluation traffic seeds are unique, disjoint from training traffic seeds and matched identically in `scheduled` vehicle counts against every reference controller.

If you run `junctionrl validate-checkpoints` after a run finishes, rerun `junctionrl report --run runs/lesson` so `report.html` picks up the validation panel. Whenever checkpoints are updated, `dashboard.py` checks that `checkpoint-validation.json` reports `phase` equal to `validation` and matches the exact checkpoint names recorded in `evaluation.json`, raising a `ValueError` if the validation file is stale.

Read `routes_verified` in `report.json` to check whether the route files matched across controllers for each held-out seed. Older runs may only contain scheduled counts. The summary flags these comparisons as unverified. When comparing different runs, check the per-seed `routes_sha256` values across runs as well. A changed XML representation can produce a different digest even if the journeys are equivalent.

## Find the files inside a run directory

Open `summary.md` first for direct links to checkpoints, optional recorded experience, cumulative resources, mean paired time-loss differences and warnings for evaluation teleports or collisions. When `matplotlib` is installed, `junctionrl report` also writes static SVG companions (`training-*.svg`, `train-*.svg`, `resource-*.svg` and `paired-*.svg`) directly into the run folder using unsmoothed observations.

| File | Contents |
| --- | --- |
| `manifest.json` | Resolved configuration, traffic and learner seeds, runtime package versions and source revision |
| `policies/15/latest.json` | Pointer to the current checkpoint directory for example learner seed 15 |
| `policies/15/checkpoints/.../state.json` | Completed episode records, achieved budgets, resume counters and payload size |
| `policies/15/diagnostics.jsonl` | Update scalars, cumulative decisions, attempt number and elapsed time |
| `checkpoint-validation.json` | Retained checkpoint scores on each validation traffic seed and decision count |
| `validation.json` | Validation traffic results for the final policies |
| `evaluation.json` | Final policies alongside matched `fixed` and `queue` baselines per evaluation seed |
| `report.json` | Summary schema, paired differences, achieved budgets and the `all_policies_at_least_1500_episodes` flag |
| `report.html` | Self-contained offline explorer with embedded JSON measurements |
| `report.csv` | Paired difference rows with algorithm, reward, hold, seed, reference, metric and range |
| `summary.md` | Concise markdown digest with links to models, datasets, SVG figures and warnings |

Treat `report.html` as embedded data. The builder serialises run configurations and measurements inline as JSON (escaping `<` characters as `\u003c`), so review the file before sharing it publicly. Opening `report.html` in a browser never loads a model file or launches SUMO.

## Walk through the interactive explorer

Open `runs/lesson/report.html` and read the panels from top to bottom. The **Choose the comparison** bar filters by algorithm, run, scenario, reward, decision hold in seconds and learner seed (`All` displays every matching seed together). Below those filters, summary cards show `Distinct learner seeds`, `Episodes · longest run`, `Evaluation seeds` and `Mean scheduled · first learner`. When a single learner seed is selected, a notice explains that these results cannot measure variation across training seeds. If any learner was resumed, the notice also reports `resume_count` and `discarded` prefix decisions, since restarting can diverge from an uninterrupted run.

### Learning through training

Each line follows one learner seed across training episodes. Start with **Rolling window** set to `1` and check the first few episodes for zero arrivals, shortened runs or unexpected queue spikes. Verify that `scheduled` and `arrived` counts behave sensibly before trusting delays.

Then raise the rolling window to inspect the broader trend. At episode `k`, the explorer averages all finite readings inside the interval ending at `k` and spanning at most the chosen window length, so points earlier than the window length average fewer observations. Missing measurements are omitted from the mean. Changing **First episode** or **Last episode** crops the plot *after* smoothing, keeping boundary averages anchored to the full earlier history.

Switch **Training measurement** from `return` to physical outcomes such as `mean_queue_vehicles`, `vehicle_time_loss_s`, `arrived` or `switches`. A policy trained on rising demand can steadily improve its control choices while its reward return drops. Never compare raw `return` magnitudes across different reward definitions or scales. Use **Raw episodes · CSV** for exact unsmoothed numbers, **Displayed curve · CSV** for the windowed coordinates currently drawn and **Save plot · SVG** to archive the figure. The CSV preserves signed data for later analysis, while the SVG preserves the visual layout.

### Final policy on held-out traffic

This section draws a scatter plot where each dot pairs one trained policy with one reference controller (`fixed` or `queue`) under the same evaluation traffic seed. The plotted value equals `learner minus reference`, with a dashed horizontal line at zero indicating equal performance.

Suppose on evaluation seed 50, PPO records `900` vehicle-seconds of in-network time loss and the queue reference records `1,000`. The paired difference is `900 - 1,000 = -100` vehicle-seconds. Check how many vehicles were scheduled, entered and arrived for each controller before interpreting that difference. A controller can post lower in-network queue and lower time loss simply by admitting fewer vehicles: trips that never enter contribute no in-network loss, and arrival-only travel times exclude trips without a recorded arrival. The service table in `summary.md` shows these counts for each draw and controller, `report.json` records the same measurements under `service_by_draw`, and `junctionrl report` pairs the time-loss SVGs with entered and arrival comparisons when `matplotlib` is installed.

`not_inserted` is the scheduled count minus the number that entered (`S − I`). `inserted_without_arrival` is the number that entered minus the recorded arrivals (`I − A`); it can include removals when the simulator provides that evidence. `admission_fraction` (`I / S`) and `completion_fraction` (`A / S`) summarise those rates and remain `null` when scheduled demand is zero. Neither gap count measures the time vehicles waited outside the network. When the run can reconcile due vehicles, departure times and the episode cutoff, accrued system time includes both time before entry and time in the network. Missing legacy measurements appear as blanks rather than inferred zeros.

The summary table beneath the scatter plot reports `Pairs`, `Mean`, `Reference`, `Difference`, `Min Δ` and `Max Δ` for each trained policy across the evaluation seeds. Service count means use the same draws as the selected outcome. Repeated traffic draws improve precision for judging *that specific* trained checkpoint on the demand profile, yet they do not increase the number of independently trained policies. Compare spread across learner seeds before drawing conclusions about the algorithm itself. Export rows with **Paired measurements · CSV** and keep the matching **Save differences · SVG** alongside them.

### Saved policies on validation traffic

This panel appears automatically whenever `checkpoint-validation.json` is present and matches the evaluated checkpoints. From version 0.4.0, validation verification checks that each retained checkpoint in the learner's committed history has one matching validation row per reserved validation draw, with consistent phase, route fingerprints, and scheduled counts. A copied report directory without the local checkpoint history retains fewer verification guarantees even when its report checksums pass. Each point averages the validation traffic seeds at one checkpoint, plotted against `Completed training episodes` on the horizontal axis and following the **Outcome** selector above it. Read individual traffic draws and exact `decisions` counts inside `checkpoint-validation.json` whenever two checkpoints sit close together or when an episode ended slightly past an update boundary.

## Read the optimisation panel

The **Optimisation diagnostics** section plots scalars from `diagnostics.jsonl` capped at `state["decisions"]`, using cumulative training decisions on the horizontal axis. Each point comes from a native update boundary recorded when `model._n_updates` advanced. Remember that update scales differ sharply across methods. One PPO update can contain many epochs and minibatches over a rollout, while a replay learner can execute many gradient steps between successive captures. Whenever a run was resumed, check `attempt` and `elapsed_s` inside `diagnostics.jsonl` so timing is attributed to the correct attempt.

| Diagnostic family | What it describes | Caution when interpreting |
| --- | --- | --- |
| Actor loss (`train/actor_loss`) | Policy objective value for actor-critic methods | Sign and magnitude depend on the algorithm. Read together with entropy and executed greens. |
| Value or critic loss (`train/value_loss`, `train/critic_loss`) | Squared error fitting current return targets | Multiplying rewards by 10 multiplies squared error by 100. Targets shift during training. |
| Explained variance (`train/explained_variance`) | Fraction of variance in current return targets captured by the critic | Near 1 indicates a tight fit to current targets. Negative values indicate errors more variable than targets. |
| Entropy and entropy loss (`train/entropy_loss`) | Concentration of action probabilities | Check sign convention. Negative entropy moving toward zero usually signals more deterministic choices. For masked actions, maximum entropy shrinks when fewer stages are valid. |
| Approximate KL and clip fraction (`train/approx_kl`, `train/clip_fraction`) | Magnitude of policy movement per PPO update | Compare only within the same algorithm and update settings, alongside learning rate and validation traffic. |
| Replay TD loss and `probe/` estimates | Off-policy regression error and recent-buffer Q summaries | Low error on repeatedly visited states can coexist with poor coverage elsewhere. Both weights and sampled traffic shift over time. |
| Support edge mass (`train/support_edge_mass`) | Mass on the minimum and maximum atoms of C51 or Rainbow | Includes legitimate terminal mass at zero reward. Inspect `train/clipped_mass` and atom spacing before resizing bounds. |
| `resource/` and `sequence/` | Process timing, peak memory and recurrent batch padding | Peak RSS includes prior work in the same process and omits SUMO subprocesses. See [diagnostics](diagnostics.md) for exact definitions. |

A run executed without diagnostic logging leaves this panel empty with an explanatory notice. Saved model weights or optimiser states cannot reconstruct historical losses, entropy or KL divergence.

## Compare several runs

Pass one or more completed run directories to the dashboard module. Use the Run selector to switch between them in the offline explorer. The command also writes paired differences for every run to a CSV file beside the HTML report.

```sh
python -m junctionrl.experiments.dashboard --runs runs/lesson runs/second --output runs/comparison.html
```

Within each run, `dashboard.py` validates unique `(run, algorithm, scenario, reward, hold, seed)` identities, contiguous episodes numbered from `1`, unique evaluation seeds disjoint from training and matched baseline `scheduled` counts. It cannot verify that two separate runs used identical demand profiles, lane sensing, signal timing or evaluation protocols. Keep those checks in your own experiment notes and filter runs deliberately when two directories share the same evaluation seeds so matched draws are never counted twice.

For exact definitions of every scalar, replay probe, recurrent batch counter and resource metric plotted in the explorer, read [diagnostics](diagnostics.md). When you move from online runs to fitting policies on recorded datasets, continue to [batch learning](batch-learning.md).
