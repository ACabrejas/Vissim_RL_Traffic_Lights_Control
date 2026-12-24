from unittest.mock import patch

import pytest

from junctionrl.experiment import compare, longest_queue
from junctionrl.sumo import Observation


def test_axis_totals_and_tie_break():
    assert longest_queue(Observation((3, 4, 3, 0), 1)) == 0
    assert longest_queue(Observation((4, 3, 0, 3), 0)) == 1
    for stage in (0, 1):
        assert longest_queue(Observation((2, 1, 2, 3), stage)) == stage


def test_paired_controllers_share_seeds_and_timing():
    with patch("junctionrl.experiment.evaluate", return_value={}) as evaluate:
        result = compare(evaluation_seeds=[7, 8], evaluation_duration=600)
    assert [row["evaluation_seed"] for row in result["pairs"]] == [7, 8]
    for index, seed in enumerate((7, 8)):
        fixed, adaptive = evaluate.call_args_list[2 * index:2 * index + 2]
        assert fixed.args == (None,)
        assert adaptive.args == (longest_queue,)
        assert fixed.kwargs == adaptive.kwargs
        assert fixed.kwargs["seed"] == seed
        assert fixed.kwargs["duration"] == 600


@pytest.mark.parametrize("seeds", [(), (1, 1), (-1,), (2**31,)])
def test_invalid_seeds_rejected_before_simulation(seeds):
    with pytest.raises(ValueError):
        compare(evaluation_seeds=seeds)


def test_cli_separates_geometry_from_demand(capsys):
    import json

    from junctionrl.demand import PROFILES
    from junctionrl.experiment import main

    with patch("junctionrl.experiment.evaluate", return_value={}) as run:
        main(["--scenario", "arterial_lanes", "--demand", "tidal", "--eval-seeds", "77"])
    report = json.loads(capsys.readouterr().out)
    assert report["schema_version"] == 3
    assert report["scenario"] == "arterial_lanes"
    assert report["layout"]["lanes_per_approach_nesw"] == [2, 1, 2, 1]
    assert report["demand"]["profile"] == "tidal"
    assert report["demand"]["hourly_rates_by_approach"]["N"] == list(PROFILES["tidal"].rates[0])
    assert run.call_count == 2
    for call in run.call_args_list:
        assert call.kwargs["seed"] == 77
        assert call.kwargs["scenario"] == "arterial_lanes"
        assert call.kwargs["demand"] == PROFILES["tidal"]


@pytest.mark.parametrize("setting", ["scenario", "demand"])
def test_unknown_experiment_inputs_fail_before_simulation(setting):
    with patch("junctionrl.experiment.evaluate") as run, pytest.raises(ValueError, match=setting):
        compare(**{setting: "missing"})
    run.assert_not_called()
