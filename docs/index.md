# JunctionRL

A queue has formed on the minor road. The main road still has a steady stream of traffic. If you give the minor road green, how many drivers will benefit, and how many more will have to stop?

JunctionRL is a Python toolkit for investigating questions like this in simulation. You can give several controllers the same scheduled journeys, observe which movements they serve and follow the consequences for the people using the road. You can also train a controller to make those decisions and keep the experience it gathers for a later study.

## The first time you use JunctionRL

Begin with [what happens when a controller asks for green](foundations.md). The example takes eighteen seconds of simulated traffic. You can follow it without installing any software.

To work in a browser, open the [graphical workbench](gui.md). You can inspect how a study is configured before committing time to a training run. For a cluster or a managed batch service, first check the [deployment guide](deployment.md) and the resources the job will need.

The [installation guide](install.md) explains which libraries to choose and how to check an installed wheel. If you are starting from the source archive, the first lesson also includes the setup commands.

Then work through [the first junction](first-run.md). You will compare two rules at a crossroads, trace one request through the signal clock and calculate the reward by hand. The second half of the lesson trains a small policy and opens the resulting report. You will need Python 3.11, a copy of the source examples and a terminal. The lesson runs locally on a CPU.

If you prefer to see vehicles moving, follow the [playback guide](watch.md). The [Jupyter notebooks](notebook.md) let you change a setting and examine its effect in the same document. For installation failures, look up the symptom in [troubleshooting](troubleshooting.md).

## Choose a route through the manual

Once you have followed a single decision you can take several routes through the material. Each begins with something you can inspect and ends with a way to check your work.

| I have… | Where to begin | What to check afterwards |
| --- | --- | --- |
| A signal that changed later than expected | [Cite the request and the green](research.md) in the workbench notebook. Review a proposed comparison or authorise one local investigation. | Check how often a request went unserved before interpreting the average wait. |
| A question you have discussed with an AI agent | Ask your agent to [preview a study](study.md) and show you the ordered settings. | Check the traffic draws, measurements and destination before approving a run. |
| An estimate for Google Batch | Check [the spending controls](cloud-budget.md) in the workspace that will run the study. | Changing the budget leaves each proposed submission awaiting your approval. |
| A junction plan | Match its turns to the [available stage groups](junctions.md) and choose [demand](experiments.md). | Check [clearance and service](stages.md) and the number of vehicles able to enter. |
| An idea for a controller | [Implement a rule](first-contribution.md) and decide which [observations](observations.md) it may use. | Compare its decisions with a rule that has the same information. |
| A question about learning | Choose a [reward](rewards.md) and [method](methods.md), then write an [experimental design](design.md). | Check [validation and traffic outcomes](reports.md) alongside the [optimisation traces](diagnostics.md). |
| A checkpoint to compare with conventional controllers | Follow the [Tempe i744 benchmark](benchmark-tempe.md). | Check route identity, traffic service, clean and dropout arms, and source trace coverage. |
| An existing dataset | [Inspect the records](offline.md) and determine which quantities can be reconstructed. | Separate related episodes before [fitting a policy](batch-learning.md). |
| A long list of experiments | [Estimate the resources](performance.md) for a small run, then [distribute independent runs](sweeps.md). | Check the receipts and seed assignments before combining results. |

## Working with an existing project

Read [changes and migration](changes.md) if you have an older installation or model. The [component guide](project-guide.md) explains which parts of the package supply the road model, the controller and the measurements. The [command and Python index](interfaces.md), [configuration tables](coverage.md) and [reward definitions](reward-reference.md) are intended for lookup while you work.

The examples use SUMO unless they explicitly select another simulator. The chapters on [Vissim](vissim.md) and [UXsim](uxsim.md) describe the smaller set of operations available through each integration.

To keep a copy with an experiment, [build the HTML edition](site.md) or [print the manual](print-manual.md) from the same source revision as the software. The [contribution guide](../CONTRIBUTING.md) explains how to propose an example or a correction.
