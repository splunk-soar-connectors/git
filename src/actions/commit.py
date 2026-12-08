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


class GitCommitParams(Params):
    message: str = Param(
        description="Commit message (Default: committed from splunk soar)",
        default="committed from phantom",
        column_name="Commit Message",
    )
    push: bool | None = Param(description="Push to remote after commit")


class GitCommitOutput(ActionOutput):
    branch_name: str = OutputField(column_name="Branch Name", example_values=["master"])
    commit_message: str = OutputField(example_values=["committed from phantom"])
    commit_sha: str = OutputField(column_name="Commit SHA")
    repo_dir: str = OutputField(
        cef_types=["file path"],
        example_values=[
            "/opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo"
        ],
    )
    repo_name: str = OutputField(column_name="Repo Name", example_values=["repo2"])


def git_commit(params: GitCommitParams, soar: SOARClient, asset: Asset):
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
        identity = asset.username or "default"
        if any(char in identity for char in ("\n", "\r", "\0", "[")):
            raise ActionFailure(
                "Username contains characters that are unsafe for Git configuration"
            )
        with repo.config_writer() as writer:
            writer.set_value("user", "name", identity)
            writer.set_value("user", "email", identity)
        try:
            repo.git.commit(m=params.message)
        except Exception as exc:
            message = (
                "Nothing to commit, working directory clean."
                if "nothing to commit" in str(exc)
                else f"Error while committing the repo: {exc}"
            )
            raise ActionFailure(message) from exc
        output = GitCommitOutput(
            repo_name=config.repo_name or "",
            repo_dir=str(repo_dir),
            branch_name=current_branch(repo, config.branch_name),
            commit_message=params.message,
            commit_sha=repo.head.commit.hexsha,
        )
        if str(params.push).lower() == "true":
            try:
                repo.git.push()
            except Exception as exc:
                message = str(exc)
                if "You may want to first integrate the remote changes" in message:
                    message = "Latest changes are not available in local repo. You may want to do a git pull first before pushing again."
                elif "Invalid username or password" in message:
                    message = "Authentication failed"
                else:
                    message = f"Error while pushing the repository to remote server: {message}"
                result = ActionResult(
                    status=False,
                    message=f"Commit {output.commit_sha} was created locally, but push failed: {message}. "
                    "Resolve the push failure and retry Git Push; do not repeat Git Commit.",
                    param=params.model_dump(),
                )
                result.add_data(output.model_dump())
                return result
    except ActionFailure as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except GitRepositoryError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except ValueError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except Exception as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    soar.set_message(f"Commit to repo {config.repo_name} completed successfully")
    return output
