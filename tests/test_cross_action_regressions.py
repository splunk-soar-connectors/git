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
"""Cross-action regressions using real Git indexes and a smart HTTP server."""

import base64
import logging
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import git
import pytest
from soar_sdk.action_results import ActionResult
from src.asset import Asset
from src.actions.push import git_push, GitPushParams
from src.actions.commit import git_commit, GitCommitParams
from src.actions.add_file import add_file, AddFileParams
from src.actions.update_file import update_file, UpdateFileParams
from src.actions.delete_file import delete_file, DeleteFileParams
from src.actions.rename_file import rename_file, RenameFileParams


def failed(result):
    return isinstance(result, ActionResult) and not result.get_status()


@pytest.fixture
def http_remote(local_remote, monkeypatch):
    bare, seed = local_remote
    bare.git.config("http.receivepack", "true")
    attempts = []
    secret = uuid4().hex
    expected = {"user": "current", "secret": secret}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.respond()

        def do_POST(self):
            self.respond()

        def respond(self):
            header = self.headers.get("Authorization", "")
            valid = (
                not header
                if expected["user"] is None
                else header
                == "Basic "
                + base64.b64encode(
                    f"{expected['user']}:{expected['secret']}".encode()
                ).decode()
            )
            attempts.append("current" if valid else ("obsolete" if header else "none"))
            if not valid:
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="local git audit"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            target = urlsplit(self.path)
            size = int(self.headers.get("Content-Length", "0"))
            env = {
                **os.environ,
                "GIT_PROJECT_ROOT": str(Path(bare.git_dir).parent),
                "GIT_HTTP_EXPORT_ALL": "1",
                "PATH_INFO": target.path,
                "QUERY_STRING": target.query,
                "REQUEST_METHOD": self.command,
                "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                "CONTENT_LENGTH": str(size),
                "REMOTE_USER": "current",
            }
            output = subprocess.run(
                ["git", "http-backend"],
                input=self.rfile.read(size),
                env=env,
                capture_output=True,
                check=True,
            ).stdout
            headers, body = output.split(b"\r\n\r\n", 1)
            pairs = [line.decode().split(":", 1) for line in headers.split(b"\r\n")]
            self.send_response(
                next(
                    (
                        int(v.strip().split()[0])
                        for k, v in pairs
                        if k.lower() == "status"
                    ),
                    200,
                )
            )
            for k, v in pairs:
                if k.lower() not in {"status", "content-length"}:
                    self.send_header(k, v.strip())
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file:http")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    url = f"http://127.0.0.1:{server.server_port}/remote.git"
    try:
        yield bare, seed, url, attempts, expected
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("operation", ["push", "upstream", "commit"])
@pytest.mark.parametrize(
    "destination",
    ["origin", "pushurl", "custom", "repo_name_only", "token", "anonymous"],
)
def test_push_uses_current_credentials_without_changing_remote(
    state_root, soar, http_remote, operation, destination
):
    bare, seed, url, attempts, expected = http_remote
    repo = git.Repo.clone_from(
        seed.working_tree_dir, state_root / "rotated", branch="main"
    )
    obsolete = url.replace("://", "://obsolete:expired@")
    repo.remote().set_url(obsolete)
    selected = "origin"
    if destination == "pushurl":
        repo.remote().set_url(seed.working_tree_dir)
        repo.git.config("remote.origin.pushurl", obsolete)
    elif destination == "custom":
        repo.create_remote("publish", obsolete)
        repo.git.config("branch.main.pushRemote", "publish")
        repo.remote().set_url("http://127.0.0.1:1/unused")
        selected = "publish"
    asset = Asset(
        repo_uri=url if destination != "repo_name_only" else None,
        repo_name="rotated",
        branch_name="main",
        username="current",
        password=expected["secret"],
    )
    if destination == "token":
        expected["user"] = "x-token-auth"
        asset.access_token = expected["secret"]
        asset.password = uuid4().hex
    if destination == "anonymous":
        expected["user"] = None
        asset.username = asset.password = None
    before = repo.git.config("--get-regexp", r"^(remote\.|branch\.|push\.)")
    Path(repo.working_tree_dir, "change").write_text("new")
    repo.index.add(["change"])
    if operation == "commit":
        result = git_commit(GitCommitParams(message="audit", push=True), soar, asset)
    else:
        repo.index.commit("audit")
        result = git_push(
            GitPushParams(set_upstream=operation == "upstream", remote=selected),
            soar,
            asset,
        )
    assert not failed(result)
    assert "obsolete" not in attempts
    assert "current" in attempts
    assert bare.commit("main").hexsha == repo.head.commit.hexsha
    after = repo.git.config("--get-regexp", r"^(remote\.|branch\.|push\.)")
    if operation == "upstream" and selected == "publish":
        assert repo.active_branch.tracking_branch().remote_name == "publish"
        assert repo.remote("publish").url == obsolete
    else:
        assert before == after


