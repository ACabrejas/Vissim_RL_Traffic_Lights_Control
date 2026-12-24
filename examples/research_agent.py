"""Use the offline comparison helper to propose and clarify a comparison.

Run with Python from the JunctionRL source tree after installing the package.
Optionally supply a trusted run folder recorded for policy seed 11, episode 1.
The command only reads the selected decisions. It cannot submit an experiment.
"""
import argparse
import json
from pathlib import Path

from junctionrl.gui.execution import starter
from junctionrl.gui.research_agent import propose, validate_proposal


def example_request(bundle=None):
    config = starter()["config"]
    config["training"]["policy_seeds"] = [11, 12, 13]
    evidence = []
    if bundle is not None:
        from junctionrl.gui.notebook import cite_decision

        evidence = [cite_decision(bundle, seed=11, episode=1, step=step, interval=0)
                    for step in (5, 6)]
    return {
        "schemaVersion": 1,
        "kind": "proposal",
        "question": "Does the decision interval affect the time from a request to green?",
        "hypothesis": "Shorter intervals may change the number of superseded requests.",
        "intendedTest": "Compare six and nine seconds with matched traffic and three policy seeds.",
        "uncertainty": "Schedules and minimum green can delay an individual request.",
        "evidence": evidence,
        "base": {"id": "bf9fd882-40aa-460e-89e1-21732807b562", "revision": 1,
                 "config": config, "comparison": {"path": "", "values": []}},
        "alternative": 6,
        "metric": "response",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, help="Local run with recorded training decisions")
    request = example_request(parser.parse_args().bundle)
    first = propose(request)
    corrected = propose(request, "Explain how we will check traffic matching and exclusions.")
    validate_proposal(request, corrected)
    print(json.dumps({"request": request, "proposal": first, "correction": corrected}, indent=2))
