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
"""Recovery checks using real index locks, rejected pushes and filesystem errors."""

import os
import stat
from pathlib import Path

import git
import pytest
from Cryptodome.PublicKey import RSA
from soar_sdk.action_results import ActionResult

from src.actions.add_file import AddFileParams, add_file
from src.actions.clone_repo import CloneRepoParams, clone_repo
from src.actions.commit import GitCommitParams, git_commit
from src.actions.delete_clone import DeleteRepoParams
from src.actions.delete_file import DeleteFileParams, delete_file
from src.actions.push import GitPushParams, git_push
from src.actions.ssh import ConfigureSshParams, configure_ssh
from src.actions.update_file import UpdateFileParams, update_file
from src.app import create_git_connector_app
from src.asset import Asset
from src.state import file_change


@pytest.mark.parametrize(
    "operation", ["add", "update", "delete", "delete_symlink", "update_symlink"]
)
def test_index_lock_restores_worktree_and_preserves_index(checkout, soar, operation):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    (root / "other.txt").write_text("unrelated staged contents")
    repo.index.add(["other.txt"])
    target = root / "tracked.txt"
    if operation.endswith("symlink"):
        (root / "link").symlink_to("tracked.txt")
        repo.index.add(["link"])
    # Preserve the current working copy, not merely the committed/indexed bytes.
    original = b"uncommitted original\0bytes"
    target.write_bytes(original)
    target.chmod(0o751)
    index = Path(repo.git_dir) / "index"
    before_index = index.read_bytes()
    lock = Path(repo.git_dir) / "index.lock"
    lock.write_text("held by another Git operation")
    try:
        if operation == "add":
            result = add_file(
                AddFileParams(file_path="new.txt", contents="new"), soar, asset
            )
            assert not (root / "new.txt").exists()
        elif operation.startswith("update"):
            name = "link" if operation.endswith("symlink") else "tracked.txt"
            result = update_file(
                UpdateFileParams(file_path=name, contents="replacement"), soar, asset
            )
        else:
            name = "link" if operation.endswith("symlink") else "tracked.txt"
            result = delete_file(DeleteFileParams(file_path=name), soar, asset)
        assert isinstance(result, ActionResult)
        assert result.get_status() is False
        assert target.read_bytes() == original
        assert stat.S_IMODE(target.stat().st_mode) == 0o751
        assert index.read_bytes() == before_index
        assert lock.read_text() == "held by another Git operation"
        if operation.endswith("symlink"):
            assert (root / "link").is_symlink()
            assert (root / "link").readlink() == Path("tracked.txt")
        assert not list(Path(repo.git_dir).glob(".git-recovery-*"))
    finally:
        lock.unlink()
    # A normal retry succeeds once the actual staging blocker is removed.
    if operation == "add":
        retried = add_file(
            AddFileParams(file_path="new.txt", contents="new"), soar, asset
        )
        assert retried.file_path == "new.txt"
    elif operation.startswith("update"):
        retried = update_file(
            UpdateFileParams(file_path=name, contents="replacement"), soar, asset
        )
        assert retried.file_path == name
    else:
        retried = delete_file(DeleteFileParams(file_path=name), soar, asset)
        assert retried.file_path == name


def test_recovery_keeps_an_observed_concurrent_write_and_original_backup(checkout):
    repo, _ = checkout
    target = Path(repo.working_tree_dir, "tracked.txt")
    original = target.read_bytes()
    lock = Path(repo.git_dir, "index.lock")
    lock.touch()
    try:
        with pytest.raises(OSError, match="Recovery files retained"):  # noqa: PT012, SIM117 - exercise mutation and rollback together
            with file_change(target, b"our change", recovery_dir=Path(repo.git_dir)):
                target.write_bytes(b"another writer")
                repo.index.add(["tracked.txt"])
        assert target.read_bytes() == b"another writer"
        backups = list(Path(repo.git_dir).glob(".git-recovery-*/original"))
        assert len(backups) == 1
        assert backups[0].read_bytes() == original
    finally:
        lock.unlink()


def test_delete_untracked_file_failure_restores_it(checkout, soar):
    repo, asset = checkout
    target = Path(repo.working_tree_dir, "untracked.txt")
    target.write_bytes(b"keep this untracked file")
    result = delete_file(DeleteFileParams(file_path=target.name), soar, asset)
    assert result.get_status() is False
    assert target.read_bytes() == b"keep this untracked file"