@pytest.mark.parametrize("operation", ["add", "update", "delete"])
@pytest.mark.parametrize("alias", [False, True])
def test_all_file_writes_reject_git_metadata(checkout, soar, operation, alias):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    marker = root / ".git/audit-marker"
    if operation != "add":
        marker.write_bytes(b"original")
    if alias:
        (root / "alias").symlink_to(root / ".git", target_is_directory=True)
    name = ("alias" if alias else ".git") + "/audit-marker"
    action, cls = {
        "add": (add_file, AddFileParams),
        "update": (update_file, UpdateFileParams),
        "delete": (delete_file, DeleteFileParams),
    }[operation]
    index = Path(repo.git_dir, "index").read_bytes()
    kwargs = {"file_path": name}
    if operation != "delete":
        kwargs["contents"] = "changed"
    result = action(cls(**kwargs), soar, asset)
    assert failed(result)
    assert "metadata" in result.get_message().lower()
    assert (marker.read_bytes() if marker.exists() else None) == (
        None if operation == "add" else b"original"
    )
    assert Path(repo.git_dir, "index").read_bytes() == index
    assert result.get_param()["file_path"] == name


@pytest.mark.parametrize("name", ["*.txt", "[ab].txt", "-file.txt"])
def test_delete_literal_name_preserves_other_staged_and_unstaged_changes(
    checkout, soar, name
):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    for entry in (name, "a.txt", "other.txt"):
        (root / entry).write_text("original")
        repo.index.add([entry])
    repo.index.commit("literal names")
    (root / "other.txt").write_text("unstaged")
    (root / "staged.txt").write_text("staged")
    repo.index.add(["staged.txt"])
    result = delete_file(DeleteFileParams(file_path=name), soar, asset)
    assert not failed(result)
    assert not (root / name).exists()
    assert {d.a_path for d in repo.index.diff("HEAD")} == {name, "staged.txt"}
    assert (root / "other.txt").read_text() == "unstaged"
    assert ("a.txt", 0) in repo.index.entries


@pytest.mark.parametrize("locked", [False, True])
def test_delete_broken_symlink_is_lexical_and_recoverable(checkout, soar, locked):
    repo, asset = checkout
    link = Path(repo.working_tree_dir, "broken")
    link.symlink_to("missing")
    repo.index.add(["broken"])
    repo.index.commit("link")
    lock = Path(repo.git_dir, "index.lock")
    if locked:
        lock.touch()
    try:
        result = delete_file(DeleteFileParams(file_path="broken"), soar, asset)
    finally:
        if locked:
            lock.unlink()
    assert failed(result) == locked
    assert link.is_symlink() == locked
    assert (("broken", 0) in repo.index.entries) == locked


@pytest.mark.parametrize("operation", ["add", "rename"])
def test_failed_staging_removes_only_new_empty_parents(checkout, soar, operation):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    (root / "existing").mkdir()
    (root / "existing/keep").write_text("preserve")
    lock = Path(repo.git_dir, "index.lock")
    lock.touch()
    try:
        if operation == "rename":
            result = rename_file(
                RenameFileParams(
                    old_file_path="tracked.txt",
                    new_file_path="existing/new/nested/renamed.txt",
                ),
                soar,
                asset,
            )
        else:
            result = add_file(
                AddFileParams(
                    file_path="existing/new/nested/added.txt", contents="test"
                ),
                soar,
                asset,
            )
    finally:
        lock.unlink()
    assert failed(result)
    assert (root / "tracked.txt").read_text() == "initial\n"
    assert not (root / "existing/new").exists()
    assert (root / "existing/keep").read_text() == "preserve"


