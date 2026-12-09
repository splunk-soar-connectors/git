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
from soar_sdk.action_results import ActionResult
from soar_sdk.exceptions import ActionFailure
from soar_sdk.params import Param, Params
from urllib.parse import urlsplit, urlunsplit

from .actions.clone_repo import CloneRepoParams, clone_repo
from .asset import Asset
from .git_support import (
    authenticated_remote,
    build_git_config,
    git_transport_environment,
    open_repository,
    repository_path,
)


class GitPollParams(Params):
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


def on_poll(params: GitPollParams, soar: SOARClient, asset: Asset):
    """Synchronize a checkout without ingesting containers or artifacts."""
    effective_asset = asset.model_copy(
        update={
            "repo_uri": params.repo_url or asset.repo_uri,
            "branch_name": params.branch or asset.branch_name,
        }
    )
    config = build_git_config(
        repo_uri=effective_asset.repo_uri,
        repo_name=effective_asset.repo_name,
        branch_name=effective_asset.branch_name,
        username=effective_asset.username,
        password=effective_asset.password,
        access_token=effective_asset.access_token,
        asset_id=soar.get_asset_id(),
    )
    try:
        remote = authenticated_remote(config)
        repo_dir = repository_path(config)
        if not repo_dir.exists():
            result = clone_repo(
                CloneRepoParams(repo_url=config.repo_uri, branch=config.branch_name),
                soar,
                effective_asset,
            )
            if isinstance(result, ActionResult) and not result.get_status():
                return ActionResult(
                    status=False,
                    message=result.get_message(),
                    param=params.model_dump(),
                )
        else:
            with open_repository(config) as repo:
                if _remote_identity(repo.remote("origin").url) != _remote_identity(
                    config.repo_uri
                ):
                    raise ActionFailure(
                        "Existing checkout remote does not match the requested repository. "
                        "Use a different repo_name or delete the checkout before polling."
                    )
                if (
                    repo.head.is_detached
                    or repo.active_branch.name != config.branch_name
                ):
                    raise ActionFailure(
                        "Existing checkout branch does not match the requested branch. "
                        "Use a different repo_name or explicitly check out the requested branch before polling."
                    )
                # Pull the requested branch using the current asset credentials,
                # rather than an existing checkout's possibly stale upstream.
                try:
                    repo.git.pull(
                        remote,
                        config.branch_name,
                        env=git_transport_environment(config),
                    )
                except Exception as exc:
                    # Git exceptions can contain a credential-bearing remote URL.
                    raise ActionFailure(
                        "Error while pulling the repository; check connectivity and local merge state"
                    ) from exc
                soar.set_message(f"Repo {config.repo_name} pulled successfully")
    except Exception as exc:
        message = (
            str(exc)
            if isinstance(exc, ActionFailure)
            else "Unable to verify the polling checkout"
        )
        return ActionResult(status=False, message=message, param=params.model_dump())
    # Internal clone summaries must not leak into the polling result.
    return ActionResult(
        status=True, message=soar.get_message(), param=params.model_dump()
    )


def _remote_identity(remote: str | None) -> str:
    """Compare repository locations without credential values or trailing slashes."""
    if not remote:
        return ""
    parsed = urlsplit(remote)
    return urlunsplit(
        parsed._replace(
            netloc=parsed.netloc.rsplit("@", 1)[-1], path=parsed.path.rstrip("/")
        )
    )
