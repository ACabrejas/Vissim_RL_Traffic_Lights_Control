# Find the code and tests behind a result

Suppose you change how long a signal stays amber. The first place to check is the signal clock. Then run a simulator test to see when the new green actually reaches the road. Finally inspect a recorded decision that spans the change. These checks answer different questions, and a correct clock alone cannot tell you whether the controller received the right observation.

Use the tables below to follow a change through the package. Start with the operation the user performed and look up the modules and tests involved. If a test skips, check which optional dependencies it requires before relying on the result.

From a source checkout, the following checks need no simulator or learning library.

```sh
python -m pip install -e ".[test]"
python -m pytest -q -s tests/test_coverage.py
junctionrl algorithms
```

The inventory compares this page with the package tree, command parser, algorithm registries, configuration validator and direct dependency declarations. It prints the versions and licence labels found in the active environment. It cannot establish scientific validity, fitness for a particular network or permission to distribute a third-party binary.

## Source map

Module names below are relative to `junctionrl`. For example, `junction_env` corresponds to `src/junctionrl/junction_env.py`. Test names are relative to `tests/`. Run a row with a command such as `python -m pytest -q tests/test_stages.py`. Internal helper modules appear here so that a change to the public interface can be traced to the relevant implementation.

| Operation and manual chapter | Modules | Acceptance check |
| --- | --- | --- |
| [Operate an approved study](study.md) | `study`, `study_catalog`, `study_results` | `test_study.py`, `test_study_catalog.py`, `test_study_results.py`, `test_gui_inspect.py` check discovery, approval, coverage and paired comparisons |
| [Control cloud spending](cloud-budget.md) | `deployment.budget`, `deployment.journals`, `deployment.study` | `test_cloud_budget.py`, `test_cloud_study.py`, `test_study_workspace.py` check the operator switch, spending commitments and agreement across clients |
| [Design a study and inspect results](gui.md) | `gui`, `gui.__main__`, `gui.app`, `gui.adapter`, `gui.draft_store`, `gui.execution`, `gui.runner`, `gui.job_progress`, `gui.deploy`, `gui.batch`, `gui.evidence` | `test_gui_installed.py`, `test_gui_runner.py`, `test_local_queue04.py`, `test_training_progress04.py`, `test_gui_deploy.py`, `test_gui_batch.py`, `test_batch_acceptance.py`, `test_batch_evidence.py` check the local server, job lifecycle, offline export and Batch review |
| [Investigate a recorded decision](research.md) | `gui.notebook`, `gui.research_plan`, `gui.research_agent`, `gui.investigation`, `gui.completion`, `gui.research_metrics` | `test_research_notebook.py`, `test_research_agent.py`, `test_research_investigation.py`, `test_research_worker.py`, `test_research_metrics.py`, `test_research_completion.py` check citations, review history, execution, paired measurements and recovery |
| [Prepare a scheduler job](deployment.md) | `deployment`, `deployment.__main__`, `deployment.batch`, `deployment.slurm`, `deployment.runner`, `deployment.operator`, `deployment.resources`, `deployment._storage_guard`, `deployment.evidence` | `test_deployment.py`, `test_deployment_batch.py`, `test_deployment_slurm.py`, `test_deployment_operator.py`, `test_deployment_resources.py`, `test_cloud04_recovery.py`, `test_cloud04_evidence.py` check plans, provider recipes and recovery with local fixtures |
| [Time a request](timing.md) and [schedule stages](stages.md) | `control`, `plans`, `stages` | `test_control.py`, `test_plans.py`, `test_stages.py` cover holds, clearances and forced changes |
| [Build traffic](experiments.md) and [serve pedestrians](pedestrians.md) | `demand`, `fleet`, `pedestrians`, `pedestrian_network` | `test_traffic_profiles.py`, `test_pedestrians.py` check schedules, vehicle classes and crossing service |
| [Choose a simulator](interfaces.md) and [launch SUMO](first-run.md) | `simulators`, `simulators.sumo`, `sumo`, `sumo_tools` | `test_simulator_api.py`, `test_sumo.py` check capabilities and simulator control |
| [Run a two-stage layout](layouts.md) | `scenarios`, `experiment`, `gymnasium_env` | `test_scenarios.py`, `test_experiment.py`, `test_gymnasium_env.py` check movement definitions, results and episode termination |
| [Build a staged junction](junctions.md) | `junctions`, `junction_builder`, `junction_env` | `test_junctions.py`, `test_junction_env.py` check network generation and the stage-request interface |
| [Run a corridor](sumo-corridor.md) | `corridor_network`, `corridor`, `corridor_env`, `corridor_run`, `corridor_plots` | `test_corridor_env.py`, `test_corridor_run.py`, `test_corridor_sim.py` check joint actions and network measurements |
| [Run the Tempe benchmark](benchmark-tempe.md) | `tempe_i744`, `reference_control`, `detector_fault`, `experiments.comparison_figure` | `test_tempe_i744.py` checks pinned geometry and route windows |
| [Use an existing Vissim network](vissim.md) | `simulators.vissim`, `simulators.vissim.environment`, `simulators.vissim.session`, `simulators.vissim.network`, `simulators.vissim.signals` | `test_vissim.py` checks COM interactions against doubles. Live control requires Windows, a compatible licensed installation and site checks |
| [Replay a fixed plan in UXsim](uxsim.md) | `simulators.uxsim` | `test_uxsim.py` exercises the fixed-plan adapter. The online experiment runner uses SUMO |
| [Interpret an observation](observations.md) and [select a reward](reward-reference.md) | `observations`, `measurements`, `rewards`, `reward_catalog`, `reward_catalog_measurements`, `online_rewards`, `experiments.interval`, `experiments.observation_profile`, `experiments.reward_combination` | `test_observations.py`, `test_observation_profile04.py`, `test_rewards.py`, `test_reward_catalog.py`, `test_reward_combination04.py`, `test_manual_index.py` check inputs, scoring and generated reference entries |
| [Train and resume](runner-reference.md) | `cli`, `experiments.config`, `experiments.runner`, `experiments.storage`, `experiments.traffic`, `experiments.policy_worker`, `experiments.presets`, `experiments.housekeeping`, `experiments.exposure`, `experiments.local_storage`, `experiments.progress` | `test_lifecycle.py`, `test_advanced_runner.py`, `test_parallel_learners04.py`, `test_presets04.py`, `test_housekeeping04.py`, `test_exposure04.py`, `test_local_storage04.py` cover checkpoints, recovery, worker isolation, configuration and storage |
| [Choose a learner](methods.md) | `experiments.algorithms`, `experiments.features`, `experiments.policies`, `online_registry`, `online` | `test_online_agents.py`, `test_policy_inputs.py`, `test_advanced_runner.py` check action spaces, preprocessing, inference and model storage |
| [Record episodes](collection.md) and [read them offline](offline.md) | `experiments.recording`, `collection`, `dataset`, `offline` | `test_collection.py`, `test_offline.py` check dataset integrity, projections and linked families |
| [Fit a policy or estimate its values](batch-learning.md) | `batch_learning` | `test_batch_learning.py` checks targets, validation isolation, reward units and reloads |
| [Reconstruct a decision](reconstruction.md) | `reconstruction`, `counterfactual` | `test_reconstruction.py` checks replay and branching. Respect the qualified simulator, layout and version limits |
| [Allocate local workers](sweeps.md) and [estimate resource use](performance.md) | `sweep`, `estimate`, `experiments.worker_limits` | `test_sweep.py`, `test_estimate.py`, `test_parallel_learners04.py` check task dependencies, seed allocation, worker limits and disk arithmetic |
| [Read diagnostics](diagnostics.md), [report](reports.md) and [watch](watch.md) | `experiments.diagnostics`, `experiments.reporting`, `experiments.receipts`, `experiments.dashboard`, `experiments.figures`, `experiments.evidence`, `traffic_accounting`, `watch` | `test_diagnostics.py`, `test_dashboard.py`, `test_watch.py`, `test_portability.py`, `test_qa040_traffic.py`, `test_qa040_validation.py` check probes, committed records, demand, pairing and playback |

