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
"""Real Git commands, repositories, processes, and loopback Git HTTP transport."""

import base64
import json
import os
import shlex
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4
from urllib.parse import unquote, urlsplit

import pytest

from src.actions.run_git_command import (
    GIT_OPTIONS,
    RunGitCommandParams,
    _environment,
    _execute,
    _remote,
    run_git_command,
)
from src.app import create_git_connector_app
from src.asset import Asset
from src.git_support import build_git_config


def invoke(soar, asset, command="status", arguments=None, **overrides):
    return run_git_command(
        RunGitCommandParams(
            command=command, arguments=json.dumps(arguments or []), **overrides
        ),
        soar,
        asset,
    )


@pytest.mark.parametrize(
    "command,arguments,expected",
    [
        ("status", ["--short"], "untracked.txt"),
        ("log", ["--oneline", "-n", "1"], "initial"),
        ("show", ["--stat", "HEAD"], "tracked.txt"),
        ("diff", ["--name-only"], "tracked.txt"),
        ("ls-files", [], "tracked.txt"),
    ],
)
def test_commands_query_real_checkout_without_changing_index(
    checkout, soar, command, arguments, expected
):
    repo, asset = checkout
    Path(repo.working_tree_dir, "tracked.txt").write_text("changed\n")
    Path(repo.working_tree_dir, "untracked.txt").write_text("untracked")
    index = Path(repo.git_dir, "index").read_bytes()
    result = invoke(soar, asset, command, arguments)
    assert result.get_status(), result.get_message()
    row = result.get_data()[0]
    assert row["exit_code"] == 0
    assert row["command"] == command
    assert row["repo_name"] == "checkout"
    assert row["truncated"] is False
    assert expected in row["stdout"]
    assert Path(repo.git_dir, "index").read_bytes() == index


@pytest.mark.parametrize(
    "command,arguments",
    [
        ("status", ["-C", "/tmp"]),
        ("status", ["--git-dir=/tmp"]),
        ("status", ["-c", "alias.status=!touch marker"]),
        ("diff", ["--output=marker"]),
        ("diff", ["--ext-diff"]),
        ("diff", ["--textconv"]),
        ("diff", ["--no-index", "a", "b"]),
        ("log", ["--format=%(trailers)"]),
        ("log", ["--max-count=101"]),
        ("log", ["-n", "0"]),
        ("log", ["-n"]),
        ("log", ["-n", "\u0661"]),
        ("show", ["HEAD:../../outside"]),
        ("show", ["HEAD", "main"]),
        ("status", ["--", "../outside"]),
        ("ls-files", ["--", ".git/config"]),
        ("status", ["--", "/tmp/outside"]),
        ("status", ["--short; touch marker"]),
        ("ls-remote", ["https://other.invalid/repository"]),
        ("ls-remote", ["--upload-pack=touch marker"]),
        ("ls-remote", ["--get-url"]),
        ("ls-remote", ["--", "origin"]),
    ],
)
def test_restricted_arguments_fail_without_side_effects(
    checkout, soar, command, arguments
):
    repo, asset = checkout
    result = invoke(soar, asset, command, arguments)
    assert not result.get_status()
    assert result.get_param()["arguments"] == json.dumps(arguments)
    assert not Path(repo.working_tree_dir, "marker").exists()


@pytest.mark.parametrize(
    "raw",
    [
        "{}",
        "null",
        "[1]",
        '[""]',
        '["\\u0000"]',
        "[",
        "[]" * 5000,
        json.dumps(["--short"] * 65),
    ],
)
def test_malformed_arguments_fail_before_execution(checkout, soar, raw):
    _, asset = checkout
    result = run_git_command(
        RunGitCommandParams(command="status", arguments=raw), soar, asset
    )
    assert not result.get_status()
    assert result.get_data() == []


def test_paths_are_literal_and_symlink_escapes_are_rejected(checkout, soar, tmp_path):
    repo, asset = checkout
    root = Path(repo.working_tree_dir)
    (root / "literal*.txt").write_text("one")
    (root / "literal-other.txt").write_text("two")
    repo.index.add(["literal*.txt", "literal-other.txt"])
    result = invoke(soar, asset, "ls-files", ["--", "literal*.txt"])
    assert result.get_status()
    assert result.get_data()[0]["stdout"].strip() == "literal*.txt"
    (root / "escape").symlink_to(tmp_path, target_is_directory=True)
    assert not invoke(soar, asset, "diff", ["--", "escape/outside"]).get_status()


