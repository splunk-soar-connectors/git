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
from pydantic import field_serializer
from soar_sdk.abstract import SOARClient
from soar_sdk.action_results import ActionOutput, ActionResult, OutputField
from soar_sdk.exceptions import ActionFailure
from soar_sdk.params import Params

from ..asset import Asset
from ..git_support import (
    GitRepositoryError,
    authenticated_remote,
    build_git_config,
    open_repository,
    repository_path,
)


class StagedOutput(ActionOutput):
    U: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Staged Conflict",
        example_values=["conflicted_file"],
    )
    T: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Staged Type Changed",
        example_values=["type_changed_file"],
    )
    C: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Staged Copied",
        example_values=["copied_file"],
    )
    deleted: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Staged Deleted",
        example_values=["deleted_file"],
    )
    modified: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Staged Modified",
        example_values=["modified_file"],
    )
    new_file: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Staged New File",
        example_values=["new_file"],
    )
    renamed: list[str] | None = OutputField(
        column_name="Staged Renamed",
        example_values=["old_file -> new_file"],
    )


class UnstagedOutput(ActionOutput):
    U: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Unstaged Conflict",
        example_values=["conflicted_file"],
    )
    T: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Unstaged Type Changed",
        example_values=["type_changed_file"],
    )
    C: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Unstaged Copied",
        example_values=["copied_file"],
    )
    deleted: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Unstaged Deleted",
        example_values=["deleted_file"],
    )
    modified: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Unstaged Modified",
        example_values=["modified_file"],
    )
    new_file: list[str] | None = OutputField(
        cef_types=["file path"],
        column_name="Unstaged New File",
        example_values=["new_file"],
    )
    renamed: list[str] | None = OutputField(
        column_name="Unstaged Renamed",
        example_values=["old_file -> new_file"],
    )


class GitStatusOutput(ActionOutput):
    repo_dir: str = OutputField(
        cef_types=["file path"],
        column_name="Repository Directory",
        example_values=[
            "/opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo"
        ],
    )
    staged: StagedOutput | None = OutputField(column_name="Staged Changes")
    output: str = OutputField(
        column_name="Git Status",
        example_values=[
            "On branch master\nYour branch is up-to-date with 'origin/master'.\nnothing to commit, working directory clean"
        ],
    )
    unstaged: UnstagedOutput | None = OutputField(column_name="Unstaged Changes")
    untracked_files: list[str] = OutputField(
        cef_types=["file path"],
        column_name="Untracked Files",
        example_values=["untracked_file"],
    )

    @field_serializer("staged", "unstaged")
    def serialize_changes(self, changes: StagedOutput | UnstagedOutput | None):
        return changes.model_dump(exclude_none=True) if changes is not None else None


class GitStatusSummary(ActionOutput):
    status: str


def git_status(params: Params, soar: SOARClient, asset: Asset):
    config = build_git_config(
        repo_uri=asset.repo_uri,
        repo_name=asset.repo_name,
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
        status = repo.git.status()
        porcelain = repo.git.status("--porcelain")
    except ActionFailure as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except GitRepositoryError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except ValueError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except Exception as exc:
        return ActionResult(
            status=False,
            message=f"Error in git status: {exc}",
            param=params.model_dump(),
        )

    value_map = {"M": "modified", "R": "renamed", "D": "deleted", "A": "new_file"}
    staged: dict[str, list[str]] = {}
    unstaged: dict[str, list[str]] = {}
    untracked: list[str] = []
    for line in porcelain.splitlines():
        if len(line) < 4:
            continue
        status_staged, status_unstaged, filename = line[0], line[1], line[3:]
        if status_staged == status_unstaged == "?":
            untracked.append(filename)
            continue
        if status_staged != " ":
            staged.setdefault(value_map.get(status_staged, status_staged), []).append(
                filename
            )
        if status_unstaged != " ":
            unstaged.setdefault(
                value_map.get(status_unstaged, status_unstaged), []
            ).append(filename)

    status_lines = status.splitlines()
    if len(status_lines) > 1:
        soar.set_summary(GitStatusSummary(status=status_lines[1]))
    soar.set_message("Status: success")
    return GitStatusOutput(
        repo_dir=str(repo_dir),
        staged=staged,
        unstaged=unstaged,
        untracked_files=untracked,
        output=status,
    )