## Public commands

Use `--help` on a command or subcommand for the installed arguments.

| Installed command | Entry point | Purpose |
| --- | --- | --- |
| `junctionrl` | `junctionrl.cli:main` | Manage an experiment or a dataset |
| `junctionrl-gui` | `junctionrl.gui:main` | Open the local workbench |
| `junctionrl-deploy` | `junctionrl.deployment:main` | Export scheduler files for review |
| `junctionrl-compare` | `junctionrl.experiment:main` | Compare controllers on a two-stage layout |
| `junctionrl-corridor` | `junctionrl.corridor_run:main` | Run the corridor comparison |

| Under `junctionrl` | Input and result |
| --- | --- |
| `algorithms` | Registry, accepted settings and supported environment kinds |
| `preset` | List starting configurations or export a named preset as editable YAML |
| `storage` | Inspect a run directory or preview and confirm cleanup of selected logs |
| `study` | Discover installed capabilities, preview a request, operate one approved study and inspect results as JSON |
| `check-config` | Read training YAML and print the normalized settings and package version. Add `--preview` for training and evaluation exposure |
| `train`, `resume` | Start from YAML or continue a run directory from its committed checkpoints |
| `validate-checkpoints` | Score saved policies on the reserved validation traffic |
| `verify-report` | Check a copied report against its checksums and reconcile current summary claims with saved measurements |
| `evaluate`, `report` | Run the final paired evaluation, then build summaries and plots |
| `collect`, `inspect` | Write episodes from JSON settings, then check dataset integrity |
| `branch` | Reproduce a selected decision and write linked alternatives |

