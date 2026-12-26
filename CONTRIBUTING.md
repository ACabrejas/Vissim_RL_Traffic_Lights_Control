# Contributing to JunctionRL

If you have a change in mind, begin by describing what someone should observe at the junction. For example, a controller with a switching margin should keep the current green when the opposing queue is only one vehicle longer. That statement gives you a test you can write before editing the controller. [Work through this example](docs/first-contribution.md) to see how the test and the simulation fit together.

## Set up a working copy

Create and activate a Python 3.11 virtual environment in your checkout. Run the following commands in the directory containing `pyproject.toml`.

```sh
python -m pip install -e ".[test]"
python -m pytest -q
```

This installation is enough for changes to core components such as the signal clock. A skipped test often means its simulator or training library is missing. Use the [source and test index](docs/coverage.md) to locate the checks for your change. For the learning workflows, network examples and manual, install the additional tools and run the checks again.

```sh
python -m pip install -e ".[advanced,batch,films,uxsim,docs,test]" nbformat ipython matplotlib
python -m pip check
python -m pytest -q
python examples/build_docs.py
```

On Windows the headless examples use libsumo. Close the environment in a `finally` block so a failed test releases the simulator before the next one starts. Run independent environments in separate processes. Vissim tests use simulated COM objects. The [live validation checklist](docs/vissim.md) requires a compatible installation, licence and network.

## Prepare a change for review

Include the smallest example that shows the problem, the expected and observed behaviour, and the tests you ran. For a simulator issue, include versions, scenario, seed and signal timings. For a new junction, show which turning movements may share green and check their signal groups against the generated network.

Update the relevant manual chapter with any change to observation fields, reward units, action mapping or checkpoint format. If a saved policy could encounter different inputs after the change, include a migration example and a test using an earlier file. When you share [policy performance](docs/agents.md#report-learned-controller-performance), explain which traffic was used to select the policy and which traffic was reserved for the comparison. The short experiments in the test suite check software behaviour.

Check the staged files before opening a pull request. Keep trained models, event logs, run directories and licensed simulator assets local. Review [LICENSE](LICENSE) and [NOTICE](NOTICE) before including third-party material. To check a packaging change, run `python -m pip install build`, then `python -m build` and `python examples/check_distribution.py`. Install the wheel in a fresh environment and try the documented command outside the checkout. This catches resources that were available only in the source tree.

## Workbench release checks

Use a disposable workspace and an installed wheel. Set `PYTHON` to that environment's Python interpreter. The browser checks need Node.js, Playwright with its test assertions, and Edge on Windows or Chromium elsewhere. Use `JUNCTIONRL_GUI_SOURCE=1` for a source run of the journey suite. The research suite loads its fixture from the checkout. Keep these checks serial on a shared workstation.

```sh
node --test --test-concurrency=1 tests/gui-journeys.cjs tests/gui-study.cjs tests/gui-research.cjs tests/gui-batch.cjs
```

Before shipping a change, check these journeys using the keyboard and at a narrow width. Inspect the rendered result as well as the test assertions.

- Start a demo, compare intervals, reuse a training seed for validation, then follow the error to the field. Fix it and verify the reviewed workload, discount and references. Save and reopen in another tab.
- Import a portable definition and check all ordered seeds. A missing draft must offer recovery without substituting a different study. Stop at the approval boundary.
- Open an existing job, check the attempt against its saved progress and use Open results. Change the held-out draw, reload, open Decisions and return. Verify that the job, learner and selected draw still match.
- Inspect every lane, follow a citation and recheck a missing source. Confirm that an interruption explains what remains saved and how to proceed. Use simulated responses for failure, cancellation and cloud actions.

Keep help readable on hover and focus. Test Escape and focus restoration, including dialogs. Check keyboard operation at 200% zoom, table headers on narrow screens, and readable error text with an action that reaches the problem. Preserve the existing command line, approvals and saved workspace formats.

### Workbench release checklist

Keep a release record outside the public package. Give each check an owner, expected outcome, candidate commit, wheel digest, command, fixture and observed result. Include the failure evidence and the successful retest. Separate simulated checks from real execution and state the platforms you could not exercise.

1. Ask a reviewer other than the implementer to challenge every journey with an operator question and a counterexample. Exercise each answer on the candidate. Include lost replies, two tabs, wrong IDs, late status updates and moved or damaged evidence. Check that the documented remedy works from the screen where the problem appears.
2. Build from the committed tree. Install the wheel outside the checkout. Verify the packaged assets and run the browser suites, including authoring, execution, analysis and operator cases. The browser tests need Playwright and a local browser. Run the evidence suite from the GUI asset directory. Use temporary workspaces and intercepted actions. Keep ordinary checks independent of training or provider accounts.
3. Check breadth and readability in the rendered product. Walk the main tasks with the keyboard at native browser zoom of 200%, narrow width and normal desktop size. Check accessible names, order, focus return, chart alternatives, long warnings, obstructed controls and independent log scrolling. Combine visual inspection with an automated accessibility scan.
4. For the 0.6.0 workload gate, retain the approved five-leg 1,500 × 3,600-second study. Reconcile the implementation used for training, settings, ordered seeds, attempt, 900,000 decisions, 300 checkpoints, validation and held-out traffic, report and recording hashes. Inspect a relocated copy. Match first, middle, final and a preselected interior extreme against source observations, pinned values, downloads and saved citations. Never repeat a live submission to test recovery.
5. Have the documentation writer check the installed guide, operator questions, examples, screenshot labels, website and PDF. Require independent tester and project lead review. A missing answer, unresolved finding, failed retest, stale candidate hash or missing evidence keeps the release open. Demonstrate that the gate rejects each failure before relying on it.
6. Recheck the exact packages, version, public downloads, checksums, manual and installed journeys after publication. Keep study data, machine identifiers and local paths out of the public files.