def test_filters_fsmonitor_and_external_diff_cannot_execute(checkout, soar, tmp_path):
    repo, asset = checkout
    marker = tmp_path / "executed"
    script = tmp_path / "external.sh"
    script.write_text(f"#!/bin/sh\ntouch {shlex.quote(str(marker))}\ncat\n")
    script.chmod(0o700)
    Path(repo.working_tree_dir, ".gitattributes").write_text(
        "*.txt filter=unsafe diff=unsafe\n"
    )
    with repo.config_writer() as writer:
        writer.set_value('filter "unsafe"', "clean", str(script))
        writer.set_value('filter "unsafe"', "process", str(script))
        writer.set_value('filter "unsafe"', "required", True)
        writer.set_value('diff "unsafe"', "command", str(script))
        writer.set_value('diff "unsafe"', "textconv", str(script))
        writer.set_value("core", "fsmonitor", str(script))
    before = Path(repo.git_dir, "config").read_bytes()
    Path(repo.working_tree_dir, "tracked.txt").write_text("new content")
    for command in ("status", "diff", "show", "log"):
        result = invoke(soar, asset, command)
        assert result.get_status(), result.get_message()
        assert not marker.exists()
    assert Path(repo.git_dir, "config").read_bytes() == before


def test_environment_overrides_are_not_inherited(checkout, soar, monkeypatch, tmp_path):
    _, asset = checkout
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "wrong"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.pager")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "untrusted-program")
    monkeypatch.setenv("GIT_SSH_COMMAND", "untrusted-program")
    monkeypatch.setenv("GIT_TRACE", str(tmp_path / "trace"))
    assert invoke(soar, asset).get_status()
    assert not (tmp_path / "trace").exists()
    assert os.environ["GIT_SSH_COMMAND"] == "untrusted-program"


def test_nonzero_exit_returns_typed_output_and_params(checkout, soar):
    _, asset = checkout
    result = invoke(soar, asset, "show", ["nonexistent-ref"])
    assert not result.get_status()
    assert result.get_data()[0]["exit_code"] != 0
    assert result.get_data()[0]["stderr"]
    assert result.get_param()["command"] == "show"


def test_history_is_bounded_and_output_is_redacted(checkout, soar):
    repo, asset = checkout
    secret = uuid4().hex
    asset = asset.model_copy(update={"access_token": secret})
    for number in range(22):
        repo.index.commit(f"commit {number} {secret}")
    result = invoke(soar, asset, "log", ["--oneline"])
    assert result.get_status()
    text = result.get_data()[0]["stdout"]
    assert len(text.splitlines()) == 20
    assert secret not in text
    assert "[REDACTED]" in text


def test_streaming_output_limit_discards_partial_data(checkout, soar):
    repo, asset = checkout
    repo.index.commit("large output\n\n" + "x" * (1024 * 1024 + 1000))
    result = invoke(soar, asset, "log", ["-n", "1"])
    assert not result.get_status()
    row = result.get_data()[0]
    assert row["truncated"] is True
    assert row["stdout"] == row["stderr"] == ""
    assert "output limit" in result.get_message()


def test_registered_action_uses_real_sdk_result(checkout, soar):
    _, asset = checkout
    app = create_git_connector_app()
    try:
        handler = app.actions_manager.get_action("run_git_command")
        assert handler(
            RunGitCommandParams(command="log", arguments='["--oneline"]'),
            soar=soar,
            asset=asset,
        )
        row = app.actions_manager.get_action_results()[-1].get_data()[0]
        assert row["exit_code"] == 0
        assert "initial" in row["stdout"]
        assert not handler(
            RunGitCommandParams(command="status", arguments='["-c"]'),
            soar=soar,
            asset=asset,
        )
        assert (
            app.actions_manager.get_action_results()[-1].get_param()["arguments"]
            == '["-c"]'
        )
    finally:
        app.soar_client.client.close()