Additional modules run directly with `python -m junctionrl.watch`, `python -m junctionrl.sweep`, `python -m junctionrl.estimate` and `python -m junctionrl.experiments.dashboard`. The [Python interface guide](interfaces.md) covers environment creation, custom controllers and the distinction between model checkpoints and datasets.

## Algorithm acceptance

Use the three integration levels in [the method guide](methods.md). **Environment** means a policy can interact with a Gymnasium environment. **Experiment** adds registered training, saving, recovery and evaluation. **Research workflow** adds recording, diagnostics, reporting and playback. The table describes available operations. A short fixture establishes that an operation ran with particular settings. It cannot certify every combination of simulator, platform, parameter and network.

| Online methods | Level and scope | Evidence to request on changes |
| --- | --- | --- |
| `ppo`, `a2c`, `dqn` | Research workflow, experiment extra. DQN requires one discrete request | Check the complete runner lifecycle including replay recovery for DQN |
| `trpo`, `recurrent_ppo`, `maskable_ppo`, `qrdqn` | Research workflow, advanced extra. QR-DQN requires one discrete request. Masks require vehicle-only timing | Check per-episode memory reset, action masks, quantile logs and deterministic evaluation |
| `double_dqn`, `dueling_dqn`, `double_dueling_dqn`, `c51`, `rainbow`, `discrete_sac` | Research workflow, local implementations using the experiment extra. One discrete request | Check the learner and replay round trip, then verify the chosen network with a short held-out rollout. The learner unit tests use CartPole |

An unregistered Gymnasium policy starts at the environment level. Registration alone does not demonstrate checkpoint recovery or the research workflow. For a new provider, exercise interrupted training, evaluation and report generation, then compare deterministic requests before and after loading.

| Batch methods | Scope |
| --- | --- |
| `bc`, `fqi`, `cql`, `bcq`, `iql` | CPU references. Fit, save, reload and request a stage from a flat observation. A callable can drive a fresh collection. These methods have their own training loop |
| `fqe` | Fixed-policy action-value estimation. Supply a deterministic policy for continuation. The estimator cannot choose requests |

## Online configuration

The five top-level YAML sections are `environment`, `algorithm`, `training`, `validation` and `evaluation`. All are required. See [the runner example](runner-reference.md) for a complete file. Check the expanded manifest to see which defaults were applied.

| Environment keys | Interpretation |
| --- | --- |
| `kind`, `scenario`, `duration_s` | Required. Select `single_cross`, `junction` or `corridor`, a matching layout and a positive integer horizon in seconds |
| `demand` | Defaults to arterial for corridors and balanced elsewhere. Alternatively supply equal-length lists under `N`, `E`, `S`, `W`. Each integer rate is 0–3,600 vehicles/h in equal-duration bins |
| `composition`, `pedestrians` | Default cars and zero walkers. Choose a fleet preset or vehicle-class shares summing to one. Walking demand is an integer from 0 to 3,600 people/h per junction |
| `reward`, `reward_parameters` | Default queue sum at one intersection, network reward on corridors. Supply a parameter mapping only for a compatible catalogue entry |
| `spacing_m`, `focus_junction` | Corridor only. Override link spacing with at least 25 m. Select the local reward junction by zero-based index, initially 0 |
| `fixed_green_s` | Junction only. Set the fixed reference's requested green threshold between the configured green bounds. With default timing these bounds are 6 and 45 s, and the threshold is 24 s. Requests follow the decision interval and clearance still applies |
| `signal_timing` | Junction only. Override `minimum_green_s`, `maximum_green_s`, `amber_s` or `all_red_s` in simulated seconds. A change requires fresh review, and traffic signals still enforce the configured clearance intervals |
| `observation_profile` | Junction with raw policy inputs only. Supply `version: 1`, ordered `fields` including remaining time, and `history` from 1 to 8. A profile changes policy inputs and requires fresh review |
| `reward_combination` | Junction only. Supply `version: 1` and `terms` with each catalogue `name`, positive `weight` and optional `parameters`. The preview lists the applied equations. Exact replay is unavailable |
| `decision_s`, `stage_indices` | Staged junctions only. Hold requests for a positive integer number of seconds, initially 3. An ordered subset requires at least two distinct valid stage indices and must serve every controlled movement |
| `interval_reward` | Junction only. Replaces the default reward. Set `objective` to queue, squared, total_squared, speed or loss. Set positive `discount_s` and `scale`. Holds must divide the episode. The runner sets or checks gamma against exp(−decision_s / discount_s) |

