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
"""Polling contract and SDK execution using real temporary Git repositories."""

from pathlib import Path

import git
import pytest

from soar_sdk.action_results import ActionResult

from src.app import create_git_connector_app
from src.asset import Asset
from src.polling import GitPollParams, on_poll


@pytest.fixture
def feature_remote(local_remote):
    remote, seed = local_remote
    seed.git.checkout("-b", "feature")
    Path(seed.working_tree_dir, "feature.txt").write_text("feature branch")
    seed.index.add(["feature.txt"])
    seed.index.commit("feature commit")
    seed.git.push("-u", "origin", "feature")
    return remote, seed


def test_registered_poll_clones_and_pulls_with_repository_and_branch_overrides(
    state_root, feature_remote, soar, tmp_path
):
    remote, seed = feature_remote
    other = git.Repo.init(tmp_path / "other.git", bare=True)
    asset = Asset(repo_uri=Path(other.git_dir).as_uri(), branch_name="missing")
    original = asset.model_dump()
    params = GitPollParams(repo_url=Path(remote.git_dir).as_uri(), branch="feature")
    app = create_git_connector_app()
    try:
        handler = app.actions_manager.get_action("on_poll")
        assert handler(params, soar=soar, asset=asset)
        checkout = git.Repo(state_root / "remote_feature")
        assert checkout.active_branch.name == "feature"
        assert checkout.remote().url == Path(remote.git_dir).as_uri()
        assert (
            Path(checkout.working_tree_dir, "feature.txt").read_text()
            == "feature branch"
        )
        assert app.actions_manager.get_action_results()[-1].get_data() == []
        initial_commit = checkout.head.commit.hexsha

        Path(seed.working_tree_dir, "later.txt").write_text("new upstream content")
        seed.index.add(["later.txt"])
        seed.index.commit("upstream change")
        seed.git.push()
        assert handler(params, soar=soar, asset=asset)
        assert (
            Path(checkout.working_tree_dir, "later.txt").read_text()
            == "new upstream content"
        )
        assert checkout.head.commit.hexsha != initial_commit
        assert checkout.head.commit.hexsha == remote.commit("feature").hexsha
        assert asset.model_dump() == original
        assert not (state_root / "other_missing").exists()
    finally:
        app.soar_client.client.close()


def test_poll_explicit_main_branch_overrides_asset(state_root, feature_remote, soar):
    remote, _ = feature_remote
    asset = Asset(repo_uri=Path(remote.git_dir).as_uri(), branch_name="feature")
    assert on_poll(GitPollParams(branch="main"), soar, asset).get_data() == []
    checkout = git.Repo(state_root / "remote_main")
    assert checkout.active_branch.name == "main"
    assert not Path(checkout.working_tree_dir, "feature.txt").exists()
    assert asset.branch_name == "feature"


@pytest.mark.parametrize(
    "overrides", [{}, {"repo_url": "", "branch": None}, {"repo_url": "", "branch": ""}]
)
def test_poll_empty_overrides_fall_back_to_asset(
    state_root, feature_remote, soar, overrides
):
    remote, _ = feature_remote
    asset = Asset(
        repo_uri=Path(remote.git_dir).as_uri(),
        repo_name="asset-checkout",
        branch_name="feature",
    )
    original = asset.model_dump()
    assert on_poll(GitPollParams(**overrides), soar, asset).get_data() == []
    checkout = git.Repo(state_root / "asset-checkout")
    assert checkout.active_branch.name == "feature"
    assert Path(checkout.working_tree_dir, "feature.txt").exists()
    assert asset.model_dump() == original


def test_registered_poll_reports_clone_failure_for_missing_override_branch(
    state_root, local_remote, soar
):
    remote, _ = local_remote
    asset = Asset(repo_uri=Path(remote.git_dir).as_uri(), branch_name="main")
    app = create_git_connector_app()
    try:
        handler = app.actions_manager.get_action("on_poll")
        assert not handler(GitPollParams(branch="missing"), soar=soar, asset=asset)
        result = app.actions_manager.get_action_results()[-1]
        assert not result.get_status()
        assert "Branch name is invalid/incorrect" in result.get_message()
        assert not (state_root / "remote_main").exists()
    finally:
        app.soar_client.client.close()


