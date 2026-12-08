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
import contextlib

from Cryptodome.PublicKey import RSA
from soar_sdk.abstract import SOARClient
from soar_sdk.action_results import ActionOutput, ActionResult, OutputField
from soar_sdk.params import Param, Params

from ..asset import Asset
from ..state import app_state_dir, contained_path, file_change


class ConfigureSshParams(Params):
    force_new: bool | None = Param(description="Force create a new key pair")


class ConfigureSshSummary(ActionOutput):
    rsa_pub_key: str = OutputField(
        column_name="rsa_pub_key", example_values=["ssh-rsa <key>"]
    )


def configure_ssh(params: ConfigureSshParams, soar: SOARClient, asset: Asset):
    del asset
    key_dir = contained_path(app_state_dir(), f".ssh-{soar.get_asset_id()}")
    private_key = key_dir / "id_rsa"
    public_key = key_dir / "id_rsa.pub"
    force_new = str(params.force_new).lower() == "true"

    if private_key.is_file() and not force_new:
        action_result = ActionResult(
            status=False,
            message="RSA Key already exists",
            param={"force_new": params.force_new},
        )
        with contextlib.suppress(OSError, UnicodeError):
            summary = ConfigureSshSummary(rsa_pub_key=public_key.read_text())
            action_result.set_summary(summary.model_dump())
        return action_result

    try:
        key_dir.mkdir(parents=True, exist_ok=True)
        key = RSA.generate(2048)
        private = key.export_key("PEM")
        pub = key.publickey().export_key("OpenSSH")
        vault_copy = key_dir / "id_rsa.pub_vault"
        with contextlib.ExitStack() as replacements:
            replacements.enter_context(
                file_change(private_key, private, recovery_dir=key_dir, mode=0o700)
            )
            replacements.enter_context(
                file_change(public_key, pub, recovery_dir=key_dir)
            )
            replacements.enter_context(
                file_change(vault_copy, pub, recovery_dir=key_dir)
            )
    except Exception as exc:
        return ActionResult(status=False, message=str(exc), param=params.model_dump())

    public_text = pub.decode()
    summary = ConfigureSshSummary(rsa_pub_key=public_text)
    action_result = ActionResult(
        status=True,
        message=f"Rsa pub key: {public_text}",
        param=params.model_dump(),
    )
    action_result.set_summary(summary.model_dump())
    try:
        soar.vault.add_attachment(
            soar.get_executing_container_id(), str(vault_copy), "id_rsa.pub"
        )
    except Exception as exc:
        action_result.set_status(False, f"Error adding file to vault: {exc}")
    return action_result
