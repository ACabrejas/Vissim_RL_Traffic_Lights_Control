"""Internal subprocess entry point for one learner in an existing run."""

import os
from pathlib import Path
import sys
from threading import Event, Thread


def _read_parent(descriptor, finished):
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes

        peek = ctypes.WinDLL("kernel32").PeekNamedPipe
        peek.argtypes = (wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                         wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPDWORD)
        peek.restype = wintypes.BOOL
        handle = msvcrt.get_osfhandle(descriptor)
        available = wintypes.DWORD()
        # A synchronous read holds the Windows pipe handle through startup.
        # Some native imports inspect console handles before loading.
        while peek(handle, None, 0, None, ctypes.byref(available), None) and not available.value:
            if finished.wait(0.1):
                return
    else:
        os.read(descriptor, 1)


def _watch_parent(descriptor, stopped, finished):
    try:
        _read_parent(descriptor, finished)
    except OSError:
        pass
    finally:
        os.close(descriptor)
    stopped.set()
    if not finished.wait(5):
        # A stalled simulator must not leave the run leased indefinitely.
        os._exit(1)


def _main(run, seed):
    stopped, finished = Event(), Event()
    descriptor = os.dup(sys.stdin.fileno())
    Thread(target=_watch_parent, args=(descriptor, stopped, finished), daemon=True).start()
    try:
        from .runner import _continuation_config, _leased_policy, runtime, torch

        config = _continuation_config(run)
        if seed not in config["training"]["policy_seeds"] or config["algorithm"]["device"] != "cpu":
            raise ValueError("Worker seed or device does not match the run manifest")
        torch.set_num_threads(1)
        torch.set_num_interop_threads(1)
        _leased_policy(run, config, seed, runtime(), stopped=stopped)
    except Exception as error:
        print(f"Policy seed {seed}: {error}", file=sys.stderr)
        return 1
    finally:
        finished.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(Path(sys.argv[1]).resolve(), int(sys.argv[2])))
