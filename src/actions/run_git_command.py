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
"""Restricted, bounded Git queries; no caller-selected executable or transport."""

import json
import os
import re
import selectors
import shlex
import signal
import subprocess
import time
from pathlib import Path
from urllib.parse import quote, quote_plus, unquote, urlsplit, urlunsplit

import git
from soar_sdk.abstract import SOARClient
from soar_sdk.action_results import ActionOutput, ActionResult, OutputField
from soar_sdk.params import Param, Params

from ..asset import Asset
from ..git_support import (
    authenticated_remote,
    build_git_config,
    open_repository,
    repository_path,
)
from ..state import contained_path, repository_entry
import contextlib

TIMEOUT_SECONDS = 60
OUTPUT_LIMIT = 1024 * 1024
OPTIONS = {
    "status": {
        "--short",
        "--branch",
        "--porcelain",
        "--porcelain=v1",
        "--untracked-files=no",
        "--untracked-files=normal",
        "--untracked-files=all",
    },
    "log": {
        "--oneline",
        "--stat",
        "--no-merges",
        "--all",
        "--name-only",
        "--name-status",
    },
    "show": {"--oneline", "--stat", "--name-only", "--name-status"},
    "diff": {
        "--stat",
        "--name-only",
        "--name-status",
        "--numstat",
        "--summary",
        "--cached",
        "--staged",
    },
    "ls-files": {
        "--cached",
        "--others",
        "--exclude-standard",
        "--stage",
        "--deleted",
        "--modified",
    },
    "ls-remote": {"--heads", "--tags", "--refs", "--symref"},
}
GIT_OPTIONS = [
    "--no-pager",
    "--no-optional-locks",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.attributesFile=/dev/null",
    "-c",
    "color.ui=false",
    "-c",
    "submodule.recurse=false",
    "-c",
    "diff.ignoreSubmodules=all",
    "-c",
    "maintenance.auto=false",
    "-c",
    "gc.auto=0",
    "-c",
    "credential.helper=",
    "-c",
    "http.followRedirects=false",
]


class RunGitCommandParams(Params):
    repo_name: str | None = Param(
        description="Local checkout name; defaults to the asset repository. Ignored for ls-remote."
    )
    command: str = Param(
        description="Approved read-only Git command", value_list=list(OPTIONS)
    )
    arguments: str = Param(
        description='JSON array of approved arguments, for example ["--oneline", "-n", "10"]. Paths must follow --.',
        default="[]",
    )


class RunGitCommandOutput(ActionOutput):
    repo_name: str = OutputField(column_name="Repo Name")
    command: str = OutputField(column_name="Command")
    exit_code: int = OutputField(column_name="Exit Code")
    stdout: str = OutputField(column_name="Output")
    stderr: str
    truncated: bool = OutputField(column_name="Truncated")


def _arguments(command: str, raw: str, repo_dir: Path | None) -> list[str]:
    if command not in OPTIONS:
        raise ValueError("Unsupported Git command")
    if len(raw.encode()) > 8192:
        raise ValueError("Arguments exceed 8192 bytes")
    try:
        values = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Arguments must be a JSON array of strings") from exc
    if (
        not isinstance(values, list)
        or len(values) > 64
        or any(
            not isinstance(v, str) or not v or len(v) > 1024 or "\0" in v
            for v in values
        )
    ):
        raise ValueError(
            "Arguments must contain at most 64 nonempty strings of at most 1024 characters"
        )
    result, paths, revisions = [], [], []
    after_separator = False
    count = 20
    index = 0
    while index < len(values):
        value = values[index]
        if value == "--" and not after_separator:
            if command == "ls-remote":
                raise ValueError(
                    "ls-remote accepts only the approved ref-selection flags"
                )
            after_separator = True
        elif after_separator:
            repository_entry(repo_dir, value)
            paths.append(f":(literal){value}")
        elif value in OPTIONS[command]:
            result.append(value)
        elif command == "log" and (value == "-n" or value.startswith("--max-count=")):
            if value == "-n":
                index += 1
                value = values[index] if index < len(values) else ""
            else:
                value = value.partition("=")[2]
            if (
                not value.isascii()
                or not value.isdecimal()
                or not 1 <= int(value) <= 100
            ):
                raise ValueError("History count must be between 1 and 100")
            count = int(value)
        elif (
            command in {"log", "show", "diff"}
            and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./~^+-]*", value)
            and ":" not in value
        ):
            revisions.append(value)
        else:
            raise ValueError("Argument is not permitted for this Git command")
        index += 1
    if len(revisions) > (1 if command == "show" else 2):
        raise ValueError("Too many revisions")
    if command in {"log", "show", "diff"}:
        result += ["--no-ext-diff", "--no-textconv", "--no-color"]
    if command == "log":
        result.append(f"--max-count={count}")
    elif command == "show":
        result.append("--max-count=1")
    result += revisions
    if command != "ls-remote":
        result += ["--", *paths]
    return result


