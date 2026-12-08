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

import git
from soar_sdk.abstract import SOARClient
from soar_sdk.action_results import ActionOutput, ActionResult, OutputField
from soar_sdk.params import Params

from ..asset import Asset
from ..state import APP_ID, app_state_dir


class ListReposOutput(ActionOutput):
    repo_dirs: list[str] = OutputField(
        cef_types=["file path"],
        column_name="Repository Directory",
        example_values=[
            "/opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo"
        ],
    )
    repos: list[str] = OutputField(
        column_name="Repository Name", example_values=["test_repo"]
    )


class ListReposSummary(ActionOutput):
    total_repos: int


def list_repos(params: Params, soar: SOARClient, asset: Asset):
    del asset
    state_dir = app_state_dir()
    repositories: dict[str, str] = {}
    try:
        children = [child for child in state_dir.iterdir() if child.is_dir()]
    except FileNotFoundError:
        children = []
    except OSError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())

    for child in children:
        try:
            repo_dir = Path(git.Repo(child).git_dir).parent.resolve()
            if not repo_dir.is_relative_to(state_dir.resolve()):
                continue
            if repo_dir.name != APP_ID and repo_dir.name not in repositories:
                repositories[repo_dir.name] = str(repo_dir)
        except git.exc.InvalidGitRepositoryError:
            continue
        except Exception as exc:
            return ActionResult(
                status=False, message=str(exc), param=params.model_dump()
            )

    repo_names = sorted(repositories)
    soar.set_summary(ListReposSummary(total_repos=len(repo_names)))
    return ListReposOutput(
        repos=repo_names, repo_dirs=[repositories[name] for name in repo_names]
    )
