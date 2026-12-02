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
from soar_sdk.exceptions import ActionFailure

from .asset import Asset
from .git_support import authenticated_remote, build_git_config


def run_test_connectivity(soar: SOARClient, asset: Asset) -> None:
    config = build_git_config(
        repo_uri=asset.repo_uri,
        repo_name=asset.repo_name,
        branch_name=asset.branch_name,
        username=asset.username,
        password=asset.password,
        access_token=asset.access_token,
        asset_id=soar.get_asset_id(),
    )
    soar.set_message("Querying to verify the repo URI")
    try:
        remote = authenticated_remote(config)
        refs_text = git.cmd.Git().ls_remote(remote)
    except Exception as exc:
        if not config.repo_uri:
            soar.set_message(
                "You haven't added a repo URI to test connectivity to.  Only 'clone repo' with a provided repo URL will work!"
            )
        else:
            soar.set_message("Error while calling configured URI")
        if config.ssh:
            soar.set_message("Do you still need to run the configure_ssh action?")
        raise ActionFailure("Connectivity test failed") from exc

    remote_refs = [
        line.split("\t", 1)[1] for line in refs_text.splitlines() if "\t" in line
    ]
    if not any(config.branch_name == ref.split("/")[-1] for ref in remote_refs):
        soar.set_message("Invalid branch name")
        raise ActionFailure("Connectivity test failed")
    soar.set_message("Connectivity test succeeded")
