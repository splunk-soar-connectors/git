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
from ..state import repository_entry


class GetFileParams(Params):
    repo_name: str | None = Param(description="Local repository name")
    file_path: str = Param(
        description="File path relative to the repository", cef_types=["file path"]
    )
    save_to_vault: bool | None = Param(
        description="Save the file to the vault instead of returning text"
    )
    vault_filename: str | None = Param(description="Filename to use in the vault")


class GetFileOutput(ActionOutput):
    repo_name: str = OutputField(column_name="Repo Name")
    repo_dir: str = OutputField(cef_types=["file path"])
    file_path: str = OutputField(cef_types=["file path"], column_name="File Path")
    file_name: str
    contents: str | None = OutputField(column_name="Contents")
    vault_id: str | None = OutputField(cef_types=["vault id"], column_name="Vault ID")
    vault_filename: str | None = None
    is_binary: bool = OutputField(column_name="Is Binary")


def get_file(params: GetFileParams, soar: SOARClient, asset: Asset):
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
        del repo
        target = repository_entry(repo_dir, params.file_path)
        if not target.is_file():
            raise ActionFailure(
                f"File '{params.file_path}' does not exist or is not a file"
            )
        content = target.read_bytes()
        is_binary = b"\0" in content
        text = None
        if not is_binary:
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError:
                is_binary = True
        result = GetFileOutput(
            repo_name=config.repo_name or "",
            repo_dir=str(repo_dir),
            file_path=target.relative_to(repo_dir).as_posix(),
            file_name=target.name,
            is_binary=is_binary,
        )
        if is_binary or params.save_to_vault:
            result.vault_filename = (params.vault_filename or "").strip() or target.name
            result.vault_id = soar.vault.create_attachment(
                container_id=soar.get_executing_container_id(),
                file_content=content,
                file_name=result.vault_filename,
            )
            if not result.vault_id:
                raise ActionFailure("Error adding file to vault: no vault ID returned")
        else:
            result.contents = text
    except Exception as exc:
        return ActionResult(
            status=False,
            message=f"Error retrieving file: {exc}",
            param=params.model_dump(),
        )
    soar.set_message(f"File '{params.file_path}' retrieved successfully")
    return result
