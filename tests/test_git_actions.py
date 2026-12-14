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
"""Exercise local actions against actual Git repositories; no SOAR service calls."""

from pathlib import Path

import git
import pytest
from soar_sdk.action_results import ActionResult
from soar_sdk.exceptions import ActionFailure
from soar_sdk.params import Params

from src.actions.add_file import AddFileParams, add_file
from src.actions.branch import GitCheckoutParams, git_checkout
from src.actions.clone_repo import CloneRepoParams, clone_repo
from src.actions.commit import GitCommitParams, git_commit
from src.actions.delete_clone import DeleteRepoParams, delete_clone
from src.actions.delete_file import DeleteFileParams, delete_file
from src.actions.list_repos import list_repos
from src.actions.pull import git_pull
from src.actions.push import GitPushParams, git_push
from src.actions.ssh import ConfigureSshParams, configure_ssh
from src.actions.status import git_status
from src.actions.update_file import UpdateFileParams, update_file
from src.app import create_git_connector_app
from src.asset import Asset
from src.state import contained_path, repo_file
from src.test_connectivity import run_test_connectivity


def test_file_lifecycle_stages_and_commits_changes(checkout, soar):
    repo, asset = checkout
    added = add_file(
        AddFileParams(file_path="nested/new.txt", contents="hello\\nworld"), soar, asset
    )
    path = Path(repo.working_tree_dir, "nested/new.txt")
    assert path.read_bytes() == b"hello\nworld"
    assert added.file_path == "nested/new.txt"
    assert ("nested/new.txt", 0) in repo.index.entries
    git_commit(GitCommitParams(message="add file"), soar, asset)
    assert repo.head.commit.message.rstrip("\n") == "add file"
    assert not repo.is_dirty()
    update_file(
        UpdateFileParams(file_path="nested/new.txt", contents="updated"), soar, asset
    )
    assert path.read_text() == "updated"
    git_commit(GitCommitParams(message="update file"), soar, asset)
    delete_file(DeleteFileParams(file_path="nested/new.txt"), soar, asset)
    assert not path.exists()
    git_commit(GitCommitParams(message="delete file"), soar, asset)
    assert not repo.is_dirty()


def test_duplicate_add_and_missing_update_fail(checkout, soar):
    _, asset = checkout
    result = add_file(
        AddFileParams(file_path="tracked.txt", contents="overwrite"), soar, asset
    )
    assert isinstance(result, ActionResult)
    assert result.get_status() is False
    assert "already exists" in result.get_message()
    result = update_file(
        UpdateFileParams(file_path="missing.txt", contents="new"), soar, asset
    )
    assert isinstance(result, ActionResult)
    assert result.get_status() is False
    assert "not present" in result.get_message()


def test_checkout_creates_and_reuses_branch(checkout, soar):
    repo, asset = checkout
    created = git_checkout(GitCheckoutParams(branch_name="feature"), soar, asset)
    assert created.branch_name == "feature"
    git_checkout(GitCheckoutParams(branch_name="main"), soar, asset)
    assert repo.active_branch.name == "main"


def test_clean_status_serializes_sparse_categories(checkout, soar):
    repo, asset = checkout
    output = git_status(Params(), soar, asset).model_dump(exclude_none=True)
    assert soar.get_message() == "Status: success"
    assert output["output"] == repo.git.status()
    assert output["staged"] == {} or all(
        not value for value in output["staged"].values()
    )
    assert output["unstaged"] == {} or all(
        not value for value in output["unstaged"].values()
    )
    assert output["untracked_files"] == []


def test_status_preserves_merge_conflict_paths(checkout, soar):
    repo, asset = checkout
    target = Path(repo.working_tree_dir, "tracked.txt")
    repo.git.checkout("-b", "conflicting")
    target.write_text("feature content\n")
    repo.index.add(["tracked.txt"])
    repo.index.commit("feature edit")
    repo.git.checkout("main")
    target.write_text("main content\n")
    repo.index.add(["tracked.txt"])
    repo.index.commit("main edit")
    with pytest.raises(git.GitCommandError):
        repo.git.merge("conflicting")
    result = git_status(Params(), soar, asset).model_dump(
        by_alias=True, exclude_none=True
    )
    assert result["staged"]["U"] == ["tracked.txt"]
    assert result["unstaged"]["U"] == ["tracked.txt"]


