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
"""Real SSH authentication regressions; run with the optional server fixture.

uv run --locked --with paramiko==5.0.0 python -m pytest tests/test_ssh_environment.py

The client launcher only isolates user config/agents/known_hosts; it executes
system OpenSSH with the original arguments. Authentication and Git are real.
No application or Git calls are patched. Paramiko is not an app dependency.
"""

import json
import os
import pwd
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, suppress
from pathlib import Path
from types import SimpleNamespace

import git
import pytest
from soar_sdk.abstract import SOARClientAuth
from soar_sdk.params import Params

from src.actions.clone_repo import CloneRepoParams
from src.actions.commit import GitCommitParams
from src.actions.push import GitPushParams
from src.app import create_git_connector_app
from src.asset import Asset
from src.polling import GitPollParams
from src.state import app_state_dir
from src.test_connectivity import run_test_connectivity

paramiko = pytest.importorskip(
    "paramiko",
    reason="Real SSH server fixture: uv run --locked --with paramiko==5.0.0 python -m pytest tests/test_ssh_environment.py",
)


class GitSSHServer:
    """A real SSH protocol fixture serving only this disposable Git repository."""

    def __init__(self, host_key_path, authorized_path, rejected_path, remote_dir):
        self.hostkey = paramiko.Ed25519Key.from_private_key_file(str(host_key_path))
        self.allowed = authorized_path.read_text().split()[-2]
        self.denied = rejected_path.read_text().split()[-2]
        self.authorized = {self.allowed}
        self.remote = str(remote_dir)
        self.events = []
        self.errors = []
        self.transports = []
        self.processes = []
        self.children = []
        self.stop = threading.Event()
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        self.socket.listen(8)
        self.socket.settimeout(0.2)
        self.environment = dict(os.environ)
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.stop.is_set():
            try:
                connection, _ = self.socket.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            child = threading.Thread(target=self.serve, args=(connection,), daemon=True)
            self.children.append(child)
            child.start()

    def serve(self, connection):
        owner = self

        class Authentication(paramiko.ServerInterface):
            def __init__(self):
                self.command = threading.Event()
                self.operation = None
                self.identity = None

            def get_allowed_auths(self, username):
                return "publickey"

            def check_auth_publickey(self, username, key):
                identity = (
                    "A"
                    if key.get_base64() == owner.allowed
                    else "B"
                    if key.get_base64() == owner.denied
                    else "other"
                )
                valid = key.get_base64() in owner.authorized
                owner.events.append(
                    {"type": "key_attempt", "identity": identity, "accepted": valid}
                )
                if valid:
                    self.identity = identity
                return paramiko.AUTH_SUCCESSFUL if valid else paramiko.AUTH_FAILED

            def check_channel_request(self, kind, chanid):
                return (
                    paramiko.OPEN_SUCCEEDED
                    if kind == "session"
                    else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
                )

            def check_channel_exec_request(self, channel, command):
                try:
                    parts = shlex.split(command.decode())
                    valid = (
                        len(parts) == 2
                        and parts[0] in {"git-receive-pack", "git-upload-pack"}
                        and (parts[1] == owner.remote)
                    )
                except (UnicodeError, ValueError):
                    valid = False
                if not valid:
                    return False
                assert transport.is_authenticated()
                owner.events.append(
                    {
                        "type": "authenticated_exec",
                        "identity": self.identity,
                        "operation": self.operation or parts[0].removeprefix("git-"),
                    }
                )
                self.operation = parts[0].removeprefix("git-")
                self.command.set()
                return True

        transport = paramiko.Transport(connection)
        self.transports.append(transport)
        channel = None
        process = None
        try:
            transport.add_server_key(self.hostkey)
            auth = Authentication()
            transport.start_server(server=auth)
            channel = transport.accept(10)
            if channel is None or not auth.command.wait(10):
                return
            process = subprocess.Popen(
                [shutil.which("git"), auth.operation, self.remote],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self.environment,
            )
            self.processes.append(process)

            def input_pump():
                try:
                    while True:
                        chunk = channel.recv(32768)
                        if not chunk:
                            break
                        process.stdin.write(chunk)
                        process.stdin.flush()
                except (OSError, EOFError):
                    pass
                finally:
                    with suppress(OSError):
                        process.stdin.close()

            def output_pump(stream, send):
                try:
                    while True:
                        chunk = os.read(stream.fileno(), 32768)
                        if not chunk:
                            break
                        send(chunk)
                except (OSError, EOFError):
                    pass
                finally:
                    stream.close()

            incoming = threading.Thread(target=input_pump, daemon=True)
            outgoing = threading.Thread(
                target=output_pump, args=(process.stdout, channel.sendall), daemon=True
            )
            errors = threading.Thread(
                target=output_pump,
                args=(process.stderr, channel.send_stderr),
                daemon=True,
            )
            for thread in (incoming, outgoing, errors):
                thread.start()
            code = process.wait(timeout=20)
            outgoing.join(2)
            errors.join(2)
            channel.send_exit_status(code)
            channel.shutdown_write()
            time.sleep(0.05)
        except (paramiko.SSHException, EOFError, OSError) as error:
            if not self.stop.is_set():
                self.errors.append(type(error).__name__)
        finally:
            if process is not None and process.poll() is None:
                process.kill()
                process.wait(5)
            if channel is not None:
                channel.close()
            transport.close()

    def close(self):
        self.stop.set()
        self.socket.close()
        for transport in self.transports:
            transport.close()
        for process in self.processes:
            if process.poll() is None:
                process.terminate()
                process.wait(5)
        self.thread.join(3)
        for thread in self.children:
            thread.join(3)
        assert not self.thread.is_alive()
        assert all(not thread.is_alive() for thread in self.children)
        assert all(process.poll() is not None for process in self.processes)


