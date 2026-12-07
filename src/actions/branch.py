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
    GitRepositoryError,
    authenticated_remote,
    build_git_config,
    current_branch,
    open_repository,
    repository_path,
)


class GitCheckoutParams(Params):
    branch_name: str = Param(
        description="Branch name to checkout (default is 'master')",
        default="master",
        column_name="Parameter Branch Name",
    )


class GitCheckoutOutput(ActionOutput):
    branch_name: str = OutputField(column_name="Branch Name", example_values=["master"])
    repo_dir: str = OutputField(
        cef_types=["file path"],
        example_values=[
            "/opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo"
        ],
    )
    repo_name: str = OutputField(column_name="Repo Name", example_values=["repo2"])


def git_checkout(params: GitCheckoutParams, soar: SOARClient, asset: Asset):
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
        try:
            repo.git.checkout("-b", params.branch_name)
        except Exception as exc:
            if "already exists" not in str(exc):
                raise ActionFailure(f"Error while creating branch: {exc}") from exc
            try:
                repo.git.checkout(params.branch_name)
            except Exception as inner:
                raise ActionFailure(
                    f"Error switching to existing branch: {inner}"
                ) from inner
    except ActionFailure as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except GitRepositoryError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except ValueError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except Exception as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    branch = current_branch(repo, params.branch_name)
    soar.set_message(f"Successfully checked out branch: {params.branch_name}")
    return GitCheckoutOutput(
        repo_name=config.repo_name or "", repo_dir=str(repo_dir), branch_name=branch
    )
