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
import git
from soar_sdk.abstract import SOARClient
from soar_sdk.action_results import ActionOutput, ActionResult, OutputField
from soar_sdk.exceptions import ActionFailure
from soar_sdk.params import Param, Params

from ..asset import Asset
from ..git_support import (
    GitRepositoryError,
    authenticated_remote,
    build_git_config,
    git_transport_environment,
    repository_path,
)


class CloneRepoParams(Params):
    repo_url: str | None = Param(
        description="Repository URL",
        primary=True,
        cef_types=["github repo", "gitlab repo", "bitbucket repo", "git repo"],
    )
    branch: str | None = Param(
        description="Branch",
        primary=True,
        default="main",
        cef_types=["github branch", "gitlab branch", "bitbucket branch", "git branch"],
    )


class CloneRepoOutput(ActionOutput):
    branch_name: str = OutputField(column_name="Branch Name", example_values=["master"])
    repo_dir: str = OutputField(
        cef_types=["file path"],
        example_values=[
            "/opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo"
        ],
    )
    repo_name: str = OutputField(column_name="Repo Name", example_values=["repo2"])


def clone_repo(params: CloneRepoParams, soar: SOARClient, asset: Asset):
    if not asset.repo_uri and not params.repo_url:
        return ActionResult(
            status=False,
            message="You must either provide a URL to clone or configure the app with required information",
            param=params.model_dump(),
        )
    config = build_git_config(
        repo_uri=asset.repo_uri,
        repo_name=asset.repo_name,
        branch_name=asset.branch_name,
        username=asset.username,
        password=asset.password,
        access_token=asset.access_token,
        asset_id=soar.get_asset_id(),
        repo_url=params.repo_url,
        branch=params.branch,
    )
    try:
        remote = authenticated_remote(config)
        repo_dir = repository_path(config)
        try:
            git.Repo.clone_from(
                remote,
                to_path=repo_dir,
                branch=config.branch_name,
                env=git_transport_environment(config),
            )
        except Exception as exc:
            message = str(exc).replace(asset.password or "\0", "***")
            if "Repository not found" in message:
                message = "Repo not found"
            elif f"branch {config.branch_name} not found" in message:
                message = "Branch name is invalid/incorrect"
            elif "username" in message:
                message = "Invalid username or password. Please make sure that you have correct access rights andrepository exists"
            elif "Permission denied" in message:
                message = "Permission denied. Please make sure that you have correct access rights"
            elif "already exists" in message:
                message = "Repo already exists"
            else:
                message = f"Error while cloning the repository: {message}"
            raise ActionFailure(message) from exc
    except ActionFailure as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except GitRepositoryError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except ValueError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except Exception as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    soar.set_message(f"Repo {config.repo_name} cloned successfully")
    return CloneRepoOutput(
        repo_name=config.repo_name or "",
        repo_dir=str(repo_dir),
        branch_name=config.branch_name,
    )