def test_add_rejects_a_preexisting_broken_symlink(checkout, soar):
    repo, asset = checkout
    link = Path(repo.working_tree_dir, "link")
    link.symlink_to("not-created")
    result = add_file(AddFileParams(file_path="link", contents="new"), soar, asset)
    assert result.get_status() is False
    assert link.is_symlink()
    assert not Path(repo.working_tree_dir, "not-created").exists()


@pytest.fixture
def existing_keys(state_root, soar):
    directory = state_root / f".ssh-{soar.get_asset_id()}"
    directory.mkdir()
    key = RSA.generate(2048)
    private = key.export_key("PEM")
    public = key.publickey().export_key("OpenSSH")
    (directory / "id_rsa").write_bytes(private)
    (directory / "id_rsa").chmod(0o600)
    (directory / "id_rsa.pub").write_bytes(public)
    return directory, private, public


def test_failed_key_replacement_restores_the_complete_old_pair(existing_keys, soar):
    directory, private, public = existing_keys
    # A real directory in the third destination slot forces replacement failure
    # after private/public replacement; it works even when tests run as root.
    (directory / "id_rsa.pub_vault").mkdir()
    result = configure_ssh(ConfigureSshParams(force_new=True), soar, Asset())
    assert result.get_status() is False
    assert (directory / "id_rsa").read_bytes() == private
    assert (directory / "id_rsa.pub").read_bytes() == public
    assert stat.S_IMODE((directory / "id_rsa").stat().st_mode) == 0o600
    assert (directory / "id_rsa.pub_vault").is_dir()
    assert not list(directory.glob(".git-recovery-*"))


def test_rotated_key_pair_is_complete_when_vault_upload_fails(existing_keys, soar):
    directory, private, public = existing_keys
    # The real SDK CLI rejects paths outside its vault directory before network IO.
    soar.client.headers["X-CSRFToken"] = "local-test-no-network"
    result = configure_ssh(ConfigureSshParams(force_new=True), soar, Asset())
    assert result.get_status() is False
    assert "Error adding file to vault" in result.get_message()
    assert (directory / "id_rsa").read_bytes() != private
    assert (directory / "id_rsa.pub").read_bytes() != public
    replacement = RSA.import_key((directory / "id_rsa").read_bytes())
    expected = replacement.publickey().export_key("OpenSSH")
    assert (directory / "id_rsa.pub").read_bytes() == expected
    assert (directory / "id_rsa.pub_vault").read_bytes() == expected
    assert result.get_summary() == {"rsa_pub_key": expected.decode()}
    assert result.get_data() == []
    assert not list(directory.glob(".git-recovery-*"))


@pytest.mark.parametrize("push", [False, True])
def test_commit_reports_created_sha_and_recovers_from_rejected_push(
    state_root, local_remote, soar, push
):
    remote, _ = local_remote
    initial = remote.commit("main").hexsha
    asset = Asset(
        repo_uri=Path(remote.git_dir).as_uri(),
        repo_name="commit-recovery",
        branch_name="main",
    )
    clone_repo(CloneRepoParams(branch="main"), soar, asset)
    add_file(
        AddFileParams(file_path="new.txt", contents="keep committed data"), soar, asset
    )
    hook = Path(remote.git_dir, "hooks", "pre-receive")
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    app = create_git_connector_app()
    try:
        params = GitCommitParams(message="recoverable commit", push=push)
        handler = app.actions_manager.get_action("git_commit")
        assert handler(params, soar=soar, asset=asset) is not push
        result = app.actions_manager.get_action_results()[-1]
        checkout = git.Repo(state_root / "commit-recovery")
        created = checkout.head.commit.hexsha
        assert created != initial
        assert remote.commit("main").hexsha == initial
        assert result.get_data()[0]["commit_sha"] == created
        assert result.get_data()[0]["commit_message"] == params.message
        assert result.get_param() == params.model_dump()
        if push:
            assert created in result.get_message()
            assert "retry Git Push" in result.get_message()
        hook.unlink()
        git_push(GitPushParams(), soar, asset)
        assert remote.commit("main").hexsha == created
    finally:
        app.soar_client.client.close()