def _environment() -> dict[str, str]:
    # Do not inherit Git execution/configuration, tracing, or credential overrides.
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_") and k not in {"SSH_ASKPASS", "SSH_AUTH_SOCK"}
    }
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_ASKPASS="/usr/bin/false",
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_ATTR_NOSYSTEM="1",
    )
    return env


def _execute(
    arguments: list[str],
    cwd: Path,
    env: dict[str, str],
    deadline: float,
    *,
    limit: int = OUTPUT_LIMIT,
) -> tuple[int, str, str, str]:
    """Drain both pipes with a shared byte cap and kill the process group on limits."""
    output = {"stdout": bytearray(), "stderr": bytearray()}
    reason = ""
    # Executable comes from GitPython; all arguments have a fixed/validated owner.
    with subprocess.Popen(  # noqa: S603 - fixed Git executable; command-specific validated arguments
        [git.Git.GIT_PYTHON_GIT_EXECUTABLE, *arguments],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    ) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ, "stdout")
                selector.register(process.stderr, selectors.EVENT_READ, "stderr")
                total = 0
                while selector.get_map() or process.poll() is None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        reason = "Git command exceeded the 60-second timeout; incomplete output was discarded"
                        break
                    for key, _ in selector.select(min(remaining, 0.2)):
                        chunk = os.read(key.fd, min(65536, limit - total + 1))
                        if not chunk:
                            selector.unregister(key.fileobj)
                            key.fileobj.close()
                            continue
                        total += len(chunk)
                        if total > limit:
                            reason = "Git command exceeded the 1 MiB output limit; incomplete output was discarded"
                            break
                        output[key.data].extend(chunk)
                    if reason:
                        break
        finally:
            # Reap an exited parent before signalling its group (macOS can
            # reject killpg for an unreaped zombie). Children retain the group.
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=0.05)
            # Also terminate children that outlive the Git parent or keep pipes open.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except PermissionError:
                # macOS can report EPERM for a group that vanished between
                # poll and killpg. Never tolerate it for a running Git parent.
                if process.poll() is None:
                    raise
            process.wait()
    if reason:
        return process.returncode, "", "", reason
    return (
        process.returncode,
        *(
            output[name].decode("utf-8", errors="replace")
            for name in ("stdout", "stderr")
        ),
        "",
    )


def _remote(config) -> tuple[str, dict[str, str]]:
    uri = (config.repo_uri or "").rstrip("/")
    if any(ord(c) < 32 or ord(c) == 127 for c in unquote(uri)):
        raise ValueError("Invalid asset repository URL")
    parsed = urlsplit(uri)
    if parsed.scheme in {"http", "https"}:
        if not parsed.hostname or parsed.query or parsed.fragment:
            raise ValueError("Invalid asset HTTP(S) repository URL")
        config.repo_uri = urlunsplit(
            parsed._replace(netloc=parsed.netloc.rsplit("@", 1)[-1])
        )
        # The shared helper quotes the password/token. Quote the username too
        # so reserved characters cannot change the configured destination.
        if config.username:
            config.username = quote(config.username, safe="")
        return authenticated_remote(config), {}
    if parsed.scheme == "ssh":
        valid = (
            parsed.hostname
            and not parsed.hostname.startswith("-")
            and parsed.username
            and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", parsed.username)
            and not parsed.password
            and not parsed.query
            and not parsed.fragment
        )
    else:
        valid = re.fullmatch(
            r"[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9_.-]*:.+", uri
        )
    if not valid or "::" in uri or uri.startswith("-"):
        raise ValueError("Only asset HTTP(S) and SSH repository URLs are permitted")
    key = contained_path(config.state_dir, f".ssh-{config.asset_id}") / "id_rsa"
    if (
        not key.resolve().is_relative_to(config.state_dir.resolve())
        or not key.is_file()
    ):
        raise ValueError("Run Configure SSH before querying an SSH repository")
    ssh = shlex.join(
        [
            "ssh",
            "-F",
            os.devnull,
            "-oBatchMode=yes",
            "-oIdentitiesOnly=yes",
            "-oStrictHostKeyChecking=yes",
            "-i",
            str(key),
        ]
    )
    return uri, {"GIT_SSH_COMMAND": ssh, "GIT_SSH_VARIANT": "ssh"}


