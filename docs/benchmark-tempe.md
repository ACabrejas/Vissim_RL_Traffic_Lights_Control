# Compare controllers on Sim2Signal Tempe i744

Use the `tempe_i744` preset in JunctionRL 0.6.0 to compare a saved policy and five reference controllers on the same scheduled traffic. The preset also pairs the policy and the queue-based references with a repeatable loss of one queue observation.

## Run the editable preset

The Workbench and the terminal use the same starting configuration. Choose one route to avoid training twice. To inspect the prepared design without training, stop at **Review study** in the Workbench or after `check-config` in the terminal.

### In the Workbench

Install the [training tools](install.md) with `python -m pip install "junctionrl[gui,experiment]==0.6.0" "matplotlib>=3.8,<4"`. Run `junctionrl-gui --workspace tempe-workspace`. A GUI-only installation supports design and review.

1. Choose **Home → Tempe i744**. In **Scenario**, inspect the four stages, 17 incoming lanes and one-second requests. Keep 300 seconds for the short exercise.
2. Open **Study → Evaluation**. Under **Held-out evaluation**, inspect the reference controllers and keep **Detector dropout** enabled. Check lane `118_744_0`, fault seed 1041, window 90–240 s and duration 60 s.
3. Choose **Save draft** and **Review study**. Verify the benchmark source, route windows, checkpoint schedule and workload. If local execution is intended, choose **Run locally**, check the resolved YAML and destination, then **Confirm and run**.
4. In **Execution**, open the completed job and choose **Inspect study**. In **Held-out results**, inspect the verified variant’s **Clean controller results by draw** and **Matched detector-dropout comparison**. Use **Download comparison data (CSV)** or **Download comparison figure (SVG)** when available. **Open results** leads to the wider [run library](gui.md).

If a download is unavailable, check that reporting finished, Matplotlib was installed when generating the files, and the variant and its checkpoint evidence passed verification. A missing fault measurement is unknown. It cannot be counted as zero.

### In the terminal

Activate a fresh Python environment. Use the [installation guide](install.md) if you need to select a SUMO backend or check your environment.

```sh
python -m pip install "junctionrl[experiment]==0.6.0" "matplotlib>=3.8,<4"
junctionrl preset tempe_i744 --output tempe.yaml
junctionrl check-config --config tempe.yaml --preview
junctionrl train --config tempe.yaml --run runs/tempe
junctionrl validate-checkpoints --run runs/tempe
junctionrl evaluate --run runs/tempe
junctionrl report --run runs/tempe
junctionrl verify-report --run runs/tempe
```

### What both routes measure

The default is a workflow check with one CPU PPO learner and two 300-second training episodes. It saves a checkpoint after each episode, scores both on validation window 40 and freezes the final checkpoint for held-out evaluation. The three held-out windows each have a clean arm. The same checkpoint and scheduled routes are used for each corresponding dropout arm. A study using the full source windows sets `environment.duration_s` to 1200 before preview and training. This change applies to training, validation and evaluation. Each episode starts with empty roads and uses a fixed cutoff.

In Python, `junctionrl.experiments.presets.get_preset("tempe_i744")` returns the same editable configuration. An external client can use that configuration in the [study interface](study.md). Review the effective controller settings, fault schedule and workload before approving the study identifier.

## Source trace and signal plan

