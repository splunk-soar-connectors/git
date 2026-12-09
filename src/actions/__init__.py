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
"""Register ordinary Git connector actions and their published metadata."""

from soar_sdk.app import App
from soar_sdk.action_results import ActionOutput

from .add_file import AddFileOutput, AddFileParams, add_file
from .branch import GitCheckoutOutput, GitCheckoutParams, git_checkout
from .clone_repo import CloneRepoOutput, CloneRepoParams, clone_repo
from .commit import GitCommitOutput, GitCommitParams, git_commit
from .delete_clone import DeleteRepoOutput, DeleteRepoParams, delete_clone
from .delete_file import DeleteFileOutput, DeleteFileParams, delete_file
from .get_file import GetFileOutput, GetFileParams, get_file
from .run_git_command import RunGitCommandOutput, RunGitCommandParams, run_git_command
from .rename_file import RenameFileOutput, RenameFileParams, rename_file
from .list_files import ListFilesOutput, ListFilesParams, ListFilesSummary, list_files
from .list_repos import ListReposOutput, ListReposSummary, list_repos
from .pull import GitPullOutput, git_pull
from .push import GitPushOutput, GitPushParams, git_push
from .ssh import ConfigureSshParams, ConfigureSshSummary, configure_ssh
from .status import GitStatusOutput, GitStatusSummary, git_status
from .update_file import UpdateFileOutput, UpdateFileParams, update_file


def register_actions(app: App) -> App:
    app.register_action(
        configure_ssh,
        description="Create an RSA Key pair for SSH connectivity",
        action_type="generic",
        read_only=False,
        verbose="This action will generate a new RSA key pair to enable connecting via SSH. It will return the public key, which you should add to the repo that you wish to connect to.",
        params_class=ConfigureSshParams,
        # SDK 8 requires an ActionOutput schema; this handler returns ActionResult.
        output_class=ActionOutput,
        summary_type=ConfigureSshSummary,
        render_as="table",
    )
    app.register_action(
        list_repos,
        description="List repos configured/pulled",
        action_type="investigate",
        output_class=ListReposOutput,
        summary_type=ListReposSummary,
        read_only=True,
        render_as="table",
    )
    app.register_action(
        update_file,
        description="Update (overwrite) contents of a file in the working directory",
        action_type="generic",
        read_only=False,
        verbose="This action will overwrite the contents of the existing file with the specified input in the local working directory.<br>If <b>vault_id</b> is specified the contents are overwritten from the file in the vault, else from the data in the <b>contents</b> parameter. The <b>contents</b> parameter can only contain textual data.",
        params_class=UpdateFileParams,
        output_class=UpdateFileOutput,
        render_as="table",
    )
    app.register_action(
        git_status,
        description="Get the result of git status",
        action_type="investigate",
        output_class=GitStatusOutput,
        summary_type=GitStatusSummary,
        read_only=True,
        render_as="table",
    )
    app.register_action(
        git_checkout,
        description="Checks out the provided branch in the local repository. Creates branch if it does not exist",
        action_type="generic",
        read_only=False,
        params_class=GitCheckoutParams,
        output_class=GitCheckoutOutput,
        render_as="table",
    )
    app.register_action(
        delete_file,
        description="Delete a file from the local working directory",
        action_type="generic",
        read_only=False,
        params_class=DeleteFileParams,
        output_class=DeleteFileOutput,
        render_as="table",
    )
    app.register_action(
        add_file,
        description="Create a file in the local working directory",
        action_type="generic",
        read_only=False,
        verbose="This action will create in the working directory a file with the specified input data.<br>If <b>vault_id</b> is specified the contents are picked from the file in the vault, else from the data in the <b>contents</b> parameter. The <b>contents</b> parameter can only contain textual data.",
        params_class=AddFileParams,
        output_class=AddFileOutput,
        render_as="table",
    )
    app.register_action(
        git_commit,
        description="Commit changes",
        action_type="generic",
        read_only=False,
        params_class=GitCommitParams,
        output_class=GitCommitOutput,
        render_as="table",
    )
    app.register_action(
        git_push,
        description="Push commits to the remote server",
        action_type="generic",
        read_only=False,
        params_class=GitPushParams,
        output_class=GitPushOutput,
        render_as="table",
    )
    app.register_action(
        git_pull,
        description="Pull the repo",
        action_type="investigate",
        output_class=GitPullOutput,
        read_only=True,
        render_as="table",
    )
    app.register_action(
        delete_clone,
        identifier="delete_clone",
        name="delete repo",
        description="Delete a cloned repository",
        action_type="generic",
        read_only=False,
        params_class=DeleteRepoParams,
        output_class=DeleteRepoOutput,
        render_as="table",
    )
    app.register_action(
        clone_repo,
        description="Clone the repo",
        action_type="investigate",
        params_class=CloneRepoParams,
        output_class=CloneRepoOutput,
        read_only=True,
        render_as="table",
    )
    app.register_action(
        list_files,
        description="List files and directories in a local repository",
        verbose="Lists local tracked and untracked entries, excluding Git metadata and paths outside the repository. Regex filtering matches entry names. Directory entries have tracked=false because Git tracks files. Regex evaluation has a one-second total matching budget; exceeding it fails the action.",
        action_type="investigate",
        read_only=True,
        params_class=ListFilesParams,
        output_class=ListFilesOutput,
        summary_type=ListFilesSummary,
        render_as="table",
    )
    app.register_action(
        get_file,
        description="Retrieve a local repository file as text or save it to the vault",
        verbose="Returns UTF-8 text with any UTF-8 BOM removed. Files containing NUL bytes or invalid UTF-8 are saved to the vault automatically. save_to_vault also saves text files, preserving their original bytes. vault_filename overrides the vault display name.",
        action_type="investigate",
        read_only=True,
        params_class=GetFileParams,
        output_class=GetFileOutput,
        render_as="table",
    )
    app.register_action(
        rename_file,
        description="Rename or move a tracked file in a local repository and stage the change",
        verbose="Moves a tracked file using git mv. Creates missing destination directories. The destination must not exist and both paths must remain within the repository. Git metadata cannot be renamed.",
        action_type="generic",
        read_only=False,
        params_class=RenameFileParams,
        output_class=RenameFileOutput,
        render_as="table",
    )
    app.register_action(
        run_git_command,
        description="Run an approved read-only Git query",
        verbose="Supports status, log, show, diff, ls-files, and ls-remote with command-specific argument allowlists. Pass arguments as a JSON array; literal checkout paths must follow --. Local commands reuse shared checkouts. ls-remote queries only the asset URL using current asset credentials or its configured SSH key. No caller URLs, configuration, shell, or environment overrides are accepted. History is limited to 100 entries (20 by default), execution to 60 seconds, and combined output to 1 MiB. Exceeding a limit fails and discards incomplete output. No recursive submodule queries, paging, external diff/text conversion, or configured clean filters are run.",
        action_type="investigate",
        read_only=True,
        params_class=RunGitCommandParams,
        output_class=RunGitCommandOutput,
        render_as="table",
    )
    return app
