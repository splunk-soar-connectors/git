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

from .actions.clone_repo import CloneRepoParams, clone_repo
from .actions.pull import git_pull
from .actions.status import git_status
from .asset import Asset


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
    try:
        git_status(Params(), soar, effective_asset)
    except ActionFailure:
        clone_repo(
            CloneRepoParams(
                repo_url=effective_asset.repo_uri, branch=effective_asset.branch_name
            ),
            soar,
            effective_asset,
        )
    else:
        git_pull(Params(), soar, effective_asset)
    # Return an explicit result so internal actions' summaries are not inherited.
    return ActionResult(
        status=True, message=soar.get_message(), param=params.model_dump()
    )
