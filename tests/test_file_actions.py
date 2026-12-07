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
"""Real Git working-tree checks for list/get/rename; vault evidence belongs to app-tests."""

from pathlib import Path
import subprocess
import sys
from time import monotonic

import git
import pytest
from soar_sdk.action_results import ActionResult

from src.actions.get_file import GetFileParams, get_file
from src.actions.list_files import ListFilesParams, list_files
from src.actions.rename_file import RenameFileParams, rename_file


def test_literal_whitespace_names_are_distinct_and_rename_is_staged(checkout, soar):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    (root / "file.txt").write_text("plain")
    (root / " file.txt ").write_text("whitespace")
    repo.index.add(["file.txt", " file.txt "])
    repo.index.commit("two distinct files")
    assert (
        get_file(GetFileParams(file_path=" file.txt "), soar, asset).contents
        == "whitespace"
    )
    result = rename_file(
        RenameFileParams(
            old_file_path=" file.txt ", new_file_path=" dir / renamed.txt "
        ),
        soar,
        asset,
    )
    assert result.old_file_path == " file.txt "
    assert (root / "file.txt").read_text() == "plain"
    assert not (root / " file.txt ").exists()
    assert (root / " dir / renamed.txt ").read_text() == "whitespace"
    changes = list(repo.head.commit.diff(git.INDEX))
    assert any(
        change.change_type == "R"
        and change.a_path == " file.txt "
        and change.b_path == " dir / renamed.txt "
        for change in changes
    )
    assert (
        get_file(GetFileParams(file_path=" dir / renamed.txt "), soar, asset).contents
        == "whitespace"
    )
    result = get_file(GetFileParams(file_path=" file.txt "), soar, asset)
    assert isinstance(result, ActionResult)
    assert result.get_status() is False
    assert "does not exist" in result.get_message()


def test_listing_reports_semantic_fields_and_filters(checkout, soar, tmp_path):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    (root / "nested").mkdir()
    (root / "nested" / "name.txt").write_bytes(b"123")
    (root / "broken").symlink_to(root / "missing")
    (root / "outside").symlink_to(tmp_path)
    (root / "metadata-alias").symlink_to(root / ".git")
    result = list_files(ListFilesParams(recursive=True), soar, asset)
    rows = {row.path: row for row in result.files}
    assert rows["tracked.txt"].tracked is True
    assert rows["nested/name.txt"].size_bytes == 3
    assert rows["nested/name.txt"].tracked is False
    assert rows["nested"].type == "directory"
    assert rows["broken"].type == "broken_symlink"
    assert not any(
        ".git" in Path(name).parts or name.startswith(("outside", "metadata-alias"))
        for name in rows
    )
    result = list_files(
        ListFilesParams(
            file_path="nested", name_regex=r"^name\.txt$", filter_type="files"
        ),
        soar,
        asset,
    )
    assert [row.path for row in result.files] == ["nested/name.txt"]
    assert (
        list_files(ListFilesParams(filter_type="directories"), soar, asset)
        .files[0]
        .path
        == "nested"
    )


@pytest.mark.parametrize("pattern", ["[", "a" * 201])
def test_invalid_regex_fails(checkout, soar, pattern):
    _, asset = checkout
    result = list_files(ListFilesParams(name_regex=pattern), soar, asset)
    assert isinstance(result, ActionResult)
    assert result.get_status() is False


def test_pathological_regex_is_bounded(checkout, soar):
    repo, asset = checkout
    Path(repo.working_tree_dir, "a" * 100 + "!").touch()
    started = monotonic()
    result = list_files(ListFilesParams(name_regex=r"^(a|aa)+$"), soar, asset)
    assert isinstance(result, ActionResult)
    assert result.get_status() is False
    assert "matching budget" in result.get_message()
    assert monotonic() - started < 3


@pytest.mark.parametrize(
    "name", ["../outside", ".git/config", "metadata/config", "/etc/passwd"]
)
def test_new_actions_reject_escapes_and_metadata(checkout, soar, name):
    repo, asset = checkout
    Path(repo.working_tree_dir, "metadata").symlink_to(
        Path(repo.working_tree_dir, ".git")
    )
    result = get_file(GetFileParams(file_path=name), soar, asset)
    assert isinstance(result, ActionResult)
    assert result.get_status() is False
    result = list_files(ListFilesParams(file_path=name), soar, asset)
    assert isinstance(result, ActionResult)
    assert result.get_status() is False
    result = rename_file(
        RenameFileParams(old_file_path="tracked.txt", new_file_path=name),
        soar,
        asset,
    )
    assert isinstance(result, ActionResult)
    assert result.get_status() is False
    assert Path(repo.working_tree_dir, "tracked.txt").read_text() == "initial\n"


