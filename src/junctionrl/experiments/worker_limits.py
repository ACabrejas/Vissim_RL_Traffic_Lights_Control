"""CPU limits shared by local preview and execution."""
import os


def _windows_affinity_count():
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    get_mask = kernel.GetProcessAffinityMask
    mask_type = ctypes.c_size_t
    get_mask.argtypes = (wintypes.HANDLE, ctypes.POINTER(mask_type), ctypes.POINTER(mask_type))
    get_mask.restype = wintypes.BOOL
    process, system = mask_type(), mask_type()
    if not get_mask(kernel.GetCurrentProcess(), ctypes.byref(process), ctypes.byref(system)) or not process.value:
        raise ValueError("Cannot verify local CPU affinity for parallel workers.")
    return process.value.bit_count()


def check_worker_limit(workers):
    if type(workers) is not int or workers < 1:
        raise ValueError("workers must be a positive integer")
    if workers == 1:
        return
    if hasattr(os, "sched_getaffinity"):
        count = len(os.sched_getaffinity(0))
    elif os.name == "nt" and not hasattr(os, "process_cpu_count"):
        count = _windows_affinity_count()
    else:
        count = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    if workers > count:
        raise ValueError(f"workers exceeds the {count} logical CPUs available to this process")
