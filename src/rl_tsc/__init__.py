"""Compatibility imports for scripts and model archives made before JunctionRL."""

from importlib import import_module
from importlib.util import find_spec, spec_from_loader
import sys


class _LegacyLoader:
    def __init__(self, target):
        self.target = target

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        # Replace the temporary legacy module without modifying the canonical
        # module's name, import spec or package resource location.
        sys.modules[module.__name__] = import_module(self.target.name)

    def get_code(self, fullname):
        """Support existing invocations such as python -m rl_tsc.watch."""
        return self.target.loader.get_code(self.target.name)


class _LegacyFinder:
    def find_spec(self, fullname, path=None, target=None):
        prefix = "rl_tsc."
        if not fullname.startswith(prefix):
            return None
        name = "junctionrl." + fullname[len(prefix):]
        canonical = find_spec(name)
        if canonical is None:
            return None
        return spec_from_loader(fullname, _LegacyLoader(canonical), origin=canonical.origin,
                                is_package=canonical.submodule_search_locations is not None)


sys.meta_path.insert(0, _LegacyFinder())
sys.modules[__name__] = import_module("junctionrl")