def _app(stack, asset_id):
    app = create_git_connector_app()
    app.soar_client.client.close()
    app.soar_client.update_client(
        SOARClientAuth(base_url="http://127.0.0.1:1"), asset_id
    )
    stack.callback(app.soar_client.client.close)
    return app


def _invoke(app, name, params, asset):
    app.actions_manager.get_action(name)(params, soar=app.soar_client, asset=asset)
    return app.actions_manager.get_action_results()[-1]


def _commit(repo, contents):
    Path(repo.working_tree_dir, "tracked.txt").write_text(contents)
    repo.index.add(["tracked.txt"])
    repo.index.commit(contents)


@pytest.fixture
def ssh_workspace(state_root, tmp_path, monkeypatch):
    del state_root
    ssh = shutil.which("ssh")
    keygen = shutil.which("ssh-keygen")
    if not ssh or not keygen:
        pytest.skip("Real SSH checks require OpenSSH ssh and ssh-keygen")
    # No user SSH configuration, agent identities or known_hosts files are used.
    launcher_dir = tmp_path / "client-bin"
    launcher_dir.mkdir()
    launcher = launcher_dir / "ssh"
    fixed = [
        ssh,
        "-F",
        os.devnull,
        "-oUserKnownHostsFile=" + os.devnull,
        "-oGlobalKnownHostsFile=" + os.devnull,
        "-oBatchMode=yes",
        "-oIdentitiesOnly=yes",
        "-oIdentityAgent=none",
        "-oIdentityFile=" + os.devnull,
    ]
    launcher.write_text("#!/bin/sh\nexec " + shlex.join(fixed) + ' "$@"\n')
    launcher.chmod(0o700)
    monkeypatch.setenv("PATH", str(launcher_dir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("PHANTOM_HOME", str(tmp_path / "home with spaces"))
    monkeypatch.setenv("SPLUNK_DATA", str(tmp_path / "broker with spaces"))
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file:ssh")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    root = app_state_dir()
    root.mkdir(parents=True)
    keys = {}
    for asset_id in ("101", "202"):
        key = root / f".ssh-{asset_id}" / "id_rsa"
        key.parent.mkdir(mode=0o700)
        subprocess.run(
            [keygen, "-q", "-t", "rsa", "-b", "2048", "-N", "", "-f", str(key)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        keys[asset_id] = key
    host = tmp_path / "host_identity"
    subprocess.run(
        [keygen, "-q", "-t", "ed25519", "-N", "", "-f", str(host)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    authorized = tmp_path / "authorized_keys"
    authorized.write_text("restrict " + Path(str(keys["101"]) + ".pub").read_text())
    remote = git.Repo.init(tmp_path / "remote.git", bare=True, initial_branch="main")
    repo = git.Repo.init(root / "checkout", initial_branch="main")
    with repo.config_writer() as writer:
        writer.set_value("user", "name", "SSH regression")
        writer.set_value("user", "email", "ssh-test@example.invalid")
    _commit(repo, "initial")
    server = GitSSHServer(
        host, authorized, Path(str(keys["202"]) + ".pub"), remote.git_dir
    )
    with ExitStack() as stack:
        stack.callback(server.close)
        url = f"ssh://{pwd.getpwuid(os.getuid()).pw_name}@127.0.0.1:{server.port}{remote.git_dir}"
        repo.create_remote("origin", url)
        command_a = shlex.join(
            ["ssh", "-oStrictHostKeyChecking=no", "-i", str(keys["101"])]
        )
        command_b = shlex.join(
            ["ssh", "-oStrictHostKeyChecking=no", "-i", str(keys["202"])]
        )
        repo.git.push(
            "-u",
            "origin",
            "main",
            env={"GIT_SSH_COMMAND": command_a, "GIT_SSH_VARIANT": "ssh"},
        )
        a = _app(stack, "101")
        b = _app(stack, "202")
        yield SimpleNamespace(
            repo=repo,
            remote=remote,
            server=server,
            root=root,
            url=url,
            a=a,
            b=b,
            command_a=command_a,
            command_b=command_b,
        )


@pytest.mark.parametrize("set_upstream", [False, True])
def test_repo_only_push_uses_B_key_despite_inherited_A(
    ssh_workspace, monkeypatch, set_upstream
):
    lab = ssh_workspace
    monkeypatch.setenv("GIT_SSH_COMMAND", lab.command_a)
    assert _invoke(
        lab.a, "git_status", Params(), Asset(repo_uri=lab.url, repo_name="checkout")
    ).get_status()
    assert os.environ["GIT_SSH_COMMAND"] == lab.command_a
    _commit(lab.repo, "asset B commit")
    previous = lab.remote.commit("main").hexsha
    offset = len(lab.server.events)
    params = GitPushParams(set_upstream=set_upstream)
    asset = Asset(repo_name="checkout", branch_name="main")
    result = _invoke(lab.b, "git_push", params, asset)
    assert not result.get_status()
    assert lab.remote.commit("main").hexsha == previous
    assert any(e.get("identity") == "B" for e in lab.server.events[offset:])
    assert not any(
        e["type"] == "authenticated_exec" for e in lab.server.events[offset:]
    )
    lab.server.authorized = {lab.server.denied}
    offset = len(lab.server.events)
    assert _invoke(lab.b, "git_push", params, asset).get_status()
    assert any(
        e["type"] == "authenticated_exec" and e["identity"] == "B"
        for e in lab.server.events[offset:]
    )
    assert lab.remote.commit("main").hexsha == lab.repo.head.commit.hexsha
    assert os.environ["GIT_SSH_COMMAND"] == lab.command_a


def test_overlapping_commit_push_keeps_A_key(ssh_workspace, tmp_path, monkeypatch):
    lab = ssh_workspace
    monkeypatch.setenv("GIT_SSH_COMMAND", lab.command_b)
    ready, release = tmp_path / "ready", tmp_path / "release"
    hook = Path(lab.repo.git_dir) / "hooks/pre-commit"
    hook.write_text(
        "#!"
        + sys.executable
        + "\nimport time\nfrom pathlib import Path\n"
        + f"Path({str(ready)!r}).touch()\n"
        + "deadline=time.monotonic()+15\n"
        + f"while not Path({str(release)!r}).exists():\n"
        + "    if time.monotonic()>deadline: raise SystemExit(1)\n"
        + "    time.sleep(.02)\n"
    )
    hook.chmod(0o700)
    Path(lab.repo.working_tree_dir, "tracked.txt").write_text("overlapping A commit")
    lab.repo.index.add(["tracked.txt"])
    offset = len(lab.server.events)
    asset_a = Asset(repo_uri=lab.url, repo_name="checkout", branch_name="main")
    asset_b = Asset(repo_uri=lab.url, repo_name="checkout", branch_name="main")
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            _invoke,
            lab.a,
            "git_commit",
            GitCommitParams(message="overlap", push=True),
            asset_a,
        )
        try:
            deadline = time.monotonic() + 15
            while not ready.exists():
                assert time.monotonic() < deadline
                time.sleep(0.02)
            assert _invoke(lab.b, "git_status", Params(), asset_b).get_status()
        finally:
            release.touch()
        result = future.result(timeout=20)
    assert result.get_status()
    assert lab.repo.head.commit.hexsha == lab.remote.commit("main").hexsha
    assert any(
        e["type"] == "authenticated_exec" and e["identity"] == "A"
        for e in lab.server.events[offset:]
    )
    assert not any(e.get("identity") == "B" for e in lab.server.events[offset:])
    assert os.environ["GIT_SSH_COMMAND"] == lab.command_b


@pytest.mark.parametrize(
    "operation", ["clone", "pull", "poll_clone", "poll_pull", "connectivity"]
)
def test_other_remote_operations_use_A_key(ssh_workspace, monkeypatch, operation):
    lab = ssh_workspace
    monkeypatch.setenv("GIT_SSH_COMMAND", lab.command_b)
    if operation in {"pull", "poll_pull"}:
        seed = git.Repo.clone_from(lab.remote.git_dir, lab.root / "seed")
        with seed.config_writer() as writer:
            writer.set_value("user", "name", "SSH regression")
            writer.set_value("user", "email", "ssh-test@example.invalid")
        _commit(seed, "remote advance")
        seed.git.push("origin", "main")
    offset = len(lab.server.events)
    asset = Asset(repo_uri=lab.url, repo_name="checkout", branch_name="main")
    if operation == "clone":
        asset.repo_name = "cloned"
        assert _invoke(
            lab.a, "clone_repo", CloneRepoParams(branch="main"), asset
        ).get_status()
        checkout = git.Repo(lab.root / "cloned")
    elif operation == "pull":
        # A repo-name-only Pull must recover the saved URI and use A's key.
        asset.repo_uri = None
        assert _invoke(lab.a, "git_pull", Params(), asset).get_status()
        checkout = lab.repo
    elif operation in {"poll_clone", "poll_pull"}:
        if operation == "poll_clone":
            asset.repo_name = "polled"
        assert _invoke(
            lab.a, "on_poll", GitPollParams(branch="main"), asset
        ).get_status()
        checkout = git.Repo(lab.root / asset.repo_name)
    else:
        run_test_connectivity(lab.a.soar_client, asset)
        checkout = lab.repo
    assert checkout.head.commit.hexsha == lab.remote.commit("main").hexsha
    assert any(
        e["type"] == "authenticated_exec" and e["identity"] == "A"
        for e in lab.server.events[offset:]
    )
    assert not any(e.get("identity") == "B" for e in lab.server.events[offset:])
    assert os.environ["GIT_SSH_COMMAND"] == lab.command_b


@pytest.mark.parametrize("inherit", [False, True])
def test_separate_worker_uses_B_key(ssh_workspace, monkeypatch, inherit):
    lab = ssh_workspace
    _commit(lab.repo, "child B commit")
    lab.server.authorized = {lab.server.denied}
    monkeypatch.setenv("GIT_SSH_COMMAND", lab.command_a)
    environment = dict(os.environ)
    if not inherit:
        environment.pop("GIT_SSH_COMMAND", None)
    worker = subprocess.run(
        [sys.executable, __file__, "worker"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert worker.returncode == 0
    assert json.loads(worker.stdout.strip().splitlines()[-1])["success"]
    assert lab.repo.head.commit.hexsha == lab.remote.commit("main").hexsha
    assert os.environ["GIT_SSH_COMMAND"] == lab.command_a


if __name__ == "__main__" and sys.argv[1:] == ["worker"]:
    with ExitStack() as worker_stack:
        worker_app = _app(worker_stack, "202")
        worker_result = _invoke(
            worker_app,
            "git_push",
            GitPushParams(),
            Asset(repo_name="checkout", branch_name="main"),
        )
        print(json.dumps({"success": worker_result.get_status()}))
