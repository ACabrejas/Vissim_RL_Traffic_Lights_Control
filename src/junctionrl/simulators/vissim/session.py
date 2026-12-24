"""Manage a local Vissim COM instance on its owning Python thread."""

import sys
from math import isclose
from pathlib import Path
from threading import current_thread


class VissimError(RuntimeError):
    """A Vissim automation operation failed or the model behaved unexpectedly."""


def _open_com(prog_id: str):
    if sys.platform != "win32":
        raise VissimError("PTV Vissim automation requires Windows.")
    try:
        import pythoncom
        from win32com.client import DispatchEx
    except ImportError as error:
        raise VissimError("Install junctionrl[vissim] in the Python environment.") from error
    try:
        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    except pythoncom.com_error as error:
        raise VissimError("Run VissimEnv on a thread that supports apartment-threaded COM.") from error
    try:
        application = DispatchEx(prog_id, clsctx=pythoncom.CLSCTX_LOCAL_SERVER)
    except BaseException as error:
        pythoncom.CoUninitialize()
        if not isinstance(error, Exception):
            raise
        raise VissimError(
            f"Could not start {prog_id}. Check the Vissim license and Help > Register COM Server."
        ) from error
    return application, pythoncom.CoUninitialize


class VissimSession:
    def __init__(self, prog_id: str):
        self._thread = current_thread()
        self._application, self._uninitialize = _open_com(prog_id)
        self._simulation = None
        self._resolution = 0
        self._stepped = False

    def check_thread(self):
        if current_thread() is not self._thread:
            raise VissimError("Reset, step and close VissimEnv on its owning thread.")

    def load(self, path: Path, *, duration: int, seed: int, resolution: int | None):
        self.check_thread()
        self.stop()
        self._simulation = None
        try:
            self._application.LoadNet(str(path), False)
            self._simulation = self._application.Simulation
            # Keep vehicle state available through the episode's last sample.
            attributes = {"SimPeriod": duration + 1, "RandSeed": seed, "NumRuns": 1, "SimBreakAt": 0}
            if resolution is not None:
                attributes["SimRes"] = resolution
            for name, value in attributes.items():
                self._simulation.SetAttValue(name, value)
                if self._simulation.AttValue(name) != value:
                    raise VissimError(f"Vissim did not accept {name}={value}.")
            resolution_value = self._simulation.AttValue("SimRes")
            self._resolution = int(resolution_value)
            if self._resolution < 1 or self._resolution != resolution_value:
                raise VissimError(f"Unexpected Vissim SimRes value {resolution_value!r}.")
            self._check_time(0)
            return self._application.Net
        except VissimError:
            raise
        except Exception as error:
            raise VissimError(f"Could not load or configure the Vissim network at {path}.") from error

    def _check_time(self, expected_time: int):
        actual_time = self._simulation.AttValue("SimSec")
        if not isclose(actual_time, expected_time, rel_tol=0, abs_tol=1e-6):
            raise VissimError(
                f"Expected Vissim simulation time {expected_time} s, got {actual_time!r} s."
            )

    def run_second(self, expected_time: int):
        self._stepped = True
        try:
            for _ in range(self._resolution):
                self._simulation.RunSingleStep()
            self._check_time(expected_time)
        except VissimError:
            raise
        except Exception as error:
            raise VissimError(f"Could not advance Vissim to {expected_time} s.") from error

    def stop(self):
        if self._stepped:
            try:
                self._simulation.Stop()
            except Exception as error:
                raise VissimError("Could not stop the Vissim simulation.") from error
            self._stepped = False

    def close(self):
        self.check_thread()
        try:
            self.stop()
        finally:
            self._simulation = None
            try:
                self._application.Exit()
            except Exception as error:
                raise VissimError("Could not close the Vissim COM instance.") from error
            finally:
                self._application = None
                self._uninitialize()