def test_ssh_existing_key_returns_legacy_failure_summary(state_root, soar):
    key_dir = state_root / f".ssh-{soar.get_asset_id()}"
    key_dir.mkdir()
    (key_dir / "id_rsa").write_text("local test key already present")
    public_key = b"ssh-rsa local-test-public-key"
    (key_dir / "id_rsa.pub").write_bytes(public_key)
    result = configure_ssh(ConfigureSshParams(force_new=False), soar, Asset())
    assert result.get_status() is False
    assert result.get_message() == "RSA Key already exists"
    assert result.get_summary()["rsa_pub_key"] == public_key.decode()
    assert result.get_data() == []

    app = create_git_connector_app()
    try:
        handler = app.actions_manager.get_action("configure_ssh")
        assert handler(ConfigureSshParams(force_new=False), asset=Asset()) is False
        stored = app.actions_manager.get_action_results()[-1]
        assert stored.get_summary() == {"rsa_pub_key": public_key.decode()}
        assert stored.get_data() == []
    finally:
        app.soar_client.client.close()


def test_status_keeps_unstaged_deletion_and_full_filename(checkout, soar):
    repo, asset = checkout
    Path(repo.working_tree_dir, "tracked.txt").unlink()
    output = git_status(Params(), soar, asset).model_dump(exclude_none=True)
    assert output["unstaged"]["deleted"] == ["tracked.txt"]
    assert "tracked.txt" in output["output"]


def test_status_keeps_staged_and_untracked_files(checkout, soar):
    repo, asset = checkout
    add_file(AddFileParams(file_path="staged.txt", contents="staged"), soar, asset)
    Path(repo.working_tree_dir, "untracked.txt").write_text("untracked")
    result = git_status(Params(), soar, asset)
    assert result.staged.new_file == ["staged.txt"]
    assert result.untracked_files == ["untracked.txt"]


def test_list_repos_and_delete_clone(checkout, soar):
    repo, asset = checkout
    listing = list_repos(Params(), soar, asset)
    assert listing.repos == ["checkout"]
    assert listing.repo_dirs == [str(Path(repo.working_tree_dir).resolve())]
    output = delete_clone(DeleteRepoParams(), soar, asset)
    assert output.unable_to_delete == []
    assert not Path(repo.working_tree_dir).exists()


@pytest.mark.parametrize("name", ["..", "../outside", "/tmp/outside", ""])
def test_repository_names_cannot_escape_state_root(state_root, name):
    with pytest.raises(ValueError, match="Repo"):
        contained_path(state_root, name)


