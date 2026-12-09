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
from soar_sdk.asset import AssetField, BaseAsset


class Asset(BaseAsset):
    repo_uri: str | None = AssetField(description="Repo URI")
    branch_name: str | None = AssetField(
        description="Branch Name (Default: master)", default="master"
    )
    username: str | None = AssetField(description="Username")
    password: str | None = AssetField(description="Password", sensitive=True)
    repo_name: str | None = AssetField(description="Repo Name")
    access_token: str | None = AssetField(
        description="Access token for the repository", sensitive=True
    )
