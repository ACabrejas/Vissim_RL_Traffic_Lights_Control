"""The operator and a separate external client must see one spending decision."""
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from junctionrl import study
from junctionrl.gui import app


def test_workspace_spending_in_separate_client(tmp_path):
    workspace = tmp_path / "operator review"

    def read_cli():
        reply = subprocess.run(
            [sys.executable, "-m", "junctionrl.cli", "study", "batch", "budget",
             "--workspace", str(workspace)], capture_output=True, text=True, check=True,
        )
        result = json.loads(reply.stdout)
        assert result == study.batch(workspace, "budget")
        return result

    def open_settings():
        server = SimpleNamespace()
        app.initialize(server, [], workspace)
        return server, app._settings(server, "/budget/read", {}, [])

    def save(server, settings, enabled):
        data = dict(enabled=enabled, currency="EUR", limit="2.75", revision=settings["revision"])
        return app._settings(server, "/budget/save", data, [settings["session"]])

    first, initial = open_settings()
    assert initial["enabled"] is read_cli()["enabled"] is False
    saved = save(first, initial, True)
    assert read_cli()["enabled"] is True
    restarted, restored = open_settings()
    assert restored["limit"] == "2.75"
    with pytest.raises(app.Conflict):
        save(restarted, saved, False)
    save(restarted, restored, False)
    final = read_cli()
    assert final["enabled"] is False and final["limit"] == "2.75"
    assert not (workspace / "jobs").exists()