def test_text_decoding_and_empty_inline_file(checkout, soar):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    (root / "bom.txt").write_bytes(b"\xef\xbb\xbfhello\n")
    (root / "empty.txt").touch()
    result = get_file(GetFileParams(file_path="bom.txt"), soar, asset)
    assert result.contents == "hello\n"
    assert result.is_binary is False
    assert result.vault_id is None
    assert get_file(GetFileParams(file_path="empty.txt"), soar, asset).contents == ""


def test_rename_rejects_missing_untracked_and_existing_destination(checkout, soar):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    (root / "untracked").write_text("untracked")
    for source, target in [
        ("absent", "new"),
        ("untracked", "new"),
        ("tracked.txt", "untracked"),
    ]:
        result = rename_file(
            RenameFileParams(old_file_path=source, new_file_path=target),
            soar,
            asset,
        )
        assert isinstance(result, ActionResult)
        assert result.get_status() is False
    assert (root / "tracked.txt").exists()


def test_transport_guard_separators_preserve_literal_whitespace(checkout, soar):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    (root / " file.txt ").write_text("literal name")
    repo.index.add([" file.txt "])
    repo.index.commit("whitespace fixture")
    # This guarded value survives SOAR BaseConnector's inherited string trim.
    source = "./ file.txt /"
    assert source.strip() == source
    result = get_file(GetFileParams(file_path=source), soar, asset)
    assert result.contents == "literal name"
    assert result.file_path == " file.txt "
    destination = "./ renamed.txt /"
    result = rename_file(
        RenameFileParams(old_file_path=source, new_file_path=destination), soar, asset
    )
    assert result.old_file_path == " file.txt "
    assert result.new_file_path == " renamed.txt "
    assert (root / " renamed.txt ").read_text() == "literal name"
    assert not (root / " file.txt ").exists()


def test_untracked_rename_does_not_create_destination_parents(checkout, soar):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    (root / "untracked.txt").write_text("keep")
    result = rename_file(
        RenameFileParams(
            old_file_path="untracked.txt", new_file_path="new/nested/moved.txt"
        ),
        soar,
        asset,
    )
    assert result.get_status() is False
    assert not (root / "new").exists()
    assert (root / "untracked.txt").read_text() == "keep"


def test_recursive_listing_prunes_metadata_before_scanning(checkout, soar):
    repo, _asset = checkout
    root = Path(repo.working_tree_dir)
    hidden = root / ".git" / "must-not-traverse" / "nested"
    hidden.mkdir(parents=True)
    (hidden / "file").write_text("metadata")
    # Audit hooks cannot be removed, so observe the real traversal in a child.
    program = """
import json, sys
from pathlib import Path
from soar_sdk.app_client import AppClient
from src.actions.list_files import ListFilesParams, list_files
from src.asset import Asset
scans=[]
def observe(event, args):
    if event == 'os.scandir': scans.append(str(args[0]))
sys.addaudithook(observe)
client=AppClient()
try:
    result=list_files(ListFilesParams(recursive=True), client, Asset(repo_name='checkout'))
    assert all('.git' not in Path(path).parts for path in scans), scans
    assert 'tracked.txt' in [item.path for item in result.files]
finally:
    client.client.close()
"""
    subprocess.run(
        [sys.executable, "-c", program], check=True, capture_output=True, text=True
    )


def test_untracked_glob_name_cannot_match_a_tracked_file_during_rename(checkout, soar):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    (root / "file1.txt").write_text("tracked")
    (root / "file[1].txt").write_text("untracked")
    repo.index.add(["file1.txt"])
    result = rename_file(
        RenameFileParams(
            old_file_path="file[1].txt", new_file_path="new/dir/destination.txt"
        ),
        soar,
        asset,
    )
    assert result.get_status() is False
    assert not (root / "new").exists()
    assert (root / "file[1].txt").read_text() == "untracked"
