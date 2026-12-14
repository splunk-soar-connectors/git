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
from soar_sdk.app import App
from soar_sdk.action_results import ActionOutput

from .actions import register_actions
from .asset import Asset
from .polling import GitPollParams, on_poll
from .test_connectivity import run_test_connectivity


def create_git_connector_app() -> App:
    app = App(
        name="Git",
        app_type="devops",
        logo="logo_git.svg",
        logo_dark="logo_git_dark.svg",
        product_vendor="Generic",
        product_name="Git",
        publisher="Splunk",
        appid="ff116964-86f7-4e29-8763-4462ce0d39a7",
        fips_compliant=True,
        encrypt_cache_state=True,
        encrypt_ingest_state=True,
        asset_cls=Asset,
    )

    @app.test_connectivity()
    def test_connectivity(soar: SOARClient, asset: Asset) -> None:
        run_test_connectivity(soar, asset)

    # Git polling synchronizes repositories; it does not ingest SDK objects.
    app.register_action(
        on_poll,
        name="on poll",
        identifier="on_poll",
        description="Schedule regular cloning of a repository",
        verbose="For regular cloning of a specified repository.",
        action_type="ingest",
        read_only=False,
        params_class=GitPollParams,
        # SDK 8 requires output schema metadata for ActionResult handlers.
        output_class=ActionOutput,
    )
    return register_actions(app)


app = create_git_connector_app()

if __name__ == "__main__":
    app.cli()