| Learner and phase keys | Interpretation |
| --- | --- |
| `name`, `device`, `inputs`, `parameters` | The learner name is required. Device defaults to CPU. The default `traffic_v1` transforms queue counts to q/(5+q), scales clock inputs and one-hot encodes staged-junction current and target stages. Choose `raw` for the original observation vector. Older manifests without an input version retain raw inputs |
| `episodes`, `policy_seeds`, `checkpoint_every_episodes` | Required under training. Use positive episode and checkpoint counts and a list of distinct learner seeds. Native rollouts can overshoot the requested budget |
| `traffic_seeds` | Required under training, validation and evaluation. Use disjoint lists or a mapping with `start` and `count`. Seeds run from zero to 2,147,483,647. Training reuses the list cyclically |
| `reference_controllers` | Held-out evaluation only. Select `webster`, `detector_actuated` or `max_pressure` with reviewed settings. Requires a vehicle-only junction with one-second decisions and a finite maximum green |
| `detector_dropout` | Held-out evaluation only. Specify `lane_id`, `seed`, `start_s`, `end_s`, `duration_s` and `fallback` (zero). Requires native vehicle-only junction observations and a window covering an eligible decision for every offset |
| `tensorboard`, `recording` | Optional under training. Set the first to true for TensorBoard. Omit recording to keep only the ordinary training outputs |
| `profile`, `every_episodes`, `byte_limit` | Recording options. Choose minimal, research (default) or diagnostic. Default cadence is every episode. The per-policy dataset limit defaults to one billion bytes, with a minimum of 65,536. The configured sum across policies must stay within 100 billion bytes. Reserve separate space for checkpoints and logs within your total budget |

### Algorithm parameters

Settings that depend on training progress use a decision budget. Where a switch takes longer than a hold, this budget is an upper bound. Check the actual decision count before assuming an exploration or replay schedule reached its endpoint.

Use `junctionrl algorithms` to check the permitted subset for a provider. The same name can have a different meaning across families.

| Keys under algorithm.parameters | Purpose |
| --- | --- |
| `learning_rate`, `gamma`, `policy_kwargs` | Optimiser step size, per-decision discount and policy constructor options |
| `n_steps`, `batch_size`, `n_epochs` | Rollout length for on-policy methods or multi-step return length for selected replay methods, minibatch size and passes per rollout |
| `gae_lambda`, `normalize_advantage`, `vf_coef`, `ent_coef`, `max_grad_norm` | Advantage weighting and normalisation, value and entropy coefficients, gradient clipping |
| `clip_range`, `clip_range_vf`, `target_kl` | PPO clipping and divergence threshold, or TRPO divergence target |
| `use_rms_prop`, `rms_prop_eps` | A2C optimiser choice and numerical stabiliser |
| `cg_max_steps`, `cg_damping`, `line_search_max_iter`, `line_search_shrinking_factor`, `n_critic_updates`, `sub_sampling_factor` | TRPO conjugate-gradient solve, line search, critic fitting and subsampling |
| `buffer_size`, `learning_starts`, `train_freq`, `gradient_steps` | Replay capacity, initial collection, interaction frequency and updates per training call |
| `tau`, `target_update_interval` | Target network mixing and refresh cadence |
| `exploration_fraction`, `exploration_initial_eps`, `exploration_final_eps` | Fraction of the budget used to anneal random requests and the starting and ending probabilities |
| `atoms`, `v_min`, `v_max` | Categorical grid size and endpoints in discounted reward units. Include positive returns for positive objectives and inspect clipping |
| `priority_alpha`, `priority_beta` | Rainbow sampling priority exponent and initial importance correction |

