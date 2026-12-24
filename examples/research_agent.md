# Try the offline comparison helper

Start in the unpacked source archive with JunctionRL installed. Run the example in a terminal.

```sh
python examples/research_agent.py
```

Look for `request`, `proposal` and `correction` in the printed JSON. The request starts with a nine-second interval. The response proposes one six-second alternative. The correction explains how to match traffic and report exclusions. All three learners keep the same training, validation and evaluation traffic. Running this example does not train a controller or reserve a job.

To include observations, use `--bundle PATH` with a trusted local Workbench run that recorded training episode 1 for policy seed 11. The example selects the first interval of decisions 5 and 6. Inspect the two citation IDs and compare them with the proposal. These positions may contain different signals in different runs. The command prints the selected evidence, so treat its output as local research material.

## Exchange format

The Workbench helper runs fixed rules in the current Python process. It uses structured settings and measurements. Any nonempty correction adds the same coverage explanation for this comparison. For an external AI agent, use the [study interface](../docs/study.md). Changing the scientific question, interval or seed lists requires editing the study or note and reviewing it again.

| Record | Fields and meaning |
| --- | --- |
| Proposal request v1 | `schemaVersion` is 1 and `kind` is `proposal`. `base` holds the saved study ID, revision, config and comparison. `question`, `hypothesis`, `intendedTest`, `uncertainty` and `evidence` come from the selected note. `alternative` is one interval in seconds or null to retain the saved settings. `metric` selects `response` or `timeLoss`. |
| Proposal response v1 | `schemaVersion`, `author`, `rationale`, `expectedOutcome`, `uncertainty`, `citationIds` and `comparison`. Only `comparison` describes a configuration change. Its path and values must match the reviewed scope. |
| Interpretation within report v1 | The worker supplies the question, metric, definition, unit, phase, reference, coverage, findings, limitations and citation IDs. The response contains `author`, `text` and `citationIds`. Interpretation is stored separately from measurements. |

The notebook checks cited files before planning. The helper checks the response against the original request. Review and execution are separate Workbench actions. The helper has no launch command. A missing or changed observation blocks reuse until the researcher resolves the evidence.

Signal response measures training seconds from a request to the first matching green. Total vehicle time loss measures vehicle-seconds per held-out traffic draw. A controller may serve fewer requests or admit fewer vehicles, so inspect the associated counts before interpreting a lower mean.
