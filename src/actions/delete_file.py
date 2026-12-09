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
    open_repository,
    repository_path,
)
from ..state import file_change, repo_file


class DeleteFileParams(Params):
    file_path: str = Param(
        description="File path in repo to delete",
        primary=True,
        cef_types=["file path"],
        column_name="File Path",
    )


class DeleteFileOutput(ActionOutput):
    file_path: str = OutputField(cef_types=["file path"], example_values=["n1"])
    repo_dir: str = OutputField(
        cef_types=["file path"],
        example_values=[
            "/opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo"
        ],
    )
    repo_name: str = OutputField(column_name="Repo Name", example_values=["repo2"])


def delete_file(params: DeleteFileParams, soar: SOARClient, asset: Asset):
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
        if not target.exists() and not target.is_symlink():
            raise ActionFailure(
                f"File '{file_path}' is not present in the local repository"
            )
        with file_change(target, None, recovery_dir=Path(repo.git_dir)):
            try:
                repo.git.rm("--cached", "--", f":(literal){file_path}")
            except Exception as exc:
                message = f"Error while deleting the file from local repository: {exc}"
                if "did not match any files" in str(exc):
                    message = (
                        f"File '{file_path}' does not exists in the local repository"
                    )
                raise ActionFailure(message) from exc
    except ActionFailure as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except GitRepositoryError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except ValueError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except OSError as exc:
        return ActionResult(
            status=False,
            message=f"Unable to delete file: {exc}",
            param=params.model_dump(),
        )
    except Exception as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    soar.set_message(f"File '{file_path}' deleted successfully")
    return DeleteFileOutput(
        file_path=file_path, repo_dir=str(repo_dir), repo_name=config.repo_name or ""
    )