@pytest.fixture
def git_http(local_remote):
    remote, _ = local_remote
    secret = uuid4().hex
    expected = {
        "Basic " + base64.b64encode(f"{user}:{secret}".encode()).decode()
        for user in ("current-user", "x-token-auth")
    }
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requests.append(self.headers.get("Authorization") in expected)
            if self.path.startswith("/slow"):
                time.sleep(0.5)
                self.send_response(503)
                self.end_headers()
                return
            if self.path.startswith("/private") and not requests[-1]:
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="local-git"')
                self.end_headers()
                return
            path, _, query = self.path.partition("?")
            path = path.replace("/private", "").replace("/public", "")
            env = dict(
                os.environ,
                GIT_PROJECT_ROOT=str(Path(remote.git_dir).parent),
                GIT_HTTP_EXPORT_ALL="1",
                PATH_INFO=path,
                QUERY_STRING=query,
                REQUEST_METHOD="GET",
            )
            reply = subprocess.run(
                ["git", "http-backend"], env=env, capture_output=True, check=True
            )
            headers, body = reply.stdout.split(b"\r\n\r\n", 1)
            self.send_response(200)
            for line in headers.decode().split("\r\n"):
                name, value = line.split(":", 1)
                self.send_header(name, value.strip())
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", secret, requests, remote
        finally:
            server.shutdown()
            thread.join(timeout=5)


@pytest.mark.parametrize("private", [True, False, "token"])
def test_ls_remote_uses_asset_credentials_without_checkout_configuration(
    state_root, soar, git_http, private
):
    url, secret, requests, remote = git_http
    asset = Asset(
        repo_uri=f"{url}/{'private' if private else 'public'}/remote.git",
        username="current-user" if private else None,
        password=(uuid4().hex if private == "token" else secret) if private else None,
        access_token=secret if private == "token" else None,
    )
    before = dict(os.environ)
    result = invoke(soar, asset, "ls-remote", ["--heads"])
    assert result.get_status(), result.get_message()
    row = result.get_data()[0]
    assert remote.commit("main").hexsha in row["stdout"]
    assert "refs/heads/main" in row["stdout"]
    assert secret not in json.dumps(row)
    assert os.environ == before
    assert requests
    if private:
        assert any(requests)


def test_real_git_timeout_stops_transport(git_http):
    url, _, _, _ = git_http
    code, stdout, stderr, reason = _execute(
        [*GIT_OPTIONS, "ls-remote", "--", f"{url}/slow"],
        Path("/"),
        _environment(),
        time.monotonic() + 0.1,
    )
    assert code != 0
    assert stdout == stderr == ""
    assert "timeout" in reason


def test_ssh_uses_asset_key_and_command_scoped_environment(state_root, soar):
    key_dir = state_root / f".ssh-{soar.get_asset_id()}"
    key_dir.mkdir()
    # Inspect key selection, without replacing SSH/Git or contacting a server.
    (key_dir / "id_rsa").touch()
    config = build_git_config(
        repo_uri="git@example.invalid:team/repo.git",
        repo_name="checkout",
        branch_name="main",
        username=None,
        password=None,
        access_token=None,
        asset_id=soar.get_asset_id(),
    )
    before = dict(os.environ)
    remote, env = _remote(config)
    assert remote == config.repo_uri
    assert str(key_dir / "id_rsa") in shlex.split(env["GIT_SSH_COMMAND"])
    assert "-oBatchMode=yes" in env["GIT_SSH_COMMAND"]
    assert "-oStrictHostKeyChecking=yes" in env["GIT_SSH_COMMAND"]
    assert os.environ == before


@pytest.mark.parametrize(
    "uri",
    [
        "file:///tmp/repo",
        "ext::touch marker",
        "ftp://example.invalid/repo",
        "git://example.invalid/repo",
        "-oProxyCommand=touch marker",
        "https://example.invalid/repo%0aextra",
    ],
)
def test_remote_transport_rejects_nonapproved_urls(state_root, soar, uri):
    result = invoke(soar, Asset(repo_uri=uri), "ls-remote")
    assert not result.get_status()
    assert result.get_data() == []


@pytest.mark.parametrize(
    "command", ["reset", "push", "fetch", "checkout", "clone", "config"]
)
def test_mutating_and_configuration_commands_are_not_available(checkout, soar, command):
    repo, asset = checkout
    before = Path(repo.git_dir, "index").read_bytes()
    result = invoke(soar, asset, command)
    assert not result.get_status()
    assert result.get_data() == []
    assert Path(repo.git_dir, "index").read_bytes() == before


