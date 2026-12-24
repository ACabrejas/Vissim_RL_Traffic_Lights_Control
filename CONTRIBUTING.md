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
