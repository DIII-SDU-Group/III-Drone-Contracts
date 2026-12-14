"""Which software ran: the workspace version a flight record names (docs/flight-data.md "Software").

ROS-free and stdlib-only, shared by the CLI (``iii deploy dev`` writes the
deployment stamp, ``iii flight-data verify`` checks it) and the system daemon
(it copies the stamp into every flight's ``flight.yaml``).

- ``workspace_version(root) -> dict``: the superproject commit, ``git
  describe --always --dirty``, the branch, the dirty state with every dirty
  path (also inside submodules), a short hash of the uncommitted content
  (tracked diffs and untracked files) so that two dirty trees can be told
  apart, every direct submodule's checked-out commit, and the lock file's hash
  with every deviation from it. ``{"available": False, "error": ...}``
  without git or a repository. A dirty tree is normal in the field: recorded,
  never refused.
- ``STAMP_DIRECTORY``/``STAMP_FILE``: ``<workspace>/.iii-deployment/stamp.json``
  on the runtime host, written by ``iii deploy dev``; ``BUILD_STAMP_FILE``:
  ``<install>/iii-build-stamp.json``, written into the cross-built install by
  ``iii deploy dev --build`` (a build and a deployment may come from different
  trees).
- ``summary(version) -> str``: one line, e.g. ``abc1234-dirty (3 dirty paths,
  diff 9f2c41d0) on deployment-infrastructure-redesign``.
- ``compact_version(version, limit=RECORDED_DIRTY_PATHS) -> dict``: the
  version a flight record keeps: the first ``limit`` dirty paths, their count
  (``dirty_path_count``) and ``dirty_paths_truncated``; the content hash
  still covers every one. A tree with thousands of untracked files made every
  flight.yaml a megabyte, rewritten at each flight record update.
- ``merge_stamp(previous, deployment) -> dict``: the stamp after a deployment:
  ``deployment`` (the latest) plus ``components``, each synchronized path with
  the version it was last deployed from (a deployment may send only some
  paths, ``--path``, or leave out dirty components).
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Callable, Mapping, Sequence

STAMP_SCHEMA = "iii.deployment-stamp/v1"
BUILD_STAMP_SCHEMA = "iii.build-stamp/v1"
VERSION_SCHEMA = "iii.workspace-version/v1"
STAMP_DIRECTORY = ".iii-deployment"
STAMP_FILE = "stamp.json"
BUILD_STAMP_FILE = "iii-build-stamp.json"
LOCK_FILE = "deps/submodule-lock.txt"
# Untracked files larger than this enter the content hash by size only.
UNTRACKED_HASH_LIMIT = 1_000_000
GIT_TIMEOUT_S = 30.0
# Dirty paths a flight record lists (compact_version); the count is kept.
RECORDED_DIRTY_PATHS = 50

Runner = Callable[..., subprocess.CompletedProcess]


def _git(root: Path, *args: str, run: Runner = subprocess.run) -> str:
    result = run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        timeout=GIT_TIMEOUT_S,
        check=False,
    )
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", "replace") if isinstance(result.stderr, bytes) else str(result.stderr)
        raise RuntimeError(f"git {' '.join(args)}: {stderr.strip() or result.returncode}")
    out = result.stdout
    return out.decode("utf-8", "replace") if isinstance(out, bytes) else str(out)


def _git_bytes(root: Path, *args: str, run: Runner = subprocess.run) -> bytes:
    result = run(["git", "-C", str(root), *args], capture_output=True, timeout=GIT_TIMEOUT_S, check=False)
    out = result.stdout
    return out if isinstance(out, bytes) else str(out).encode("utf-8")


def _porcelain_paths(text: str) -> list[tuple[str, str]]:
    """(status, path) of ``git status --porcelain=v1`` lines."""
    entries = []
    for line in text.splitlines():
        if len(line) < 4:
            continue
        status, path = line[:2], line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        entries.append((status, path.strip('"')))
    return entries


def submodule_paths(root: Path, *, run: Runner = subprocess.run) -> list[str]:
    try:
        text = _git(root, "config", "--file", ".gitmodules", "--get-regexp", r"^submodule\..*\.path$", run=run)
    except RuntimeError:
        return []
    return sorted(line.split(" ", 1)[1].strip() for line in text.splitlines() if " " in line)


def read_lock(root: Path) -> dict[str, str]:
    lock: dict[str, str] = {}
    try:
        text = (Path(root) / LOCK_FILE).read_text(encoding="utf-8")
    except OSError:
        return lock
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) == 2:
            lock[parts[0]] = parts[1]
    return lock


def _hash_untracked(digest: Any, root: Path, paths: Sequence[str]) -> None:
    for relative in sorted(paths):
        path = Path(root) / relative
        digest.update(b"untracked\0" + relative.encode("utf-8") + b"\0")
        try:
            size = path.stat().st_size
            if path.is_file() and size <= UNTRACKED_HASH_LIMIT:
                digest.update(path.read_bytes())
            else:
                digest.update(f"size:{size}".encode())
        except OSError:
            digest.update(b"unreadable")


def workspace_version(root: Path | str, *, run: Runner = subprocess.run) -> dict[str, Any]:
    root = Path(root)
    if shutil.which("git") is None and run is subprocess.run:
        return {"schema": VERSION_SCHEMA, "available": False, "error": "git is not installed"}
    try:
        commit = _git(root, "rev-parse", "HEAD", run=run).strip()
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        return {"schema": VERSION_SCHEMA, "available": False, "error": f"not a git workspace: {exc}"}
    try:
        describe = _git(root, "describe", "--always", "--dirty", "--tags", run=run).strip()
    except (RuntimeError, subprocess.SubprocessError):
        describe = commit[:12]
    try:
        branch = _git(root, "branch", "--show-current", run=run).strip() or None
    except (RuntimeError, subprocess.SubprocessError):
        branch = None
    submodules = submodule_paths(root, run=run)
    status = _porcelain_paths(
        _git(root, "status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none", run=run)
    )
    digest = hashlib.sha256()
    digest.update(_git_bytes(root, "diff", "HEAD", "--binary", "--ignore-submodules=all", run=run))
    dirty_paths: list[str] = []
    untracked: list[str] = []
    dirty_submodules = []
    for code, path in status:
        if path.rstrip("/") in submodules:
            dirty_submodules.append(path.rstrip("/"))
            continue
        dirty_paths.append(path)
        if code == "??":
            untracked.append(path)
    _hash_untracked(digest, root, untracked)
    lock = read_lock(root)
    modules: dict[str, dict[str, Any]] = {}
    deviations: dict[str, dict[str, str | None]] = {}
    for path in submodules:
        module_root = root / path
        entry: dict[str, Any] = {}
        try:
            entry["commit"] = _git(module_root, "rev-parse", "HEAD", run=run).strip()
        except (RuntimeError, OSError, subprocess.SubprocessError):
            entry["commit"] = None
            entry["error"] = "not checked out"
            modules[path] = entry
            continue
        if path in dirty_submodules:
            inner = _porcelain_paths(
                _git(module_root, "status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=all", run=run)
            )
            if inner:
                entry["dirty"] = True
                inner_paths = [f"{path}/{name}" for _, name in inner]
                dirty_paths.extend(inner_paths)
                digest.update(b"module\0" + path.encode("utf-8") + b"\0")
                digest.update(_git_bytes(module_root, "diff", "HEAD", "--binary", "--ignore-submodules=all", run=run))
                _hash_untracked(digest, module_root, [name for code, name in inner if code == "??"])
            else:
                # Only the gitlink moved: the submodule is at another commit.
                entry["dirty"] = False
                dirty_paths.append(path)
        else:
            entry["dirty"] = False
        modules[path] = entry
        locked = lock.get(path)
        if locked != entry["commit"]:
            deviations[path] = {"lock": locked, "actual": entry["commit"]}
    try:
        lock_sha = hashlib.sha256((root / LOCK_FILE).read_bytes()).hexdigest()
    except OSError:
        lock_sha = None
    dirty = bool(dirty_paths)
    return {
        "schema": VERSION_SCHEMA,
        "available": True,
        "commit": commit,
        "describe": describe,
        "branch": branch,
        "dirty": dirty,
        "dirty_paths": sorted(dict.fromkeys(dirty_paths)),
        "diff_sha256": digest.hexdigest()[:16] if dirty else None,
        "submodules": modules,
        "lock_sha256": lock_sha,
        "lock_deviations": deviations,
    }


def summary(version: Mapping[str, Any] | None) -> str:
    if not isinstance(version, Mapping) or not version.get("available", True) or not version.get("commit"):
        detail = (version or {}).get("error") if isinstance(version, Mapping) else None
        return f"unknown ({detail})" if detail else "unknown"
    text = str(version.get("describe") or str(version["commit"])[:12])
    if version.get("dirty"):
        count = version.get("dirty_path_count")
        if not isinstance(count, int):
            count = len(version.get("dirty_paths") or [])
        text += f" ({count} dirty path{'s' if count != 1 else ''}, diff {version.get('diff_sha256')})"
    deviations = version.get("lock_deviations") or {}
    if deviations:
        text += f", {len(deviations)} submodule{'s' if len(deviations) != 1 else ''} off the lock"
    if version.get("branch"):
        text += f" on {version['branch']}"
    return text


def compact_version(version: Mapping[str, Any] | None, limit: int = RECORDED_DIRTY_PATHS) -> dict[str, Any]:
    """``version`` with at most ``limit`` dirty paths listed (see the module doc)."""
    if not isinstance(version, Mapping):
        return {}
    compact = dict(version)
    paths = list(version.get("dirty_paths") or [])
    count = version.get("dirty_path_count")
    compact["dirty_path_count"] = count if isinstance(count, int) else len(paths)
    if len(paths) > limit:
        compact["dirty_paths"] = paths[:limit]
        compact["dirty_paths_truncated"] = True
    return compact


def merge_stamp(previous: Mapping[str, Any] | None, deployment: Mapping[str, Any]) -> dict[str, Any]:
    """The runtime host's stamp after ``deployment`` (see the module doc)."""
    previous = dict(previous or {}) if isinstance(previous, Mapping) else {}
    components = dict(previous.get("components") or {})
    version = deployment.get("version") or {}
    modules = version.get("submodules") or {}
    dirty_paths = list(version.get("dirty_paths") or [])
    for path in deployment.get("synced_paths") or []:
        module = modules.get(path) or {}
        own_dirty = [item for item in dirty_paths if item == path or item.startswith(path.rstrip("/") + "/")]
        components[path] = {
            "commit": module.get("commit") or version.get("commit"),
            "dirty": bool(own_dirty),
            "dirty_paths": own_dirty,
            "deployed_at": deployment.get("deployed_at"),
        }
    return {
        "schema": STAMP_SCHEMA,
        "deployment": dict(deployment),
        "components": dict(sorted(components.items())),
        "previous_deployed_at": (previous.get("deployment") or {}).get("deployed_at"),
    }


def deployment_record(
    version: Mapping[str, Any],
    *,
    deployed_at: str,
    host: str,
    user: str | None,
    synced_paths: Sequence[str],
    excluded_dirty: Sequence[str] = (),
    built: bool = False,
) -> dict[str, Any]:
    """What one ``iii deploy dev`` sent (the ``deployment`` of the stamp)."""
    return {
        "deployed_at": deployed_at,
        "deployed_from": {"host": host, "user": user or os.environ.get("USER")},
        "version": dict(version),
        "synced_paths": list(synced_paths),
        "excluded_dirty_components": list(excluded_dirty),
        "built": bool(built),
    }
