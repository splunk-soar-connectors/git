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
from shutil import rmtree

from soar_sdk.abstract import SOARClient
from soar_sdk.action_results import ActionOutput, ActionResult, OutputField
from soar_sdk.exceptions import ActionFailure
from soar_sdk.params import Param, Params

from ..asset import Asset
from ..git_support import authenticated_remote, build_git_config, repository_path


class DeleteRepoParams(Params):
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


class DeleteRepoOutput(ActionOutput):
    repo_dir: str = OutputField(
        column_name="Repository Directory",
        cef_types=["file path"],
        example_values=[
            "/opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo"
        ],
    )
    unable_to_delete: list[str] = OutputField(
        cef_types=["file path"], example_values=["locked_file"]
    )


def delete_clone(params: DeleteRepoParams, soar: SOARClient, asset: Asset):
    if not params.repo_url and not asset.repo_name and not asset.repo_uri:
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
        if config.repo_uri:
            authenticated_remote(config)
        repo_dir = repository_path(config)
        if not repo_dir.is_dir():
            raise ActionFailure(f"{config.repo_name} could not be found")
        if not (repo_dir / ".git").is_dir():
            raise ActionFailure(
                f"{config.repo_name} doesn't appear to be a git repository"
            )
        rmtree(repo_dir, ignore_errors=True)
        unable = (
            [
                ".",
                *sorted(
                    str(path.relative_to(repo_dir)) for path in repo_dir.glob("**/*")
                ),
            ]
            if repo_dir.exists()
            else []
        )
    except ActionFailure as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except ValueError as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    except OSError as exc:
        return ActionResult(
            status=False, message=f"Error: {exc}", param=params.model_dump()
        )
    except Exception as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())
    output = DeleteRepoOutput(repo_dir=str(repo_dir), unable_to_delete=unable)
    if unable:
        result = ActionResult(
            status=False,
            message="Repository could not be fully deleted. Check permissions before trying again.",
            param=params.model_dump(),
        )
        result.add_data(output.model_dump())
        return result
    soar.set_message("Successfully deleted repository")
    return output
