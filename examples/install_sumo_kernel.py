"""Install an optional environment-local notebook kernel that preloads libsumo."""

import json
from importlib.util import find_spec
from pathlib import Path
import sys


def main():
    if sys.prefix == sys.base_prefix:
        raise SystemExit("Run this helper with the Python executable in your project virtual environment.")
    if find_spec("libsumo") is None or find_spec("ipykernel") is None:
        raise SystemExit('Install the notebook dependencies with python -m pip install -e ".[notebook,gymnasium]"')

    prefix = Path(sys.prefix).resolve()
    destination = (prefix / "share" / "jupyter" / "kernels" / "junctionrl-libsumo" / "kernel.json").resolve()
    if not destination.is_relative_to(prefix):
        raise SystemExit("The environment's kernel directory resolves outside the virtual environment.")
    command = (
        "import libsumo; "
        "from ipykernel.kernelapp import IPKernelApp; "
        "IPKernelApp.launch_instance()"
    )
    spec = {
        "argv": [sys.executable, "-X", "frozen_modules=off", "-c", command,
                 "-f", "{connection_file}"],
        "display_name": "JunctionRL (libsumo)",
        "language": "python",
        "env": {"RL_TSC_BACKEND": "libsumo"},
    }
    document = json.dumps(spec, indent=2) + "\n"
    if destination.exists() and destination.read_text(encoding="utf-8") != document:
        raise SystemExit(f"A different kernel already exists at {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        destination.write_text(document, encoding="utf-8")
    print(destination)


if __name__ == "__main__":
    main()
