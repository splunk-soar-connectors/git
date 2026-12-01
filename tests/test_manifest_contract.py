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
"""Assertions against the legacy manifest and SDK-generated action metadata."""

import json
from pathlib import Path

from src.app import create_git_connector_app
from src.asset import Asset


LEGACY = Path(__file__).resolve().parents[2] / "git" / "git.json"


def action_metadata():
    app = create_git_connector_app()
    return {
        meta.identifier: meta.model_dump()
        for meta in app.actions_manager.get_actions_meta_list()
    }


def test_published_action_identity_flags_and_rendering():
    legacy = json.loads(LEGACY.read_text())
    metadata = action_metadata()
    legacy_ids = {action["identifier"] for action in legacy["actions"]}
    assert set(metadata) == (legacy_ids - {"test_asset_connectivity"}) | {
        "test_connectivity",
        "list_files",
        "get_file",
        "rename_file",
    }
    for action in legacy["actions"]:
        identifier = action["identifier"]
        current = metadata[
            "test_connectivity"
            if identifier == "test_asset_connectivity"
            else identifier
        ]
        assert current["action"] == action["action"], identifier
        assert current["read_only"] == action["read_only"], identifier
        if identifier not in {"on_poll", "test_asset_connectivity"}:
            # Native tables for the two previously custom actions are approved.
            assert current["render"]["type"] == "table", identifier


def test_asset_credentials_remain_password_fields():
    configuration = Asset.to_json_schema()
    assert configuration["password"]["data_type"] == "password"
    assert configuration["access_token"]["data_type"] == "password"
    assert set(configuration) == set(json.loads(LEGACY.read_text())["configuration"])


def test_poll_retains_legacy_repository_overrides():
    parameters = action_metadata()["on_poll"]["parameters"]
    assert "repo_url" in parameters
    assert parameters["branch"]["default"] == "main"


def test_ordinary_action_parameters_preserve_defaults_and_requiredness():
    metadata = action_metadata()
    for action in json.loads(LEGACY.read_text())["actions"]:
        if action["identifier"] == "test_asset_connectivity":
            continue
        current = metadata[action["identifier"]]["parameters"]
        assert set(current) == set(action["parameters"]), action["identifier"]
        for key, parameter in action["parameters"].items():
            generated = current[key]
            assert generated["data_type"] == parameter["data_type"], (
                action["identifier"],
                key,
            )
            assert generated.get("required", False) == parameter.get(
                "required", False
            ), (action["identifier"], key)
            assert generated.get("default") == parameter.get("default"), (
                action["identifier"],
                key,
            )


def test_native_table_columns_match_app_tests_declaration():
    # Compare generated metadata with the real widget cases, without live fixtures.
    import runpy

    cases_path = (
        Path(__file__).resolve().parents[3] / "app-tests/suite/apps/git/actions.py"
    )
    cases = runpy.run_path(str(cases_path))["PLAYBOOK_ACTION_LIST"]
    metadata = action_metadata()
    identifiers = {
        "git_commit_1": "git_commit",
        "git_commit_2": "git_commit",
        "delete_repo": "delete_clone",
    }
    for case in cases:
        if "widget" not in case:
            continue
        name = case["function_name"]
        action = metadata[identifiers.get(name, name)]
        columns = sorted(
            (field for field in action["output"] if "column_name" in field),
            key=lambda field: field["column_order"],
        )
        assert [field["column_name"].upper() for field in columns] == case["widget"][
            "columns"
        ], name


def test_new_file_actions_match_reviewed_contract():
    contract = json.loads(
        Path(__file__).with_name("file_actions_contract.json").read_text()
    )
    metadata = action_metadata()
    for action in contract:
        current = metadata[action["identifier"]]
        assert current["action"] == action["action"]
        assert current["read_only"] == action["read_only"]
        assert current["type"] == action["type"]
        assert current["render"]["type"] == "table"
        assert set(current["parameters"]) == set(action["parameters"])
        for key, expected in action["parameters"].items():
            actual = current["parameters"][key]
            for field in ("data_type", "default", "value_list"):
                assert actual.get(field) == expected.get(field), (
                    action["identifier"],
                    key,
                    field,
                )
            assert actual.get("required", False) == expected.get("required", False)
        actual_outputs = {field["data_path"]: field for field in current["output"]}
        for expected in action["output"]:
            path = expected["data_path"]
            if path.startswith(("action_result.data.", "action_result.summary.")):
                assert path in actual_outputs, (action["identifier"], path)
                assert actual_outputs[path]["data_type"] == expected["data_type"]
