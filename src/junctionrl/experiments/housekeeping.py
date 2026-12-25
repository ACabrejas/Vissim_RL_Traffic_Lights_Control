"""Review storage and selectively remove expendable local run files."""

from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

from .storage import lock_run, manifest


_CATEGORIES = ("models", "replay", "recordings", "pending", "diagnostics",
               "logs", "reports", "temporary", "metadata", "other")
_REPORTS = {"evaluation.json", "validation.json", "checkpoint-validation.json",
            "report.json", "report.html", "report.csv", "report-checksums.json", "summary.md"}
_EVENT = re.compile(
    r"policies/-?[0-9]+/tensorboard/attempt-[a-z0-9_]+/[a-zA-Z0-9_-]+/"
    r"events\.out\.tfevents\.[a-zA-Z0-9_.-]*[a-zA-Z0-9_-]"
)


def _redirected(info):
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _directory(path):
    info = path.lstat()
    if _redirected(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Unsafe run directory: {path}")
    return info


def _file(path, *, missing_ok=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if missing_ok:
            return None
        raise
    if _redirected(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Unsafe run file: {path}")
    return info


def _root(run):
    path = Path(run)
    if (not os.fspath(run) or ".." in path.parts or (path.drive and not path.is_absolute())
            or (os.name == "nt" and path.drive.startswith("\\\\"))):
        raise ValueError("Choose an explicit run directory.")
    path = path.absolute()
    for directory in (*reversed(path.parents), path):
        _directory(directory)
    path = path.resolve(strict=True)
    _file(path / "manifest.json")
    try:
        document = manifest(path)
        seeds = document["config"]["training"]["policy_seeds"]
        if not isinstance(seeds, list) or not seeds or any(type(seed) is not int for seed in seeds):
            raise ValueError("Invalid run policy seeds.")
    except (KeyError, TypeError) as error:
        raise ValueError(f"Invalid run manifest at {path}") from error
    return path, {str(seed) for seed in seeds}


def _category(parts):
    name = parts[-1]
    if ".pending" in parts or name == ".episode.partial":
        return "pending"
    if (name.endswith((".tmp", ".partial")) or "tmp" in parts or "temp" in parts
            or any(re.fullmatch(r"tmp[a-z0-9_]{8}", part) for part in parts[:-1])):
        return "temporary"
    if "experience" in parts or "recordings" in parts or name.endswith(".episode"):
        return "recordings"
    if name == "model.zip":
        return "models"
    if name == "replay.pkl.gz":
        return "replay"
    if name == "diagnostics.jsonl":
        return "diagnostics"
    if "tensorboard" in parts or name.endswith(".log"):
        return "logs"
    if len(parts) == 1 and (name in _REPORTS or name.endswith(".svg")):
        return "reports"
    if name in {"manifest.json", "latest.json", "state.json", ".lock", "job-receipt.json"}:
        return "metadata"
    return "other"


def inspect_storage(run):
    """Count apparent file bytes in one experiment run without loading its payloads."""
    root, seeds = _root(run)
    categories = {name: dict(bytes=0, files=0) for name in _CATEGORIES}
    candidates, skipped = [], []
    directories = [root]
    while directories:
        directory = directories.pop()
        _directory(directory)
        for path in directory.iterdir():
            relative = path.relative_to(root)
            name = relative.as_posix()
            info = path.lstat()
            if _redirected(info):
                skipped.append(name)
            elif stat.S_ISDIR(info.st_mode):
                directories.append(path)
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                category = _category(relative.parts)
                categories[category]["bytes"] += info.st_size
                categories[category]["files"] += 1
                if _EVENT.fullmatch(name) and relative.parts[1] in seeds:
                    candidates.append(dict(path=name, category=category, bytes=info.st_size))
            else:
                skipped.append(name)
    return dict(schema_version=1, run=str(root), categories=categories,
                total_bytes=sum(row["bytes"] for row in categories.values()),
                candidates=sorted(candidates, key=lambda row: row["path"]), skipped=sorted(skipped))


def _selection(paths, seeds):
    if not isinstance(paths, (list, tuple)) or not paths:
        raise ValueError("Select one or more reviewed files.")
    if not all(isinstance(name, str) and _EVENT.fullmatch(name) and name.split("/", 2)[1] in seeds
               for name in paths):
        raise ValueError("Only individual TensorBoard event logs are eligible for cleanup.")
    unique = {name.casefold() for name in paths} if os.name == "nt" else set(paths)
    if len(unique) != len(paths):
        raise ValueError("Select each cleanup file once.")
    return sorted(paths)


@contextmanager
def _pin_windows_directory(path):
    """Prevent Windows from replacing an ancestor while its descendants are accessed."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    # FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE, OPEN_EXISTING,
    # FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT.
    handle = create(str(path), 0x80, 3, None, 3, 0x02200000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        _directory(path)
        yield
    finally:
        close(handle)


def _open_directory(stack, path, *, parent=None):
    if os.name == "nt":
        stack.enter_context(_pin_windows_directory(path))
        return None
    key = path if parent is None else path.name
    fd = os.open(key, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    stack.callback(os.close, fd)
    return fd


def _open_root(stack, root):
    parent = None
    for path in (*reversed(root.parents), root):
        parent = _open_directory(stack, path, parent=parent)
    return parent


def _open_parent(stack, root, parent, path):
    directory = root
    for part in path.parts[:-1]:
        directory /= part
        parent = _open_directory(stack, directory, parent=parent)
    return parent


def _lock_directory(stack, path, fd, *, policy=False):
    if fd is not None and not os.path.samestat(os.fstat(fd), _directory(path)):
        raise ValueError(f"Run directory changed: {path}")
    _file(path / ".lock", missing_ok=True)
    stack.enter_context(lock_run(path, initializing=policy))
    if fd is not None and not os.path.samestat(os.fstat(fd), _directory(path)):
        raise ValueError(f"Run directory changed: {path}")


def _stamp(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink]


def _entry_info(key, parent):
    if parent is None:
        return _file(key)
    info = os.stat(key, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Unsafe run file: {key}")
    return info


def _fingerprint(root, relative, parent):
    key = root / relative if parent is None else relative.name
    before = _entry_info(key, parent)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    digest = sha256()
    with os.fdopen(os.open(key, flags, dir_fd=parent), "rb") as stream:
        stamp = _stamp(before)
        if _stamp(os.fstat(stream.fileno())) != stamp:
            raise ValueError(f"Cleanup file changed: {relative.as_posix()}")
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        if _stamp(os.fstat(stream.fileno())) != stamp:
            raise ValueError(f"Cleanup file changed: {relative.as_posix()}")
    return dict(path=relative.as_posix(), category="logs", bytes=before.st_size,
                sha256=digest.hexdigest(), file_identity=stamp)


def _plan(root, names, root_fd):
    files = []
    for name in names:
        relative = Path(name)
        with ExitStack() as stack:
            parent = _open_parent(stack, root, root_fd, relative)
            files.append(_fingerprint(root, relative, parent))
    root_info = _directory(root) if root_fd is None else os.fstat(root_fd)
    plan = dict(schema_version=1, run=str(root), files=files,
                total_bytes=sum(row["bytes"] for row in files))
    encoded = json.dumps([root_info.st_dev, root_info.st_ino, plan], sort_keys=True).encode("utf-8")
    return {**plan, "digest": sha256(encoded).hexdigest()}


def preview_cleanup(run, paths):
    """Bind an exact selection and its current contents to a review digest."""
    root, seeds = _root(run)
    names = _selection(paths, seeds)
    with ExitStack() as stack:
        return _plan(root, names, _open_root(stack, root))


def apply_cleanup(run, paths, digest, *, confirmed=False):
    """Revalidate the full review under the writer lock and unlink only its files."""
    if confirmed is not True:
        raise ValueError("Explicit cleanup confirmation is required.")
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("A cleanup preview digest is required.")
    root, seeds = _root(run)
    names = _selection(paths, seeds)
    removed, reclaimed = [], 0
    with ExitStack() as stack:
        root_fd = _open_root(stack, root)
        _lock_directory(stack, root, root_fd)
        # Parallel learners hold their own leases and can briefly outlive their coordinator.
        policies = root / "policies"
        policies_fd = _open_directory(stack, policies, parent=root_fd)
        for seed in sorted({name.split("/", 2)[1] for name in names}):
            policy = policies / seed
            policy_fd = _open_directory(stack, policy, parent=policies_fd)
            _lock_directory(stack, policy, policy_fd, policy=True)
        try:
            plan = _plan(root, names, root_fd)
        except FileNotFoundError as error:
            raise ValueError("Cleanup preview changed. Review the current files before deleting.") from error
        if plan["digest"] != digest:
            raise ValueError("Cleanup preview changed. Review the current files before deleting.")
        for row in plan["files"]:
            relative = Path(row["path"])
            try:
                with ExitStack() as entry:
                    parent = _open_parent(entry, root, root_fd, relative)
                    key = root / relative if parent is None else relative.name
                    if _stamp(_entry_info(key, parent)) != row["file_identity"]:
                        raise ValueError(f"Cleanup file changed: {row['path']}")
                    os.unlink(key, dir_fd=parent)
            except (OSError, ValueError) as error:
                if removed:
                    raise ValueError(f"Cleanup stopped after removing {', '.join(removed)}: {error}") from error
                raise
            removed.append(row["path"])
            reclaimed += row["bytes"]
    return dict(removed=removed, reclaimed_bytes=reclaimed)