The [pinned Sim2Signal SUMO case](https://github.com/DaRL-LibSignal/Sim2Signal/tree/3d191f1a2b30b8dd8965544d9705895d64d210d5/data/raw_data/tempe/i744) supplies the network and one authored trace for traffic light 744 in Tempe. Sim2Signal used ADOT and ASU signal data processed with the UTDF conversion project. The installed package carries the asset attribution, licence and citation information in `junctionrl/data/tempe_i744.LICENSE.md`. [Source attribution and CC BY 4.0 data terms](https://github.com/DaRL-LibSignal/Sim2Signal/blob/3d191f1a2b30b8dd8965544d9705895d64d210d5/DATA_LICENSES.md)

The network has 21 controlled links and 17 incoming lanes. JunctionRL uses four protected stages in the order below. The adapter removes the permissive south-to-west left from the north–south through stage and its clearance, keeps that turn in its protected left stage and adds an all-red. All controllers use 9–50 second green bounds, 5 seconds of amber and 2 seconds of all-red. Requests use one-second decision boundaries in the preset.

| Stage | Protected movement group | Frozen Webster green (s) |
| ---: | --- | ---: |
| 0 | East–west through and right | 19 |
| 1 | East–west left and U-turn | 9 |
| 2 | North–south through and right | 11 |
| 3 | North–south left | 14 |

The source uses one-second simulator steps and spans source seconds 27000–34200. It supplies 6,313 cars across ten edge-to-edge movements. The south-to-east and west-to-south right turns and both east/west U-turns have no scheduled trips in the trace. The preset takes a prefix of each assigned window. Episode second zero corresponds to the start of its source window. Vehicle IDs, route edges and vehicle type parameters are preserved.

| Role | Route seed | Full source interval (s, end excluded) | Scheduled in full window |
| --- | ---: | --- | ---: |
| Training | 30 | 27000–28200 | 1058 |
| Training | 31 | 28200–29400 | 1054 |
| Validation | 40 | 29400–30600 | 1051 |
| Held-out evaluation | 50 | 30600–31800 | 1052 |
| Held-out evaluation | 51 | 31800–33000 | 1052 |
| Held-out evaluation | 52 | 33000–34200 | 1046 |

All six windows come from a single source trace. Treat the three held-out windows as within-trace comparisons. Repetition and additional learner seeds leave source trace coverage at one. The network and source-route digests are checked against pinned assets. Use each evaluation row's emitted route SHA-256 to check pairing across controllers and fault arms.

## Reference controllers and fault scope

**Fixed** and **Queue** are the ordinary references. The preset adds the three references below under `evaluation.reference_controllers`. Preparing other vehicle-only junction studies with these references requires one-second decisions, a finite maximum green and settings qualified for the target network. Existing studies keep their reference defaults.

| Reference | Effective policy and sensing |
| --- | --- |
| Webster | Cycles through four frozen green durations. The 81-second cycle includes all four 7-second clearances. SUMO 1.29's cycle adaptation tool calibrated the plan only on the full training interval 27000–29400. Preview records the tool revision, calibration route digest and executable plan digest. The tool assumes hourly flows and specified saturation and loss terms. Short samples, saturation and spillback can limit the calibration. |
| Detector-actuated | Checks vehicle presence in the final 25 m of lanes with a green connection for the active stage. After minimum green it advances in cycle order after a 3-second gap, or at the 50-second maximum. JunctionRL applies this rule through its shared stage clock. |
| Max-pressure | Scores feasible stages by summing each green movement's service weight times its estimated upstream movement queue minus its receiving-lane queue. The preset estimates movement queues using equal shares across each incoming lane's allowed destinations and sets unit service weights. These values are modelling assumptions. Ties keep the current target if eligible and otherwise follow feasible stage order. |

Webster's calibration input is separate from validation and held-out traffic even when the workflow check uses 300-second prefixes. The [SUMO tool documentation](https://eclipse.dev/sumo/docs/Tools/tls.html#tlscycleadaptationpy) explains the calibration assumptions. [Max-pressure formulation](https://doi.org/10.1016/j.trc.2013.08.014)

The preset's `evaluation.detector_dropout` replaces the halting count for incoming lane `118_744_0` with zero at decision times during a 60-second interval. The fault seed 1041 and each held-out route seed determine the start within episode seconds 90–240. The report shows the actual half-open interval for each route. This changes the learned policy's observation and the Queue and Max-pressure inputs. Detector-actuated uses presence in a detection zone, and Fixed and Webster use timing. Those three references appear in the clean evaluation.

The fault is evaluation-only. The simulator still measures the true queues and counts service normally. Once actions diverge, the resulting traffic and service can diverge too. This fault models a single queue observation replaced by zero and requires a vehicle-only junction with native observations. A custom observation profile is rejected during preview.

## Read and reproduce the comparison

Start with the per-window scheduled, entered and arrived counts. Check the vehicles that never entered and those still in the network at cutoff, then interpret mean queue in vehicles and in-network time loss in vehicle-seconds. Time loss excludes vehicles that never enter. For each eligible controller, `report.json` gives the clean and dropout measurements and their signed difference (dropout minus clean). Keep the matched window and frozen checkpoint identity with any reported difference.

With Matplotlib available, the report writes `comparison.csv` and `comparison.svg`. The CSV records each measured controller, condition and traffic window with the emitted route, network and source-demand digests, the checkpoint where applicable, the fault interval and the service and congestion measurements. The two figure panels plot mean queue and recorded arrivals. Unaffected references have clean points only.

![Mean queue and recorded arrivals for one PPO learner and five references across three matched 300-second Tempe windows, with separate markers for clean and dropout](results/tempe-i744-comparison.svg)

An earlier Windows workflow check produced the figure above using one PPO learner and three 300-second held-out windows from the same authored trace. Its figure and 27-row table come from the verified report. For example, in window 51 the learner's dropout changed 55 decision observations, while both arms recorded 261 scheduled, 261 entered, 132 arrived and a mean queue of 32.07 vehicles. Coincident outcomes in this window show why the observation changes and traffic results are recorded separately. [Download the comparison CSV](results/tempe-i744-comparison.csv)

Keep the saved run directory, including its manifest, evaluation and validation files, and the learner checkpoint metadata. On a local copy, verify the saved report, regenerate it and verify its new receipt.

```sh
junctionrl verify-report --run review/tempe
junctionrl report --run review/tempe
junctionrl verify-report --run review/tempe
```

Report regeneration reads saved measurements and checkpoint metadata. It runs offline without SUMO or model weights. The report receipt checks the CSV and SVG bytes and the report verifier reconciles the summary with saved measurements. The bounded recipe demonstrates a matched comparison on the selected windows. General performance claims require independent demand and a training budget appropriate to the research question. [Reading the report](reports.md)