def test_file_and_symlink_cannot_escape_checkout(checkout, state_root, tmp_path):
    repo, _ = checkout
    outside = tmp_path / "outside"
    outside.mkdir()
    Path(repo.working_tree_dir, "escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="Path outside git repository"):
        repo_file(state_root, "checkout", "../../outside.txt")
    with pytest.raises(ValueError, match="Path outside git repository"):
        repo_file(state_root, "checkout", "escape/outside.txt")


def test_clone_connectivity_push_and_pull_use_local_bare_remote(
    state_root, local_remote, soar
):
    remote, seed = local_remote
    asset = Asset(repo_uri=Path(remote.git_dir).as_uri(), branch_name="main")
    run_test_connectivity(soar, asset)
    result = clone_repo(CloneRepoParams(branch="main"), soar, asset)
    repo = git.Repo(result.repo_dir)
    assert Path(result.repo_dir, "seed.txt").read_text() == "seed\n"
    add_file(AddFileParams(file_path="from-clone.txt", contents="local"), soar, asset)
    git_commit(GitCommitParams(message="local clone commit"), soar, asset)
    git_push(GitPushParams(), soar, asset)
    assert remote.commit("main").hexsha == repo.head.commit.hexsha
    seed.git.pull("origin", "main")
    Path(seed.working_tree_dir, "from-seed.txt").write_text("upstream")
    seed.index.add(["from-seed.txt"])
    seed.index.commit("upstream commit")
    seed.git.push("origin", "main")
    pulled = git_pull(Params(), soar, asset)
    assert pulled.branch_name == "main"
    assert Path(result.repo_dir, "from-seed.txt").read_text() == "upstream"


def test_delete_symlink_removes_link_and_index_entry_but_not_target(checkout, soar):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    (root / "link.txt").symlink_to("tracked.txt")
    repo.index.add(["link.txt"])
    repo.index.commit("track symlink")
    result = delete_file(DeleteFileParams(file_path="link.txt"), soar, asset)
    assert result.file_path == "link.txt"
    assert not (root / "link.txt").is_symlink()
    assert (root / "tracked.txt").read_text() == "initial\n"
    assert ("link.txt", 0) not in repo.index.entries
    assert ("tracked.txt", 0) in repo.index.entries


def test_delete_symlink_rejects_external_target(checkout, soar, tmp_path):
    repo, asset = checkout
    outside = tmp_path / "outside.txt"
    outside.write_text("keep")
    link = Path(repo.working_tree_dir, "outside-link")
    link.symlink_to(outside)
    result = delete_file(DeleteFileParams(file_path="outside-link"), soar, asset)
    assert result.get_status() is False
    assert "Path outside git repository" in result.get_message()
    assert outside.read_text() == "keep"
    assert link.is_symlink()


@pytest.mark.parametrize(
    "identifier, parameters",
    [
        ("add_file", {"file_path": "tracked.txt", "contents": "submitted"}),
        ("update_file", {"file_path": "missing", "contents": "submitted"}),
        ("delete_file", {"file_path": "missing"}),
        ("get_file", {"file_path": "missing"}),
        ("rename_file", {"old_file_path": "missing", "new_file_path": "new"}),
        ("list_files", {"file_path": "missing"}),
        ("clone_repo", {"repo_url": "", "branch": "main"}),
        ("git_checkout", {"branch_name": "invalid branch"}),
        ("git_commit", {"message": "no changes"}),
        ("git_push", {"set_upstream": True}),
        ("git_pull", {}),
        ("delete_clone", {"repo_url": "invalid://remote", "branch": "missing"}),
    ],
)
def test_registered_action_failures_retain_parameters(
    checkout, soar, identifier, parameters
):
    _, asset = checkout
    app = create_git_connector_app()
    try:
        handler = app.actions_manager.get_action(identifier)
        if identifier == "delete_clone":
            asset = asset.model_copy(update={"repo_name": "missing-checkout"})
        params = handler.params_class(**parameters)
        assert handler(params, soar=soar, asset=asset) is False
        result = app.actions_manager.get_action_results()[-1]
        assert result.get_param() == params.model_dump()
        assert result.get_data() == []
    finally:
        app.soar_client.client.close()


def test_registered_status_serializes_only_populated_categories(checkout, soar):
    repo, asset = checkout
    app = create_git_connector_app()
    try:
        handler = app.actions_manager.get_action("git_status")
        assert handler(Params(), soar=soar, asset=asset)
        clean = app.actions_manager.get_action_results()[-1].get_data()[0]
        assert clean["staged"] == {}
        assert clean["unstaged"] == {}
        (Path(repo.working_tree_dir) / "tracked.txt").write_text("changed")
        add_file(AddFileParams(file_path="new.txt", contents="new"), soar, asset)
        assert handler(Params(), soar=soar, asset=asset)
        modified = app.actions_manager.get_action_results()[-1].get_data()[0]
        assert modified["staged"] == {"new_file": ["new.txt"]}
        assert modified["unstaged"] == {"modified": ["tracked.txt"]}
    finally:
        app.soar_client.client.close()


def test_registered_connectivity_failure_retains_actionable_diagnostic(soar):
    app = create_git_connector_app()
    try:
        handler = app.actions_manager.get_action("test_connectivity")
        # The real SDK injects the default empty asset for this local invocation.
        assert handler(soar=soar) is False
        assert (
            "You haven't added a repo URI"
            in app.actions_manager.get_action_results()[-1].get_message()
        )
    finally:
        app.soar_client.client.close()


def test_ssh_failed_vault_upload_keeps_saved_public_key_summary(state_root, soar):
    # The SDK's real authenticated CLI implementation rejects this non-vault
    # local path before making a network call. This exercises its actual failure
    # boundary, not a substituted vault implementation or live upload.
    soar.client.headers["X-CSRFToken"] = "local-test-no-network"
    app = create_git_connector_app()
    try:
        params = ConfigureSshParams(force_new=False)
        handler = app.actions_manager.get_action("configure_ssh")
        assert handler(params, soar=soar, asset=Asset()) is False
        result = app.actions_manager.get_action_results()[-1]
        public_key = state_root / f".ssh-{soar.get_asset_id()}" / "id_rsa.pub"
        assert public_key.is_file()
        assert result.get_summary() == {"rsa_pub_key": public_key.read_text()}
        assert result.get_param() == params.model_dump()
        assert result.get_data() == []
        assert "Error adding file to vault" in result.get_message()
    finally:
        app.soar_client.client.close()


def test_list_repos_keeps_names_and_directories_paired(state_root, soar):
    for name in ["z-last", "a-first", "m-middle"]:
        git.Repo.init(state_root / name)
    result = list_repos(Params(), soar, Asset())
    assert result.repos == ["a-first", "m-middle", "z-last"]
    assert [Path(path).name for path in result.repo_dirs] == result.repos


@pytest.mark.parametrize(
    "branch,valid", [("feature/topic", True), ("tag-only", False), ("topic", False)]
)
def test_connectivity_matches_exact_branch_ref(local_remote, soar, branch, valid):
    remote, seed = local_remote
    seed.git.push("origin", "main:refs/heads/feature/topic")
    seed.git.push("origin", "main:refs/tags/tag-only")
    asset = Asset(repo_uri=Path(remote.git_dir).as_uri(), branch_name=branch)
    if valid:
        run_test_connectivity(soar, asset)
        assert soar.get_message() == "Connectivity test succeeded"
    else:
        with pytest.raises(ActionFailure, match="Invalid branch name"):
            run_test_connectivity(soar, asset)


@pytest.mark.parametrize(
    "authenticated,asset_destination",
    [
        (False, "matching"),
        (True, "matching"),
        (True, "absent"),
        (False, "different"),
        (True, "different"),
    ],
)
def test_pull_uses_current_http_credentials_and_tracking_branch(
    state_root, local_remote, soar, monkeypatch, authenticated, asset_destination
):
    import base64
    import os
    import subprocess
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file:http")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    remote, seed = local_remote
    seed.git.push("origin", "main:refs/heads/feature/topic")
    repo = git.Repo.clone_from(
        remote.git_dir, state_root / "http-checkout", branch="feature/topic"
    )
    # The asset URL may identify the checkout's original source while the
    # active branch tracks a different remote. Advance only the tracked source.
    git.Repo.clone_from(
        remote.git_dir, Path(remote.git_dir).parent / "decoy.git", bare=True
    )
    seed.git.checkout("feature/topic")
    Path(seed.working_tree_dir, "fresh.txt").write_text(
        "fetched with current transport"
    )
    seed.index.add(["fresh.txt"])
    seed.index.commit("advance tracked branch")
    seed.git.push("origin", "feature/topic")
    expected_auth = (
        "Basic " + base64.b64encode(b"current-user:current-password").decode()
    )
    requests = []

    class GitHttpHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.serve_git()

        def do_POST(self):
            self.serve_git()

        def serve_git(self):
            authorized = self.headers.get("Authorization") == expected_auth
            requests.append((self.command, authorized))
            if authenticated and not authorized:
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="local-git-test"')
                self.end_headers()
                return
            path, _, query = self.path.partition("?")
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            env = dict(
                os.environ,
                GIT_PROJECT_ROOT=str(Path(remote.git_dir).parent),
                GIT_HTTP_EXPORT_ALL="1",
                PATH_INFO=path,
                QUERY_STRING=query,
                REQUEST_METHOD=self.command,
                CONTENT_TYPE=self.headers.get("Content-Type", ""),
                CONTENT_LENGTH=str(len(body)),
                REMOTE_USER="local-test",
            )
            result = subprocess.run(
                ["git", "http-backend"],
                input=body,
                env=env,
                capture_output=True,
                check=True,
            )
            headers, content = result.stdout.split(b"\r\n\r\n", 1)
            self.send_response(200)
            for line in headers.decode().split("\r\n"):
                key, value = line.split(":", 1)
                self.send_header(key, value.strip())
            self.end_headers()
            self.wfile.write(content)

    with ThreadingHTTPServer(("127.0.0.1", 0), GitHttpHandler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/remote.git"
        # Persist deliberately obsolete credentials. The current invocation must
        # neither use them nor rewrite this saved URL or the tracked branch.
        saved_url = url.replace("http://", "http://obsolete:obsolete@")
        tracked_remote = "upstream" if asset_destination == "different" else "origin"
        if tracked_remote != "origin":
            repo.remote("origin").rename(tracked_remote)
            repo.create_remote("origin", url.replace("/remote.git", "/decoy.git"))
        repo.remote(tracked_remote).set_url(saved_url)
        with repo.config_writer() as writer:
            writer.set_value("protocol.http", "allow", "always")
            writer.set_value("credential", "helper", "")
        before_config = Path(repo.git_dir, "config").read_bytes()
        asset = Asset(
            repo_uri=(
                url.replace("/remote.git", "/decoy.git")
                if asset_destination == "different"
                else url
            )
            if asset_destination != "absent"
            else None,
            repo_name="http-checkout",
            branch_name="main",
            username="current-user" if authenticated else None,
            password="current-password"  # pragma: allowlist secret - loopback fixture only
            if authenticated
            else None,
        )
        try:
            result = git_pull(Params(), soar, asset)
        finally:
            server.shutdown()
            thread.join(timeout=5)
    assert not isinstance(result, ActionResult), (
        result.get_message() if isinstance(result, ActionResult) else ""
    )
    assert result.branch_name == "feature/topic"
    assert (
        Path(repo.working_tree_dir, "fresh.txt").read_text()
        == "fetched with current transport"
    )
    assert repo.head.commit.hexsha == remote.commit("feature/topic").hexsha
    assert repo.active_branch.tracking_branch().commit.hexsha == repo.head.commit.hexsha
    assert repo.active_branch.tracking_branch().remote_name == tracked_remote
    assert Path(repo.git_dir, "config").read_bytes() == before_config
    assert requests
    if authenticated:
        assert any(authorized for _, authorized in requests)


@pytest.mark.parametrize("suffix", ["", "/", "///"])
def test_legacy_trailing_slash_normalization_supports_real_repo_operations(
    state_root, local_remote, soar, suffix
):
    remote, _ = local_remote
    asset = Asset(repo_uri=Path(remote.git_dir).as_uri() + suffix, branch_name="main")
    run_test_connectivity(soar, asset)
    cloned = clone_repo(CloneRepoParams(branch="main"), soar, asset)
    assert cloned.repo_name == "remote_main"
    repo = git.Repo(cloned.repo_dir)
    assert repo.remote().url == Path(remote.git_dir).as_uri()
    assert Path(cloned.repo_dir, "seed.txt").read_text() == "seed\n"
    assert git_pull(Params(), soar, asset).branch_name == "main"
    assert asset.repo_uri == Path(remote.git_dir).as_uri() + suffix


@pytest.mark.parametrize(
    "uri",
    [
        "git@example.invalid:team/repo.git/",
        "ssh://git@example.invalid/team/repo.git/",
        "https://example.invalid/team/repo.git/",
    ],
)
def test_remote_resolution_and_transport_do_not_mutate_process_environment(
    state_root, monkeypatch, uri
):
    import os
    import shlex
    from src.git_support import (
        GitConfig,
        authenticated_remote,
        git_transport_environment,
        repository_path,
    )

    monkeypatch.setenv("GIT_SSH_COMMAND", "prior-asset-command")
    monkeypatch.setenv("GIT_SSH_VARIANT", "prior-variant")
    config = GitConfig(
        repo_uri=uri,
        repo_name=None,
        branch_name="main",
        asset_id="202",
        state_dir=state_root,
    )
    before = dict(os.environ)
    assert authenticated_remote(config) == uri.rstrip("/")
    environment = git_transport_environment(config)
    assert config.repo_name == "repo_main"
    assert repository_path(config) == state_root / "repo_main"
    assert shlex.split(environment["GIT_SSH_COMMAND"]) == [
        "ssh",
        "-oStrictHostKeyChecking=no",
        "-i",
        str(state_root / ".ssh-202" / "id_rsa"),
    ]
    assert environment["GIT_SSH_VARIANT"] == "ssh"
    assert os.environ == before


@pytest.mark.parametrize(
    "operation",
    [
        "status",
        "branch",
        "add",
        "update",
        "delete",
        "get",
        "list",
        "rename",
        "delete_repo",
    ],
)
def test_local_actions_with_ssh_uri_preserve_ssh_environment(
    checkout, soar, monkeypatch, operation
):
    import os
    from src.actions.get_file import GetFileParams, get_file
    from src.actions.list_files import ListFilesParams, list_files
    from src.actions.rename_file import RenameFileParams, rename_file

    _, asset = checkout
    asset.repo_uri = "git@example.invalid:team/repo.git"
    operations = {
        "status": (git_status, Params()),
        "branch": (git_checkout, GitCheckoutParams(branch_name="feature")),
        "add": (add_file, AddFileParams(file_path="new/file.txt", contents="added")),
        "update": (
            update_file,
            UpdateFileParams(file_path="tracked.txt", contents="updated"),
        ),
        "delete": (delete_file, DeleteFileParams(file_path="tracked.txt")),
        "get": (get_file, GetFileParams(file_path="tracked.txt")),
        "list": (list_files, ListFilesParams()),
        "rename": (
            rename_file,
            RenameFileParams(old_file_path="tracked.txt", new_file_path="renamed.txt"),
        ),
        "delete_repo": (delete_clone, DeleteRepoParams()),
    }
    monkeypatch.setenv("GIT_SSH_COMMAND", "prior-asset-command")
    names = ("GIT_SSH_COMMAND", "GIT_SSH_VARIANT", "SSH_AUTH_SOCK")
    before = {name: os.environ.get(name) for name in names}
    action, params = operations[operation]
    result = action(params, soar, asset)
    assert not isinstance(result, ActionResult) or result.get_status()
    assert {name: os.environ.get(name) for name in names} == before