def test_stderr_is_bounded_during_collection(checkout):
    repo, _ = checkout
    code, stdout, stderr, reason = _execute(
        ["show", "missing-revision"],
        Path(repo.working_tree_dir),
        _environment(),
        time.monotonic() + 2,
        limit=16,
    )
    assert code != 0
    assert stdout == stderr == ""
    assert "output limit" in reason


def test_timeout_kills_git_child_processes(checkout, tmp_path):
    repo, _ = checkout
    pid_file = tmp_path / "child-pid"
    survived = tmp_path / "child-survived"
    script = tmp_path / "wait-child.sh"
    script.write_text(
        f"#!/bin/sh\n(sleep 3; touch {shlex.quote(str(survived))}) &\necho $! > {shlex.quote(str(pid_file))}\nwait\n"
    )
    script.chmod(0o700)
    # The runner's lifecycle is tested with an actual Git child process. Aliases
    # are not exposed by Run Git Command's command or argument allowlists.
    _, stdout, stderr, reason = _execute(
        ["-c", f"alias.wait-child=!{shlex.quote(str(script))}", "wait-child"],
        Path(repo.working_tree_dir),
        _environment(),
        time.monotonic() + 2,
    )
    assert "timeout" in reason
    assert stdout == stderr == ""
    assert int(pid_file.read_text()) > 0
    time.sleep(1.5)
    assert not survived.exists(), (
        "Git's child survived the timeout and executed its pending write"
    )


def test_redaction_cannot_expand_output_past_the_limit(checkout, soar):
    repo, asset = checkout
    secret = uuid4().hex[0]
    asset = asset.model_copy(update={"password": secret})
    repo.index.commit("large redaction\n\n" + secret * 150000)
    result = invoke(soar, asset, "log", ["-n", "1"])
    assert not result.get_status()
    assert result.get_data()[0]["truncated"] is True
    assert result.get_data()[0]["stdout"] == result.get_data()[0]["stderr"] == ""
    assert "Sanitized Git output" in result.get_message()


def test_reserved_username_characters_cannot_change_remote_destination(state_root):
    config = build_git_config(
        repo_uri="https://configured.invalid/team/repo.git",
        repo_name="checkout",
        branch_name="main",
        username="domain/user@name",
        password=uuid4().hex,
        access_token=None,
        asset_id="123",
    )
    remote, env = _remote(config)
    parsed = urlsplit(remote)
    assert parsed.hostname == "configured.invalid"
    assert parsed.path == "/team/repo.git"
    assert unquote(parsed.username) == "domain/user@name"
    assert env == {}


@pytest.mark.parametrize("suffix", ["", "/", "///"])
def test_http_query_normalizes_trailing_slashes(git_http, state_root, soar, suffix):
    url, _, _, remote = git_http
    asset = Asset(repo_uri=f"{url}/public/remote.git{suffix}")
    config = build_git_config(
        repo_uri=asset.repo_uri,
        repo_name=None,
        branch_name="main",
        username=None,
        password=None,
        access_token=None,
        asset_id=soar.get_asset_id(),
    )
    location, _ = _remote(config)
    assert location == f"{url}/public/remote.git"
    result = invoke(soar, asset, "ls-remote", ["--heads"])
    assert result.get_status(), result.get_message()
    assert remote.commit("main").hexsha in result.get_data()[0]["stdout"]


@pytest.mark.parametrize(
    "uri",
    [
        "git@example.invalid:team/repo.git///",
        "ssh://git@example.invalid/team/repo.git/",
    ],
)
def test_ssh_query_location_uses_legacy_trailing_slash_normalization(
    state_root, soar, uri
):
    directory = state_root / f".ssh-{soar.get_asset_id()}"
    directory.mkdir()
    (directory / "id_rsa").touch()
    config = build_git_config(
        repo_uri=uri,
        repo_name=None,
        branch_name="main",
        username=None,
        password=None,
        access_token=None,
        asset_id=soar.get_asset_id(),
    )
    location, _ = _remote(config)
    assert location == uri.rstrip("/")
