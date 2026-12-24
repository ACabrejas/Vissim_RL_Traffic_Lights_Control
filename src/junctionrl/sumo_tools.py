"""Resolve the simulator executables without importing simulation environments."""

import os
import shutil
from pathlib import Path


def sumo_binary(name="sumo", *, beside=None):
    """Find a SUMO executable, preferring the pinned distribution."""
    filename = f"{name}.exe" if os.name == "nt" else name
    pinned = False
    if beside is not None:
        executable = Path(beside).with_name(filename)
    else:
        try:
            import sumo
        except ImportError:
            headless = shutil.which("sumo")
            executable = Path(headless).with_name(filename) if headless else None
        else:
            executable = Path(sumo.__file__).parent / "bin" / filename
            pinned = name != "sumo-gui"
    if executable is not None and executable.is_file():
        return str(executable)
    if pinned:
        raise RuntimeError(f"{name} is missing from the installed SUMO distribution.")
    binary = shutil.which(filename)
    if binary is None:
        raise RuntimeError(f"{name} is required. Install junctionrl[sumo] or put {name} on PATH.")
    return binary
