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
from urllib.parse import urlsplit, urlunsplit

from soar_sdk.abstract import SOARClient
from soar_sdk.action_results import ActionOutput, ActionResult, OutputField
from soar_sdk.exceptions import ActionFailure
from soar_sdk.params import Params

from ..asset import Asset
from ..git_support import (
    GitRepositoryError,
    authenticated_remote,
    build_git_config,
    git_transport_environment,
    current_branch,
    open_repository,
    repository_path,
)


class GitPullOutput(ActionOutput):
    branch_name: str = OutputField(column_name="Branch Name", example_values=["master"])
    repo_dir: str = OutputField(
        cef_types=["file path"],
        example_values=[
            "/opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo"
        ],
    )
    repo_name: str = OutputField(column_name="Repo Name", example_values=["repo2"])
    response: str = OutputField(example_values=["Already up-to-date."])


def git_pull(params: Params, soar: SOARClient, asset: Asset):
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
        repo = open_repository(config)
        tracking = repo.active_branch.tracking_branch()
        if tracking is None:
            raise ActionFailure("The current branch has no upstream configured")
        remote_name = tracking.remote_name
        if not config.repo_uri:
            # A repo-name-only asset may reuse the saved location, but never its
            # embedded HTTPS credentials after the asset credentials change.
            saved_url = repo.remote(remote_name).url
            parsed = urlsplit(saved_url)
            config.repo_uri = (
                urlunsplit(parsed._replace(netloc=parsed.netloc.rsplit("@", 1)[-1]))
                if parsed.scheme in {"http", "https"}
                else saved_url
            )
        remote = authenticated_remote(config)
        repo_dir = repository_path(config)
        try:
            # Use the tracked branch with current credentials for this invocation;
            # leave the persisted remote and branch configuration untouched.
            response = repo.git.pull(
                remote, tracking.remote_head, env=git_transport_environment(config)
            )
        except Exception as exc:
            message = str(exc)
            if "You have not concluded your merge" in message:
                message = "Please, commit your changes before you can merge."
            elif "Pull is not possible because you have unmerged files" in message:
                message = "Pull is not possible because you have unmerged files. Fix them and make a commit."
            else:
                message = "Error while pulling the repository; check connectivity, authentication, and local merge state"
            raise ActionFailure(message) from exc
    except ActionFailure as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except GitRepositoryError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except ValueError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except Exception as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    soar.set_message(f"Repo {config.repo_name} pulled successfully")
    return GitPullOutput(
        repo_name=config.repo_name or "",
        repo_dir=str(repo_dir),
        branch_name=current_branch(repo, config.branch_name),
        response=response,
    )
