import json
from pathlib import Path
from statistics import mean
from xml.etree import ElementTree as ET

import pytest

from examples.compare_layouts import EVALUATION_SEEDS, LABELS, METRICS, REGIMES, queue_chart
from junctionrl.demand import PROFILES, iter_departures


RESULTS = Path(__file__).resolve().parents[1] / "docs" / "results"


@pytest.fixture
def result():
    return json.loads((RESULTS / "layouts.json").read_text(encoding="utf-8"))


def test_recorded_layout_demand_and_pairing(result):
    duration = result["episode_duration_s"]
    assert result["evaluation_seeds"] == list(EVALUATION_SEEDS)
    assert len(EVALUATION_SEEDS) == len(set(EVALUATION_SEEDS)) == 3
    assert [(cell["scenario"], cell["regime"]) for cell in result["cells"]] == [
        (scenario, regime) for scenario in LABELS for regime in REGIMES
    ]
    assert result["timing"]["maximum_green_s"] == 45
    for cell in result["cells"]:
        assert [pair["seed"] for pair in cell["pairs"]] == list(EVALUATION_SEEDS)
        for pair in cell["pairs"]:
            departures = list(iter_departures(PROFILES[cell["regime"]], pair["seed"], duration))
            for name in ("fixed", "actuated"):
                metrics = pair[name]
                assert metrics["scheduled"] == len(departures)
                assert 0 <= metrics["arrived"] <= metrics["inserted"] <= metrics["scheduled"]
                assert metrics["uninserted"] == metrics["scheduled"] - metrics["inserted"]
                assert metrics["unfinished_in_network"] == metrics["inserted"] - metrics["arrived"]
                assert metrics["clearance_s"] + sum(metrics["green_seconds_by_axis"].values()) == duration
                assert metrics["by_axis"]["north_south"]["scheduled"] == sum(
                    approach in ("N", "S") for _, approach in departures
                )
            assert pair["actuated_minus_fixed"] == {
                key: pair["actuated"][key] - pair["fixed"][key] for key in METRICS
            }


def test_chart_and_summary_match_recorded_pairs(result):
    for cell in result["cells"]:
        for metric in METRICS:
            differences = [pair["actuated_minus_fixed"][metric] for pair in cell["pairs"]]
            assert cell["actuated_minus_fixed"][metric] == {
                "mean": mean(differences), "min": min(differences), "max": max(differences),
            }

    report = (RESULTS / "layouts.svg").read_text(encoding="utf-8")
    assert report == queue_chart(result)
    chart = ET.fromstring(report)
    assert chart.attrib["role"] == "img"
    svg = "{http://www.w3.org/2000/svg}"
    assert chart.find(f"{svg}title").text
    assert chart.find(f"{svg}desc").text
    assert len(chart.findall(f".//{svg}circle")) == len(result["cells"])
