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
from ..state import creating_parents, repository_entry


class RenameFileParams(Params):
    repo_name: str | None = Param(description="Local repository name")
    old_file_path: str = Param(
        description="Current file path relative to the repository",
        cef_types=["file path"],
    )
    new_file_path: str = Param(
        description="Destination path relative to the repository",
        cef_types=["file path"],
    )


class RenameFileOutput(ActionOutput):
    repo_name: str = OutputField(column_name="Repo Name")
    repo_dir: str = OutputField(cef_types=["file path"])
    old_file_path: str = OutputField(
        cef_types=["file path"], column_name="Old File Path"
    )
    new_file_path: str = OutputField(
        cef_types=["file path"], column_name="New File Path"
    )


def rename_file(params: RenameFileParams, soar: SOARClient, asset: Asset):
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
        source = repository_entry(repo_dir, params.old_file_path)
        destination = repository_entry(repo_dir, params.new_file_path)
        if not source.is_file():
            raise ActionFailure(
                f"File '{params.old_file_path}' does not exist or is not a file"
            )
        if destination.exists() or destination.is_symlink():
            raise ActionFailure(
                f"File '{params.new_file_path}' already exists in the local repository"
            )
        repo.git.ls_files(
            "--error-unmatch",
            "--",
            f":(literal){source.relative_to(repo_dir).as_posix()}",
        )
        with creating_parents(destination):
            repo.git.mv("--", str(source), str(destination))
    except Exception as exc:
        return ActionResult(
            status=False,
            message=f"Unable to rename file: {exc}",
            param=params.model_dump(),
        )
    soar.set_message(
        f"File '{params.old_file_path}' renamed to '{params.new_file_path}' successfully"
    )
    return RenameFileOutput(
        repo_name=config.repo_name or "",
        repo_dir=str(repo_dir),
        old_file_path=source.relative_to(repo_dir).as_posix(),
        new_file_path=destination.relative_to(repo_dir).as_posix(),
    )
