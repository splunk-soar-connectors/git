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
    push_error_message,
    push_auth_options,
    repository_path,
)


class GitPushParams(Params):
    set_upstream: bool | None = Param(
        description="Set upstream for the branch if it does not exist on remote",
        default=False,
    )
    remote: str | None = Param(description="Name of the remote", default="")
    remote_branch: str | None = Param(
        description="Name of the remote branch", default=""
    )


class GitPushOutput(ActionOutput):
    branch_name: str = OutputField(column_name="Branch Name", example_values=["master"])
    repo_dir: str = OutputField(
        cef_types=["file path"],
        example_values=[
            "/opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo"
        ],
    )
    repo_name: str = OutputField(column_name="Repo Name", example_values=["repo2"])


def git_push(params: GitPushParams, soar: SOARClient, asset: Asset):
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
            if str(params.set_upstream).lower() == "true":
                remote = params.remote or "origin"
                local_branch = repo.git.rev_parse("--abbrev-ref", "HEAD").strip()
                if local_branch == "HEAD":
                    raise ActionFailure(
                        "Unable to set upstream while in detached HEAD. Checkout a branch first"
                    )
                target_branch = params.remote_branch or local_branch
                repo.git.execute(
                    [
                        repo.git.GIT_PYTHON_GIT_EXECUTABLE,
                        *push_auth_options(repo, config),
                        "push",
                        "-u",
                        remote,
                        f"{local_branch}:{target_branch}",
                    ]
                )
            else:
                repo.git.execute(
                    [
                        repo.git.GIT_PYTHON_GIT_EXECUTABLE,
                        *push_auth_options(repo, config),
                        "push",
                    ]
                )
        except ActionFailure:
            raise
        except Exception as exc:
            message = push_error_message(exc)
            raise ActionFailure(message) from exc
    except ActionFailure as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except GitRepositoryError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except ValueError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except Exception as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    branch = current_branch(repo, config.branch_name)
    soar.set_message(f"Repo {config.repo_name} pushed successfully")
    return GitPushOutput(
        repo_name=config.repo_name or "", repo_dir=str(repo_dir), branch_name=branch
    )
