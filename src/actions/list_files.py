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
from time import monotonic

import regex

from soar_sdk.abstract import SOARClient
from soar_sdk.action_results import ActionOutput, ActionResult, OutputField
from soar_sdk.exceptions import ActionFailure
from soar_sdk.params import Param, Params

from ..asset import Asset
from ..git_support import (
    authenticated_remote,
    build_git_config,
    open_repository,
    repository_path,
)
from ..state import repository_entry


class ListFilesParams(Params):
    repo_name: str | None = Param(description="Local repository name")
    file_path: str | None = Param(
        description="Directory path relative to the repository", cef_types=["file path"]
    )
    recursive: bool | None = Param(description="Include entries in subdirectories")
    name_regex: str | None = Param(
        description="Regular expression matching entry names (one second total matching budget)"
    )
    filter_type: str | None = Param(
        description="Entry types to include",
        default="both",
        value_list=["files", "directories", "both"],
    )


class FileEntry(ActionOutput):
    name: str = OutputField(column_name="Name")
    path: str = OutputField(cef_types=["file path"], column_name="Path")
    type: str = OutputField(column_name="Type")
    tracked: bool = OutputField(column_name="Tracked")
    size_bytes: int | None = OutputField(column_name="Size (Bytes)")


class ListFilesOutput(ActionOutput):
    repo_name: str = OutputField(column_name="Repo Name")
    repo_dir: str = OutputField(cef_types=["file path"])
    search_path: str
    files: list[FileEntry]


class ListFilesSummary(ActionOutput):
    total_files: int
    total_directories: int


def list_files(params: ListFilesParams, soar: SOARClient, asset: Asset):
    config = build_git_config(
        repo_uri=asset.repo_uri,
        repo_name=params.repo_name or asset.repo_name,
        branch_name=asset.branch_name,
        username=asset.username,
        password=asset.password,
        access_token=asset.access_token,
        asset_id=soar.get_asset_id(),
    )
    try:
        if config.repo_uri:
            authenticated_remote(config)
        repo = open_repository(config)
        repo_dir = repository_path(config)
        search_dir = repository_entry(repo_dir, params.file_path or "", allow_root=True)
        if not search_dir.is_dir():
            raise ActionFailure(
                f"Path '{params.file_path}' does not exist or is not a directory"
            )
        filter_type = (params.filter_type or "both").strip().lower()
        if filter_type not in {"files", "directories", "both"}:
            raise ActionFailure("filter_type must be one of: files, directories, both")
        pattern = params.name_regex or ""
        if len(pattern) > 200:
            raise ActionFailure("name_regex must be 200 characters or fewer")
        matcher = regex.compile(pattern) if pattern else None
        tracked = set(repo.git.ls_files("-z").split("\0"))
        remaining = 1.0
        entries = []
        candidates = []
        for directory, directories, files in search_dir.walk(follow_symlinks=False):
            directories[:] = [name for name in directories if name != ".git"]
            candidates.extend(
                directory / name for name in directories + files if name != ".git"
            )
            if not params.recursive:
                break
        for item in sorted(candidates):
            relative = item.relative_to(repo_dir)
            try:
                repository_entry(repo_dir, relative.as_posix())
            except ValueError:
                continue
            broken = item.is_symlink() and not item.exists()
            is_directory = not broken and item.is_dir()
            is_file = not broken and item.is_file()
            if filter_type == "files" and not is_file:
                continue
            if filter_type == "directories" and not is_directory:
                continue
            if matcher:
                if remaining <= 0:
                    raise TimeoutError
                started = monotonic()
                matched = matcher.search(item.name, timeout=remaining)
                remaining -= monotonic() - started
                if not matched:
                    continue
            entries.append(
                FileEntry(
                    name=item.name,
                    path=relative.as_posix(),
                    type="broken_symlink"
                    if broken
                    else ("directory" if is_directory else "file"),
                    tracked=relative.as_posix() in tracked,
                    size_bytes=item.stat().st_size if is_file else None,
                )
            )
    except TimeoutError:
        return ActionResult(
            status=False,
            message="name_regex exceeded the one-second matching budget",
            param=params.model_dump(),
        )
    except regex.error as exc:
        return ActionResult(
            status=False,
            message=f"Invalid regex pattern: {exc}",
            param=params.model_dump(),
        )
    except Exception as exc:
        return ActionResult(
            status=False,
            message=f"Error listing files: {exc}",
            param=params.model_dump(),
        )
    total_files = sum(entry.type == "file" for entry in entries)
    total_directories = sum(entry.type == "directory" for entry in entries)
    soar.set_summary(
        ListFilesSummary(total_files=total_files, total_directories=total_directories)
    )
    soar.set_message(
        f"Found {total_files} file(s) and {total_directories} directory(s)"
    )
    return ListFilesOutput(
        repo_name=config.repo_name or "",
        repo_dir=str(repo_dir),
        search_path=params.file_path or "/",
        files=entries,
    )
