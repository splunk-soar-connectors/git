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
"""Small shared auth, path, and repository helpers for Git actions."""

from __future__ import annotations

import ast
import os
import re
import shlex
import urllib.parse
from dataclasses import dataclass, field, replace
from pathlib import Path

import git
from soar_sdk.apis.vault import Vault

from .state import app_state_dir, contained_path

AUTH_REQUIRED = "Username and password are required in case of http(s) URI"


class GitRepositoryError(Exception):
    """Repository lookup failed; translated by the SDK-facing action."""


@dataclass
class GitConfig:
    repo_uri: str | None
    repo_name: str | None
    branch_name: str
    asset_id: str
    state_dir: Path = field(default_factory=app_state_dir)
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    access_token: str | None = field(default=None, repr=False)
    ssh: bool = False


def build_git_config(
    *,
    repo_uri: str | None,
    repo_name: str | None,
    branch_name: str | None,
    username: str | None,
    password: str | None,
    access_token: str | None,
    asset_id: str,
    repo_url: str | None = None,
    branch: str | None = None,
) -> GitConfig:
    if http_proxy := os.environ.get("HTTP_PROXY"):
        os.environ["http_proxy"] = http_proxy
    if https_proxy := os.environ.get("HTTPS_PROXY"):
        os.environ["https_proxy"] = https_proxy
    return GitConfig(
        repo_uri=repo_url or repo_uri,
        repo_name=repo_name,
        branch_name=branch or branch_name or "master",
        username=username,
        password=password,
        access_token=access_token,
        asset_id=asset_id,
    )


def authenticated_remote(config: GitConfig) -> str:
    """Build a remote URL without changing the process's SSH environment."""
    uri = config.repo_uri
    if not uri:
        raise ValueError("You must provide valid repo URI.")
    if uri.startswith("http"):
        parsed = urllib.parse.urlparse(uri)
        netloc = parsed.netloc.rsplit("@", 1)[-1]
        if config.access_token:
            auth = "x-token-auth:" + urllib.parse.quote_plus(config.access_token)
        elif config.username and config.password:
            auth = f"{config.username}:{urllib.parse.quote_plus(config.password)}"
        else:
            auth = None
        remote = f"{parsed.scheme}://{auth}@{netloc}{parsed.path}" if auth else uri
    else:
        config.ssh = True
        remote = uri
    remote = remote.rstrip("/")
    if not config.repo_name:
        config.repo_name = repository_name(remote, config.branch_name)
    return remote


def repository_name(uri: str, branch: str) -> str:
    """Derive the legacy checkout name without preparing authentication."""
    tail = urllib.parse.quote(uri.rstrip("/"), safe=":/?#[]@!$&'()*,;=").rsplit("/", 1)[
        -1
    ]
    tail = tail[:-4] if tail.endswith(".git") else tail
    return f"{tail}_{branch}"


def git_transport_environment(config: GitConfig) -> dict[str, str]:
    """Select this asset's SSH key for a Git child, including saved SSH remotes."""
    key = contained_path(config.state_dir, f".ssh-{config.asset_id}") / "id_rsa"
    return {
        "GIT_SSH_COMMAND": shlex.join(
            ["ssh", "-oStrictHostKeyChecking=no", "-i", str(key)]
        ),
        "GIT_SSH_VARIANT": "ssh",
    }


def repository_path(config: GitConfig) -> Path:
    try:
        if not config.repo_name and config.repo_uri:
            config.repo_name = repository_name(config.repo_uri, config.branch_name)
        if not config.repo_name:
            raise ValueError("Repository name is unavailable")
        return contained_path(config.state_dir, config.repo_name)
    except Exception as exc:
        raise ValueError("You must provide valid repo URI.") from exc


def open_repository(config: GitConfig) -> git.Repo:
    path = repository_path(config)
    try:
        return git.Repo(path)
    except git.exc.InvalidGitRepositoryError as exc:
        raise GitRepositoryError(f"Directory is not a git repository: {exc}") from exc
    except git.exc.NoSuchPathError as exc:
        raise GitRepositoryError(f"Repository is not available: {exc}") from exc
    except Exception as exc:
        raise GitRepositoryError(f"Error while verifying the repo: {exc}") from exc


def current_branch(repo: git.Repo, fallback: str) -> str:
    try:
        name = repo.git.rev_parse("--abbrev-ref", "HEAD").strip()
        return name or fallback
    except Exception:
        return fallback


def file_bytes(
    vault: Vault, vault_id: str | None, contents: str | None, *, container_id: int
) -> bytes:
    data: str | bytes = contents or ""
    if vault_id:
        attachments = vault.get_attachment(vault_id=vault_id, container_id=container_id)
        if not attachments:
            raise ValueError("Unable to get vault file")
        with attachments[0].open("rb") as source:
            vault_data = source.read()
        data = vault_data
    if isinstance(data, str):
        try:
            data = ast.literal_eval(f'"{data}"').encode()
        except Exception:
            data = data.encode()
    return data


def remote_auth_environment(
    repo: git.Repo, config: GitConfig, *, include_push_urls: bool = True
) -> dict[str, str]:
    """Rewrite saved HTTP destinations with current credentials for one command.

    Git still chooses the remote, fetch/push URLs, refspecs and upstream itself. Exact
    URL rewrites avoid persisting secrets or turning a named upstream into a URL.
    Pass config through the subprocess environment so credentials do not enter
    GitPython's command-line diagnostics or debug logs.
    SSH and file transports retain their existing behavior.
    """
    overrides = {}
    count = int(
        repo.git.environment().get(
            "GIT_CONFIG_COUNT", os.environ.get("GIT_CONFIG_COUNT", "0")
        )
    )
    with repo.config_reader() as reader:
        for section in reader.sections():
            if not section.startswith('remote "'):
                continue
            for option in ("url", "pushurl") if include_push_urls else ("url",):
                if not reader.has_option(section, option):
                    continue
                for saved in reader.get_values(section, option):
                    parsed = urllib.parse.urlsplit(saved)
                    if parsed.scheme not in {"http", "https"}:
                        continue
                    clean = urllib.parse.urlunsplit(
                        parsed._replace(netloc=parsed.netloc.rsplit("@", 1)[-1])
                    )
                    current = authenticated_remote(
                        replace(
                            config,
                            repo_uri=clean,
                            username=urllib.parse.quote(config.username, safe="")
                            if config.username
                            else None,
                        )
                    )
                    if current != saved:
                        overrides[f"GIT_CONFIG_KEY_{count}"] = (
                            f"url.{current}.insteadOf"
                        )
                        overrides[f"GIT_CONFIG_VALUE_{count}"] = saved
                        count += 1
    if overrides:
        overrides["GIT_CONFIG_COUNT"] = str(count)
    return overrides


def push_error_message(exc: Exception) -> str:
    """Classify Git push diagnostics without owning action or recovery logic."""
    # Remote diagnostics can contain credential-bearing URLs.
    message = re.sub(r"(https?://)[^\s/@]+@", r"\1***@", str(exc))
    if "You may want to first integrate the remote changes" in message:
        return "Latest changes are not available in local repo. You may want to do a git pull first before pushing again."
    if "Invalid username or password" in message:
        return "Authentication failed"
    return f"Error while pushing the repository to remote server: {message}"
