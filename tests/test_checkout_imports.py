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
"""Exercise SDK discovery and GitPython together in real checkout directories."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("checkout_name", ["git", "sdk_git_checkout"])
def test_sdk_discovery_preserves_gitpython(tmp_path, checkout_name):
    source = Path(__file__).resolve().parents[1]
    checkout = tmp_path / checkout_name
    checkout.mkdir()
    shutil.copytree(
        source / "src",
        checkout / "src",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    for filename in ("__init__.py", "pyproject.toml", "uv.lock"):
        shutil.copy2(source / filename, checkout / filename)

    # Use a fresh interpreter, just like the SDK CLI, rather than pytest's
    # existing GitPython import. All Git remotes below are local bare repos.
    script = """
import json
from pathlib import Path

from soar_sdk.cli.manifests.processors import ManifestProcessor

processor = ManifestProcessor("manifest.json")
manifest = processor.build().to_json_manifest()
assert manifest["main_module"] == "src.app:app"
assert len(manifest["actions"]) == 17

import git

assert git.GIT_OK
assert git.__version__ == "3.1.59"
assert git.__file__.endswith("site-packages/git/__init__.py")
assert git.exc.InvalidGitRepositoryError

root = Path.cwd() / "repositories"
root.mkdir()
remote = git.Repo.init(root / "remote.git", bare=True)
first = git.Repo.clone_from(remote.git_dir, root / "first")
first.git.checkout("-b", "main")

def commit_file(repo, name):
    with repo.config_writer() as config:
        config.set_value("user", "name", "Local SDK test")
        config.set_value("user", "email", "sdk-test@example.invalid")
    Path(repo.working_tree_dir, name).write_text(name)
    repo.index.add([name])
    repo.index.commit(name)

commit_file(first, "first.txt")
first.git.push("--set-upstream", "origin", "main")
second = git.Repo.clone_from(remote.git_dir, root / "second", branch="main")
commit_file(second, "second.txt")
second.git.push()
first.git.pull("--ff-only")
assert Path(first.working_tree_dir, "second.txt").read_text() == "second.txt"
assert not first.is_dirty()
assert first.active_branch.name == "main"
print(json.dumps({"actions": len(manifest["actions"]), "git_operations": "passed"}))
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=checkout,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout.splitlines()[-1]) == {
        "actions": 17,
        "git_operations": "passed",
    }
