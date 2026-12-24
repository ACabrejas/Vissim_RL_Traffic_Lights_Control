"""Experimental Batch surface shared by the study CLI and Python client."""
from pathlib import Path
from types import SimpleNamespace

from . import budget
from ..gui import batch

_PROVIDER = {"submit", "refresh", "cancel", "retrieve"}


def dispatch(workspace: Path, action: str, data: dict) -> dict:
    """Read operator limits and use the same journals as the Workbench.

    Only the trusted operator sets limits and records prices. A live flag selects
    transport, never permission to spend. Reading a receipt does not poll Batch.
    """
    if not isinstance(action, str) or not isinstance(data, dict):
        raise ValueError("Expected a Batch action and a JSON object.")
    workspace = Path(workspace)
    if action == "budget":
        if data:
            raise ValueError("Cloud settings are read-only through the study interface.")
        return budget.read(workspace)
    fields = data.copy()
    live = action in _PROVIDER
    if live and fields.pop("live", None) is not True:
        raise ValueError("Explicit live: true is required for a Batch provider action.")
    server = SimpleNamespace(batch_root=workspace / "batch", batch_live=live)
    if action == "submit" and set(fields) == {"jobId", "attemptId", "approved_sha256"}:
        # Replaying an already accepted command is a read, even after a disconnect.
        current = batch.dispatch(server, "current", {"jobId": fields["jobId"]})
        if (current["review"]["attempt"] == fields["attemptId"]
                and current.get("approved_sha256")
                and current["approved_sha256"] == fields["approved_sha256"]):
            return current
    return batch.dispatch(server, action, fields)
