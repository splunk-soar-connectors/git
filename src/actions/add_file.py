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
from pathlib import Path

from soar_sdk.abstract import SOARClient
from soar_sdk.action_results import ActionOutput, ActionResult, OutputField
from soar_sdk.exceptions import ActionFailure
from soar_sdk.params import Param, Params

from ..asset import Asset
from ..git_support import (
    GitRepositoryError,
    authenticated_remote,
    build_git_config,
    file_bytes,
    open_repository,
    repository_path,
)
from ..state import creating_parents, file_change, repo_file


class AddFileParams(Params):
    file_path: str = Param(
        description="File path in repo to add",
        primary=True,
        cef_types=["file path"],
        column_name="File Path",
    )
    contents: str | None = Param(
        description="Contents (text) of the file", column_name="Contents"
    )
    vault_id: str | None = Param(
        description="Vault ID",
        primary=True,
        cef_types=["vault id"],
        column_name="Vault ID",
    )


class AddFileOutput(ActionOutput):
    file_path: str = OutputField(cef_types=["file path"], example_values=["n1"])
    repo_dir: str = OutputField(
        cef_types=["file path"],
        example_values=[
            "/opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo"
        ],
    )
    repo_name: str = OutputField(column_name="Repo Name", example_values=["repo2"])


def add_file(params: AddFileParams, soar: SOARClient, asset: Asset):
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
        file_path = params.file_path.strip().strip("/")
        target = repo_file(config.state_dir, config.repo_name or "", file_path)
        if target.exists() or target.is_symlink():
            raise ActionFailure(
                f"File '{file_path}' already exists in the local repository"
            )
        contents = file_bytes(
            soar.vault,
            params.vault_id,
            params.contents,
            container_id=soar.get_executing_container_id(),
        )
        with (
            creating_parents(target),
            file_change(target, contents, recovery_dir=Path(repo.git_dir), create=True),
        ):
            repo.index.add([file_path])
    except ActionFailure as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except GitRepositoryError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except ValueError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except OSError as exc:
        return ActionResult(
            status=False,
            message="File name too long"
            if "File name too long" in str(exc)
            else str(exc),
            param=params.model_dump(),
        )
    except Exception as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    soar.set_message(f"File '{file_path}' added successfully")
    return AddFileOutput(
        file_path=file_path, repo_dir=str(repo_dir), repo_name=config.repo_name or ""
    )