def _redact(text: str, asset: Asset) -> str:
    for value in (asset.password, asset.access_token):
        if value:
            for encoded in {value, quote(value, safe=""), quote_plus(value)}:
                text = text.replace(encoded, "[REDACTED]")
    return re.sub(r"(https?://)[^\s/@]+@", r"\1[REDACTED]@", text)


def run_git_command(params: RunGitCommandParams, soar: SOARClient, asset: Asset):
    deadline = time.monotonic() + TIMEOUT_SECONDS
    safe_params = {
        k: _redact(v, asset) if isinstance(v, str) else v
        for k, v in params.model_dump().items()
    }
    try:
        config = build_git_config(
            repo_uri=asset.repo_uri,
            repo_name=params.repo_name or asset.repo_name,
            branch_name=asset.branch_name,
            username=asset.username,
            password=asset.password,
            access_token=asset.access_token,
            asset_id=soar.get_asset_id(),
        )
        env = _environment()
        base = list(GIT_OPTIONS)
        if params.command == "ls-remote":
            arguments = _arguments(params.command, params.arguments, None)
            remote, ssh_env = _remote(config)
            env.update(ssh_env)
            # Run outside the checkout: its url.*.insteadOf/SSH settings cannot
            # redirect this credential-bearing request to another destination.
            cwd = Path("/")
            base += [
                "-c",
                "protocol.allow=never",
                "-c",
                "protocol.http.allow=always",
                "-c",
                "protocol.https.allow=always",
                "-c",
                "protocol.ssh.allow=always",
            ]
            command = [*base, "ls-remote", *arguments, "--", remote]
        else:
            if config.repo_uri and not config.repo_name:
                # Derive the legacy checkout name without installing SSH state.
                tail = quote(
                    config.repo_uri.rstrip("/"), safe=":/?#[]@!$&'()*,;="
                ).rsplit("/", 1)[-1]
                tail = tail[:-4] if tail.endswith(".git") else tail
                config.repo_name = f"{tail}_{config.branch_name}"
            cwd = repository_path(config)
            arguments = _arguments(params.command, params.arguments, cwd)
            with open_repository(config) as repo:
                metadata = Path(repo.git_dir).resolve()
                if not metadata.is_relative_to(config.state_dir.resolve()):
                    raise ValueError(
                        "Git metadata must be inside the connector state directory"
                    )
            base += [
                f"--git-dir={metadata}",
                f"--work-tree={cwd}",
                "-c",
                "protocol.allow=never",
            ]
            # Even git diff/status can execute configured clean filters. Disable
            # every configured filter for this invocation without editing config.
            code, names, _, reason = _execute(
                [
                    *base,
                    "config",
                    "--null",
                    "--name-only",
                    "--get-regexp",
                    r"^filter\..*\.(clean|smudge|process|required)$",
                ],
                cwd,
                env,
                deadline,
            )
            if reason or code not in {0, 1}:
                raise ValueError(
                    reason or "Unable to verify repository filter configuration"
                )
            for name in names.split("\0"):
                if name:
                    base += [
                        "-c",
                        f"{name}={'false' if name.endswith('.required') else ''}",
                    ]
            command = [*base, params.command, *arguments]
        code, stdout, stderr, reason = _execute(command, cwd, env, deadline)
        stdout, stderr = _redact(stdout, asset), _redact(stderr, asset)
        if len(stdout.encode()) + len(stderr.encode()) > OUTPUT_LIMIT:
            stdout = stderr = ""
            reason = "Sanitized Git output exceeded the 1 MiB output limit; incomplete output was discarded"
        output = RunGitCommandOutput(
            repo_name=config.repo_name or "",
            command=params.command,
            exit_code=code,
            stdout=stdout,
            stderr=stderr,
            truncated=bool(reason),
        )
        result = ActionResult(
            status=code == 0 and not reason,
            message=reason
            or (
                "Git command completed"
                if code == 0
                else "Git command failed; see the sanitized command output"
            ),
            param=safe_params,
        )
        result.add_data(output.model_dump())
        return result
    except ValueError as exc:
        return ActionResult(
            status=False, message=_redact(str(exc), asset), param=safe_params
        )
    except Exception:
        return ActionResult(
            status=False,
            message="Unable to execute Git command; verify the checkout, asset credentials, and connectivity",
            param=safe_params,
        )