### Collection and sweeps

Independent JSON collection accepts `scenario`, `duration` in seconds, `episodes`, starting `seed`, `controller` (fixed, queue or random), `profile`, `composition`, `pedestrians`, `demand`, `reward`, `reward_parameters`, `provenance`, `byte_limit` and `interventions`. A Python callable requires named provenance. A checkpoint collection inherits the training environment. Its JSON accepts only seed, episodes, profile and byte limit. Select the learner and checkpoint using command options. See [recording](collection.md).

The [sweep file](sweeps.md) uses `root`, `seed` and `tasks`. Every task needs a unique `id` and a `kind`. Training uses `config` and `seed_counts` with policies, training, validation and evaluation counts. Evaluation references a `train_task`. Collection supplies `settings` and the scheduler allocates seeds. Parallel jobs train independent learners.

## Dependencies and licence labels

The base package declares Python 3.10 or later and no required runtime packages. The project records MIT in its package metadata. Read the repository's LICENSE and NOTICE before redistributing work. The grant covers the original toolkit code, examples, tests and documentation. Historical sources, trained policies and third-party material have separate provenance. The packaged demonstration networks derive from original synthetic geometry using SUMO netconvert. The Tempe i744 network and routes are attributed CC BY 4.0 assets. [Benchmark data provenance](benchmark-tempe.md#source-trace-and-signal-plan)

The following inventory covers the direct build and optional dependencies declared in the source checkout. Labels come from locally installed distribution metadata and the project NOTICE. An installer can select other versions or platform-specific wheels. Check their notices and transitive components before bundling any environment.

| Role and installation extra | Distributions and local evidence |
| --- | --- |
| Build | `setuptools` 84.2.1, MIT |
| SUMO | `eclipse-sumo`, `sumo-data`, `traci`, Windows `libsumo` 1.29.0, EPL-2.0 OR GPL-2.0-or-later |
| Environment | `gymnasium` 1.4.0, MIT. `numpy` 2.4.6 includes BSD-3-Clause, 0BSD, MIT, Zlib and CC0-1.0 labels |
| Online providers | `stable-baselines3` 2.9.2 and `sb3-contrib` 2.9.2, MIT |
| GUI and deployment planning | `PyYAML` 6.0.5, MIT. Browser assets are included with the wheel. |
| Experiment | PyYAML plus `tensorboard` 2.22.0, Apache-2.0. `psutil` 7.2.2, BSD-3-Clause |
| Batch | `torch` 2.16.0 has a composite licence expression. Retain the selected wheel's licence and third-party notices |
| Films | `pillow` 13.0.0, MIT-CMU. `imageio-ffmpeg` 0.8.2, BSD-2-Clause. Inspect the actual FFmpeg build separately |
| Simulator adapters | `uxsim` 1.16.0, MIT. Windows `pywin32` was absent from the inspection environment. Vissim itself is a separately licensed PTV product |
| Notebooks | `matplotlib` 3.11.2 has its own licence agreement. `jupyterlab` was absent from the inspection environment |
| Documentation and testing | `mkdocs` 1.6.1, BSD-2-Clause. `pytest` 9.2.0, MIT |
| Print toolchain | `markdown-it-py` 4.4.0 and PyYAML, MIT. `typst` 0.15.2, Apache-2.0. `pymupdf` 2.3, AGPL-3.0 or Artifex commercial terms |

The print toolchain and video binaries are separate installations. A source release should contain the intended original material, its terms and reproducible examples. Inspect the built wheel and source archive for unintended datasets, proprietary assets and local run files.

## Checking the Workbench from the browser

The [Workbench tutorial](gui.md) follows a study from its starting point through a saved decision. The browser suites in the source distribution cover this workflow alongside the Python checks above.

| Question | Browser suites in `tests/` |
|---|---|
| Can I save, repair, reopen and transfer the same study? | `gui-journeys.cjs`, `gui-authoring.cjs`, `gui-operator.cjs` |
| Does approval apply to this attempt, including after a lost reply? | `gui-execution.cjs`, `gui-study.cjs`, `gui-batch.cjs` |
| Can I trace a comparison or a correction back to verified evidence? | `gui-evidence.cjs`, `gui-analysis.cjs`, `gui-research.cjs` |

These suites exercise temporary workspaces and simulated operations. They cannot establish live provider behaviour, the effectiveness of a trained controller or usability by a particular person. See [troubleshooting](troubleshooting.md) if your own observations differ.