def test_new_parent_cleanup_preserves_content_added_during_operation(checkout):
    from src.state import creating_parents

    repo, _ = checkout
    root = Path(repo.working_tree_dir)
    target = root / "new/nested/file"

    def interrupted_operation():
        with creating_parents(target):
            (target.parent / "concurrent").write_text("preserve")
            raise RuntimeError("failed")

    with pytest.raises(RuntimeError, match="failed"):
        interrupted_operation()
    assert (target.parent / "concurrent").read_text() == "preserve"


@pytest.mark.parametrize("operation", ["push", "commit"])
def test_http_push_failure_hides_current_credentials(
    state_root, soar, http_remote, operation, caplog
):
    bare, seed, url, attempts, expected = http_remote
    repo = git.Repo.clone_from(
        seed.working_tree_dir, state_root / "rejected", branch="main"
    )
    saved_secret = uuid4().hex
    repo.remote().set_url(url.replace("://", f"://obsolete:{saved_secret}@"))
    secret = uuid4().hex
    asset = Asset(repo_name="rejected", username="current", password=secret)
    Path(repo.working_tree_dir, "new").write_text("change")
    repo.index.add(["new"])
    caplog.set_level(logging.DEBUG, logger="git.cmd")
    if operation == "commit":
        result = git_commit(GitCommitParams(message="recovery", push=True), soar, asset)
    else:
        repo.index.commit("change")
        result = git_push(GitPushParams(), soar, asset)
    assert failed(result)
    assert secret not in result.get_message()
    saved_credentials_redacted = saved_secret not in result.get_message()
    assert saved_credentials_redacted
    logs_redacted = secret not in caplog.text and saved_secret not in caplog.text
    assert logs_redacted
    if operation == "commit":
        assert repo.head.commit.hexsha in result.get_message()


@pytest.mark.parametrize("operation", ["push", "commit"])
@pytest.mark.parametrize(
    "routing", ["multiple_pushurls", "refspec", "config_environment"]
)
def test_push_retains_native_multiple_destinations_and_refspecs(
    state_root, soar, http_remote, operation, routing, monkeypatch
):
    bare, seed, url, attempts, expected = http_remote
    repo = git.Repo.clone_from(
        seed.working_tree_dir, state_root / "routing", branch="main"
    )
    obsolete = url.replace("://", "://obsolete:expired@")
    repo.remote().set_url(obsolete)
    receivers = [(bare, "main")]
    if routing == "multiple_pushurls":
        second = git.Repo.init(
            Path(bare.git_dir).parent / "second.git", bare=True, initial_branch="main"
        )
        second.git.config("http.receivepack", "true")
        repo.git.config("--add", "remote.origin.pushurl", obsolete)
        repo.git.config(
            "--add",
            "remote.origin.pushurl",
            obsolete.replace("remote.git", "second.git"),
        )
        receivers.append((second, "main"))
    elif routing == "refspec":
        repo.git.config("remote.origin.push", "main:published")
        receivers = [(bare, "published")]
    else:
        monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
        monkeypatch.setenv("GIT_CONFIG_KEY_0", "remote.origin.push")
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", "main:environment")
        receivers = [(bare, "environment")]
    before = repo.git.config("--get-regexp", r"^(remote\.|branch\.|push\.)")
    asset = Asset(repo_name="routing", username="current", password=expected["secret"])
    Path(repo.working_tree_dir, "new").write_text("change")
    repo.index.add(["new"])
    if operation == "commit":
        result = git_commit(GitCommitParams(message="routing", push=True), soar, asset)
    else:
        repo.index.commit("routing")
        result = git_push(GitPushParams(), soar, asset)
    assert not failed(result)
    for receiver, branch in receivers:
        assert receiver.commit(branch).hexsha == repo.head.commit.hexsha
    assert repo.git.config("--get-regexp", r"^(remote\.|branch\.|push\.)") == before
