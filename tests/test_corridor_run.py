import json
import os
from pathlib import Path

import pytest

from junctionrl.corridor_run import main, run


@pytest.fixture
def simulator():
    pytest.importorskip("sumo")
    pytest.importorskip("traci")
    if os.getenv("RL_TSC_BACKEND", "libsumo" if os.name == "nt" else "traci") == "libsumo":
        pytest.importorskip("libsumo")


def test_reject_ambiguous_comparison():
    for args in (["--seeds", "1", "1"], ["--policies", "fixed", "fixed"],
                 ["--policies", "pressure", "--offsets", "3", "4"]):
        with pytest.raises(SystemExit):
            main(args)
    with pytest.raises(ValueError, match="trained model"):
        run("ppo")


def test_matched_comparison(simulator, capsys):
    main(["--seconds", "120", "--spacing", "120", "--trace"])
    runs = json.loads(capsys.readouterr().out)["runs"]
    assert [r["policy"] for r in runs] == ["fixed", "coordinated", "actuated", "pressure", "webster"]
    fixed, shifted = runs[:2]
    assert shifted["offsets_s"] == [0, 10]
    assert fixed["greens_s"] == shifted["greens_s"]
    assert fixed["samples"][0]["signals"] == ["G0", "G0"]
    assert shifted["samples"][10]["signals"] == ["G0", "G0"]
    assert shifted["samples"][9]["signals"] == ["G0", "R"]
    for r in runs:
        assert r["metrics"]["scheduled_by_stream"] == fixed["metrics"]["scheduled_by_stream"]
        assert len(r["samples"]) == 120
        assert any(sample["positions"] for sample in r["samples"])
        total = sum(sum(sample["queues"]) for sample in r["samples"])
        assert total / 120 == pytest.approx(r["metrics"]["mean_queue_vehicles"])


def test_invalid_model_actions_are_not_rounded(simulator):
    pytest.importorskip("gymnasium")

    class Continuous:
        def predict(self, state, deterministic):
            return [0.7, 1.2], None

    with pytest.raises(ValueError, match="actions"):
        run("ppo", model=Continuous(), duration=1)


def test_replay_and_custom_offset(simulator, tmp_path):
    path = tmp_path / "result.json"
    main(["--seconds", "90", "--policies", "coordinated", "fixed",
          "--offsets", "0", "0", "--output", str(path)])
    a, b = json.loads(path.read_text(encoding="utf-8"))["runs"]
    assert a["metrics"] == b["metrics"]
    assert "samples" not in a


def test_custom_demand_survives_json(simulator):
    from junctionrl.demand import DemandProfile

    demand = DemandProfile(((90, 180),) * 4)
    record = json.loads(json.dumps(run("fixed", demand=demand, duration=10)))
    assert record["demand"] == {direction: [90, 180] for direction in "NESW"}


def test_corridor_notebook(simulator, monkeypatch):
    nbformat = pytest.importorskip("nbformat")
    monkeypatch.setenv("MPLBACKEND", "Agg")
    pyplot = pytest.importorskip("matplotlib.pyplot")
    path = Path(__file__).resolve().parents[1] / "examples" / "corridor.ipynb"
    nb = nbformat.read(path, as_version=4)
    nbformat.validate(nb)
    scope = {}
    try:
        for cell in nb.cells:
            if cell.cell_type == "code":
                exec(compile(cell.source, f"{path} [{cell.id}]", "exec"), scope)
        assert len(scope["runs"]) == 6
        for name in ("fixed_plot", "shifted_plot", "paired_plot"):
            scope[name].canvas.draw()
    finally:
        pyplot.close("all")


def test_plots_check_pairing(monkeypatch):
    monkeypatch.setenv("MPLBACKEND", "Agg")
    pyplot = pytest.importorskip("matplotlib.pyplot")
    from junctionrl.corridor_plots import progression, queue_differences, training_curve

    row = dict(scenario="pair", demand="tidal", duration_s=60, spacing_m=180, seed=1,
               policy="fixed", offsets_s=(0, 0), greens_s=((25, 25),) * 2,
               metrics={"mean_queue_vehicles": 2, "simulator_version": "SUMO 1.29.0"})
    for change in (dict(seed=2, policy="actuated"), dict(demand="balanced", policy="pressure"), {}):
        with pytest.raises(ValueError):
            queue_differences([row, {**row, **change}])
    shifted = dict(row, policy="coordinated", offsets_s=(0, 15))
    with pytest.raises(ValueError, match="offsets"):
        queue_differences([row, shifted, dict(row, seed=2), dict(shifted, seed=2, offsets_s=(0, 8))])
    with pytest.raises(ValueError, match="identical"):
        queue_differences([row, dict(shifted, metrics=dict(row["metrics"], simulator_version="other"))])
    with pytest.raises(ValueError, match="trace"):
        progression(row)
    with pytest.raises(ValueError, match="complete episode"):
        training_curve({"training_returns": []})
    fig = training_curve({"training_returns": [-10, -6]})
    assert list(fig.axes[0].lines[0].get_ydata()) == [-10, -6]
    pyplot.close(fig)
