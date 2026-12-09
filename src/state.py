# Copyright (c) 2026 Splunk Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Filesystem boundary for persistent Git working trees and SSH keys."""

from __future__ import annotations

import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from shutil import copy2, rmtree

APP_ID = "ff116964-86f7-4e29-8763-4462ce0d39a7"


def app_state_dir() -> Path:
    """Use the same platform-resolved storage root as legacy get_state_dir()."""
    if os.environ.get("PHANTOM_IS_ONPREM_BROKER_INSTALL") == "1":
        # Broker releases can retain a PHANTOM_HOME-based platform constant.
        # SPLUNK_DATA is supplied by the broker executor for persistent storage.
        root = Path(os.environ.get("SPLUNK_DATA", "/splunk_data"))
        return (root / "local_data" / "app_states" / APP_ID).resolve()
    try:
        from phantom.base_connector import APPS_STATE_PATH
    except ModuleNotFoundError as exc:
        if exc.name not in {"phantom", "phantom.base_connector"}:
            raise
        # Offline SDK execution has no platform module or broker storage mapping.
        root = Path(os.environ.get("PHANTOM_HOME", "/opt/phantom"))
        state_root = root / "local_data" / "app_states"
    else:
        state_root = Path(APPS_STATE_PATH)
    return (state_root / APP_ID).resolve()


def contained_path(root: Path, name: str) -> Path:
    """Resolve a single child path and reject traversal or symlink escapes."""
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ValueError("Repo name must be a single directory name")
    resolved_root = root.resolve()
    candidate = (resolved_root / name).resolve()
    if candidate == resolved_root or not candidate.is_relative_to(resolved_root):
        raise ValueError("Repo path must be inside the connector state directory")
    return candidate


def repo_file(root: Path, repo_name: str, file_path: str) -> Path:
    """Validate containment without replacing the named entry with its symlink target."""
    repo = contained_path(root, repo_name)
    return repository_entry(repo, file_path)


def repository_entry(repo: Path, file_path: str, *, allow_root: bool = False) -> Path:
    """Validate a literal relative name, including its significant whitespace."""
    if allow_root and file_path in {"", "/"}:
        return repo
    relative = Path(file_path)
    if not file_path or relative.is_absolute():
        raise ValueError("Path must be relative to the git repository")
    candidate = repo / relative
    resolved = candidate.resolve()
    if not resolved.is_relative_to(repo) or resolved == repo:
        raise ValueError("Path outside git repository")
    if any(
        part.casefold() == ".git"
        for part in (*relative.parts, *resolved.relative_to(repo).parts)
    ):
        raise ValueError("Cannot access Git metadata")
    return candidate


@contextmanager
def creating_parents(path: Path):
    """On failure, remove only empty parent directories created by this call."""
    created = []
    missing = []
    parent = path.parent
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    try:
        for directory in reversed(missing):
            try:
                directory.mkdir()
            except FileExistsError:
                if not directory.is_dir():
                    raise
            else:
                info = directory.stat()
                created.append((directory, info.st_dev, info.st_ino))
        yield
    except BaseException:
        for directory, device, inode in reversed(created):
            try:
                info = directory.lstat()
                if (info.st_dev, info.st_ino) == (device, inode):
                    directory.rmdir()
            except OSError:
                # Preserve pre-existing/concurrent content and the original error.
                pass
        raise


def _entry_state(path: Path) -> tuple | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


@contextmanager
def file_change(
    path: Path,
    contents: bytes | None,
    *,
    recovery_dir: Path,
    create: bool = False,
    mode: int | None = None,
):
    """Replace an entry, or remove it for None, restoring it if the body fails.

    Callers own Git staging and resolve write-through symlinks explicitly. Keep
    the original in a private directory if rollback fails or observes another
    writer, rather than overwriting that writer or discarding recovery data.
    """
    original = _entry_state(path)
    if create and original is not None:
        raise FileExistsError(f"File '{path.name}' already exists")
    if original is not None and not (
        stat.S_ISREG(original[2]) or stat.S_ISLNK(original[2])
    ):
        raise ValueError(f"Not a regular file or symlink: {path}")
    temporary = Path(tempfile.mkdtemp(prefix=".git-recovery-", dir=recovery_dir))
    saved = temporary / "original"
    changed = False
    installed = None
    retain = False
    try:
        if original is not None:
            copy2(path, saved, follow_symlinks=False)
        prepared = temporary / "replacement"
        if contents is not None:
            if original is not None and stat.S_ISREG(original[2]):
                copy2(saved, prepared)
            prepared.write_bytes(contents)
            if mode is not None:
                prepared.chmod(mode)
        if _entry_state(path) != original:
            raise OSError(f"File changed before replacement: {path}")
        if contents is None:
            path.unlink()
        elif create:
            # Install the complete file without overwriting a concurrently created entry.
            os.link(prepared, path)
        else:
            prepared.replace(path)
        changed = True
        installed = _entry_state(path)
        yield
    except BaseException as error:
        if changed:
            try:
                if _entry_state(path) != installed:
                    raise OSError("file changed after this operation")
                if original is None:
                    path.unlink()
                elif installed is None:
                    os.link(saved, path, follow_symlinks=False)
                else:
                    saved.replace(path)
            except OSError as rollback_error:
                retain = True
                raise OSError(
                    f"{error}; rollback could not restore {path}: {rollback_error}. "
                    f"Recovery files retained in {temporary}"
                ) from error
        raise
    finally:
        if not retain:
            rmtree(temporary)