def test_poll_propagates_pull_conflict_without_replacing_checkout(
    state_root, local_remote, soar
):
    remote, seed = local_remote
    asset = Asset(
        repo_uri=Path(remote.git_dir).as_uri(), repo_name="checkout", branch_name="main"
    )
    params = GitPollParams()
    on_poll(params, soar, asset)
    checkout = git.Repo(state_root / "checkout")
    with checkout.config_writer() as writer:
        writer.set_value("user", "name", "Local Poll Test")
        writer.set_value("user", "email", "poll-test@example.invalid")
        writer.set_value("pull", "rebase", False)
    Path(checkout.working_tree_dir, "seed.txt").write_text("local change")
    checkout.index.add(["seed.txt"])
    local_commit = checkout.index.commit("local edit").hexsha
    Path(seed.working_tree_dir, "seed.txt").write_text("remote change")
    seed.index.add(["seed.txt"])
    seed.index.commit("upstream edit")
    seed.git.push("origin", "main")

    result = on_poll(params, soar, asset)
    assert isinstance(result, ActionResult)
    assert result.get_status() is False
    assert "Error while pulling the repository" in result.get_message()
    assert checkout.head.commit.hexsha == local_commit
    assert checkout.index.unmerged_blobs()


@pytest.mark.parametrize("operation", ["clone", "pull"])
def test_registered_poll_does_not_export_internal_summary(
    state_root, local_remote, soar, operation
):
    remote, seed = local_remote
    asset = Asset(
        repo_uri=Path(remote.git_dir).as_uri(),
        repo_name="poll-summary",
        branch_name="main",
    )
    app = create_git_connector_app()
    try:
        handler = app.actions_manager.get_action("on_poll")
        params = GitPollParams(branch="main")
        if operation == "pull":
            assert handler(params, soar=soar, asset=asset)
            Path(seed.working_tree_dir, "pulled.txt").write_text("new remote content")
            seed.index.add(["pulled.txt"])
            seed.index.commit("advance remote")
            seed.git.push("origin", "main")
        assert handler(params, soar=soar, asset=asset)
        result = app.actions_manager.get_action_results()[-1]
        assert result.get_status() is True
        assert result.get_data() == []
        assert result.get_summary() == {}
        checkout = git.Repo(state_root / "poll-summary")
        assert checkout.head.commit.hexsha == remote.commit("main").hexsha
        if operation == "pull":
            assert (
                Path(checkout.working_tree_dir, "pulled.txt").read_text()
                == "new remote content"
            )
            assert result.get_summary() == {}
    finally:
        app.soar_client.client.close()


@pytest.mark.parametrize("mismatch", ["repository", "branch", "upstream"])
def test_poll_rejects_existing_checkout_mismatch_without_fetching(
    state_root, feature_remote, soar, tmp_path, mismatch
):
    remote, seed = feature_remote
    asset = Asset(
        repo_uri=Path(remote.git_dir).as_uri(), repo_name="fixed", branch_name="main"
    )
    assert on_poll(GitPollParams(), soar, asset).get_status()
    checkout = git.Repo(state_root / "fixed")
    initial = checkout.head.commit.hexsha
    if mismatch == "repository":
        other = git.Repo.init(tmp_path / "other.git", bare=True)
        parameters = GitPollParams(repo_url=Path(other.git_dir).as_uri(), branch="main")
    elif mismatch == "branch":
        parameters = GitPollParams(branch="feature")
    else:
        # A wrong tracking branch must not override the requested main branch.
        checkout.git.config("branch.main.merge", "refs/heads/feature")
        Path(seed.working_tree_dir, "feature-only.txt").write_text("not main")
        seed.index.add(["feature-only.txt"])
        seed.index.commit("advance feature")
        seed.git.push()
        result = on_poll(GitPollParams(), soar, asset)
        assert result.get_status()
        assert checkout.head.commit.hexsha == initial
        assert not Path(checkout.working_tree_dir, "feature-only.txt").exists()
        return
    result = on_poll(parameters, soar, asset)
    assert result.get_status() is False
    assert "does not match" in result.get_message()
    assert result.get_param() == parameters.model_dump()
    assert checkout.head.commit.hexsha == initial
    assert checkout.remote().url == Path(remote.git_dir).as_uri()
