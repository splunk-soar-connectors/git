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
"""Local integration fixtures using real SDK objects and Git working trees."""

from pathlib import Path

import git
import pytest
from soar_sdk.app_client import AppClient

from src.asset import Asset
from src.state import app_state_dir


@pytest.fixture
def soar():
    client = AppClient()
    try:
        yield client
    finally:
        client.client.close()


@pytest.fixture(params=["onprem", "broker"])
def state_root(tmp_path, monkeypatch, request):
    # Environment isolation only: the connector still resolves its real state path.
    monkeypatch.setenv("PHANTOM_HOME", str(tmp_path / "phantom"))
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    if request.param == "broker":
        monkeypatch.setenv("PHANTOM_IS_ONPREM_BROKER_INSTALL", "1")
        monkeypatch.setenv("SPLUNK_DATA", str(tmp_path / "broker-data"))
    else:
        monkeypatch.delenv("PHANTOM_IS_ONPREM_BROKER_INSTALL", raising=False)
    root = app_state_dir()
    if request.param == "broker":
        assert root.is_relative_to(tmp_path / "broker-data")
        assert not root.is_relative_to(tmp_path / "phantom")
    root.mkdir(parents=True)
    return root


@pytest.fixture
def checkout(state_root):
    path = state_root / "checkout"
    repo = git.Repo.init(path, initial_branch="main")
    with repo.config_writer() as writer:
        writer.set_value("user", "name", "Local Regression Test")
        writer.set_value("user", "email", "local-test@example.invalid")
    (path / "tracked.txt").write_text("initial\n")
    repo.index.add(["tracked.txt"])
    repo.index.commit("initial")
    return repo, Asset(repo_name="checkout", branch_name="main")


@pytest.fixture
def local_remote(tmp_path):
    remote = git.Repo.init(tmp_path / "remote.git", bare=True, initial_branch="main")
    seed = git.Repo.init(tmp_path / "seed", initial_branch="main")
    with seed.config_writer() as writer:
        writer.set_value("user", "name", "Local Regression Test")
        writer.set_value("user", "email", "local-test@example.invalid")
    Path(seed.working_tree_dir, "seed.txt").write_text("seed\n")
    seed.index.add(["seed.txt"])
    seed.index.commit("initial remote")
    origin = seed.create_remote("origin", remote.git_dir)
    origin.push(refspec="main:main")
    return remote, seed