@pytest.mark.parametrize("leftovers", [False, True])
def test_delete_repo_reports_failure_for_surviving_root(
    checkout, soar, state_root, leftovers
):
    if os.geteuid() == 0:
        pytest.skip(
            "Root bypasses the filesystem permission boundary used by this test"
        )
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    protected = root / "protected"
    if leftovers:
        protected.mkdir()
        (protected / "keep.txt").write_text("undeletable")
        protected.chmod(0o500)
    else:
        state_root.chmod(0o500)
    app = create_git_connector_app()
    try:
        handler = app.actions_manager.get_action("delete_clone")
        assert handler(DeleteRepoParams(), soar=soar, asset=asset) is False
        result = app.actions_manager.get_action_results()[-1]
        assert root.exists()
        assert result.get_status() is False
        assert result.get_data()[0]["unable_to_delete"][0] == "."
        if leftovers:
            assert "protected/keep.txt" in result.get_data()[0]["unable_to_delete"]
        else:
            assert list(root.iterdir()) == []
    finally:
        state_root.chmod(0o700)
        if protected.exists():
            protected.chmod(0o700)
        app.soar_client.client.close()


def test_restore_permission_failure_retains_original_and_reports_recovery(checkout):
    if os.geteuid() == 0:
        pytest.skip("Root bypasses the permission boundary used by this test")
    repo, _ = checkout
    root = Path(repo.working_tree_dir)
    target = root / "tracked.txt"
    original = target.read_bytes()
    lock = Path(repo.git_dir, "index.lock")
    lock.touch()
    try:
        with pytest.raises(OSError, match="Recovery files retained"):  # noqa: PT012, SIM117 - exercise mutation and rollback together
            with file_change(target, b"replacement", recovery_dir=Path(repo.git_dir)):
                root.chmod(0o500)
                repo.index.add(["tracked.txt"])
        assert target.read_bytes() == b"replacement"
        backups = list(Path(repo.git_dir).glob(".git-recovery-*/original"))
        assert len(backups) == 1
        assert backups[0].read_bytes() == original
    finally:
        root.chmod(0o755)
        lock.unlink()


@pytest.mark.parametrize(
    "diagnostic,expected",
    [
        (
            "You may want to first integrate the remote changes",
            "Latest changes are not available in local repo. You may want to do a git pull first before pushing again.",
        ),
        ("Invalid username or password", "Authentication failed"),
        (
            "repository policy rejected the update",
            "Error while pushing the repository to remote server:",
        ),
    ],
)
def test_commit_and_push_share_diagnostics_and_keep_recovery_results(
    state_root, local_remote, soar, diagnostic, expected
):
    remote, _ = local_remote
    original = remote.commit("main").hexsha
    asset = Asset(
        repo_uri=Path(remote.git_dir).as_uri(),
        repo_name="push-diagnostics",
        branch_name="main",
    )
    clone_repo(CloneRepoParams(branch="main"), soar, asset)
    add_file(AddFileParams(file_path="first.txt", contents="first"), soar, asset)
    git_commit(GitCommitParams(message="first local commit"), soar, asset)
    hook = Path(remote.git_dir, "hooks", "pre-receive")
    hook.write_text(f"#!/bin/sh\necho '{diagnostic}' >&2\nexit 1\n")
    hook.chmod(0o755)
    pushed = git_push(GitPushParams(), soar, asset)
    assert pushed.get_status() is False
    assert pushed.get_message().startswith("Action failure: " + expected)
    assert pushed.get_data() == []
    assert pushed.get_param() == GitPushParams().model_dump()
    add_file(AddFileParams(file_path="second.txt", contents="second"), soar, asset)
    params = GitCommitParams(message="second local commit", push=True)
    committed = git_commit(params, soar, asset)
    assert committed.get_status() is False
    assert expected in committed.get_message()
    assert "retry Git Push; do not repeat Git Commit" in committed.get_message()
    assert committed.get_param() == params.model_dump()
    repo = git.Repo(state_root / "push-diagnostics")
    assert committed.get_data()[0]["commit_sha"] == repo.head.commit.hexsha
    assert remote.commit("main").hexsha == original
