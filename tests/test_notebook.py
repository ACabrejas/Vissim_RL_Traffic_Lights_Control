import os
import socket
from pathlib import Path

import pytest


def test_first_experiment_runs(monkeypatch):
    nbformat = pytest.importorskip("nbformat")
    pytest.importorskip("IPython.display")
    pytest.importorskip("sumo")
    monkeypatch.setenv("MPLBACKEND", "Agg")
    pyplot = pytest.importorskip("matplotlib.pyplot")

    if os.name == "nt":
        pytest.importorskip("libsumo")
        monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")

        def reject_socket(*args, **kwargs):
            pytest.fail("The in-process simulator should run without sockets")

        monkeypatch.setattr(socket.socket, "__init__", reject_socket)

    path = Path(__file__).resolve().parents[1] / "examples" / "first_experiment.ipynb"
    notebook = nbformat.read(path, as_version=4)
    nbformat.validate(notebook)
    namespace = {}
    try:
        for cell in notebook.cells:
            if cell.cell_type == "code":
                exec(compile(cell.source, f"{path} [{cell.id}]", "exec"), namespace)

        for controller in ("fixed", "queue"):
            metrics = namespace[f"{controller}_metrics"]
            samples = namespace[f"{controller}_samples"]
            assert [sample.time for sample in samples] == list(range(1, 601))
            assert any(sample.indication == "amber" for sample in samples)
            assert metrics["scheduled"] == 244
            assert metrics["mean_queue_vehicles"] == pytest.approx(
                sum(sum(sample.queues) for sample in samples) / len(samples)
            )
        assert namespace["margin_metrics"]["scheduled"] == 244
        assert len(namespace["timeline"].axes) == 4
    finally:
        if "timeline" in namespace:
            pyplot.close(namespace["timeline"])
