# Git

Publisher: Splunk <br>
Connector Version: 6.0.1 <br>
Product Vendor: Generic <br>
Product Name: Git <br>
Minimum Product Version: 7.0.0

This app integrates with git and supports common git actions

## Authentication

The connector supports HTTP(S) and SSH repositories.

- **HTTP(S):** Public reads can use an unauthenticated URL. For authenticated access,
  supply a username and password or an access token with the required repository
  permissions. Tokens take precedence over username/password and are sent with
  the username `x-token-auth`; the repository provider must support that form.
  Git Pull, Git Push, and Git Commit with push use current asset credentials
  without updating saved remote URLs.
  See the [GitHub](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens#personal-access-tokens-classic),
  [GitLab](https://docs.gitlab.com/ee/user/profile/personal_access_tokens.html), and
  [Bitbucket](https://support.atlassian.com/bitbucket-cloud/docs/access-tokens/) token documentation.
- **SSH:** Include the SSH username in the URL, for example
  `git@example.com:team/repo.git`. Run **configure ssh**, then register its public
  key with the repository provider. The asset's username, password, and access
  token fields are ignored for SSH. Each Git invocation selects the executing
  asset's SSH key, including when `repo_name` reuses a saved SSH checkout.

To supply an existing private key, place it at
`<state_dir>/.ssh-<asset_id>/id_rsa`, owned by the account running the connector
with permissions `600`.

## Repository storage and compatibility

Checkouts are stored at `<state_dir>/<repo_name>`. The app ID is
`ff116964-86f7-4e29-8763-4462ce0d39a7`.

- **On-prem SOAR:** The platform resolves the state directory, normally
  `${PHANTOM_HOME}/local_data/app_states/<app_id>`.
- **Automation Broker:** State uses
  `${SPLUNK_DATA}/local_data/app_states/<app_id>`; `SPLUNK_DATA` defaults to
  `/splunk_data`. Use the broker's persistent data directory, rather than its
  installation directory.

An explicit `repo_name` selects the checkout folder. Otherwise, the name is
`<repository>_<branch>`, with a trailing `.git` removed from the repository name.
For example, `repo.git` on `main` becomes `repo_main`. Existing folders are not
renamed automatically; use their name explicitly or clone a new checkout.

The SDK app requires Python 3.13 or 3.15 and uses the connectivity identifier
`test_connectivity` instead of `test_asset_connectivity`. List Repos and Git
Status use native SDK tables.

## File handling

All file actions reject Git metadata and paths outside the checkout. List Files,
Get File, and Rename File can select another local checkout using `repo_name`.

- **List Files:** Supports tracked and untracked entries, recursion, entry-type
  filters, and name regex filtering. Patterns are limited to 200 characters and
  a one-second total matching budget; a timeout fails the action.
- **Get File:** Returns UTF-8 text with its BOM removed. Files containing NUL
  bytes or invalid UTF-8 are exported to the vault automatically.
  `save_to_vault` preserves the original bytes, including empty files and BOMs.
- **Rename File:** Moves a tracked file with `git mv` and stages the rename.
  Commit and push separately. Existing destinations are rejected.
- **Add File / Update File:** A supplied vault file takes precedence over inline
  contents, including when the vault file is empty.

SOAR trims leading and trailing whitespace from string parameters. For the
three new file actions, append `/` to protect a path ending in whitespace
(for example, `folder/ name.txt /`), or prefix `./` when the first component
starts with whitespace. Returned paths identify the actual repository entry.

## Run Git Command

Runs read-only `status`, `log`, `show`, `diff`, `ls-files`, or `ls-remote` queries.
`arguments` is a JSON array, for example `["--oneline", "-n", "10"]` for `log`.
Only the command-specific documented flags are accepted. Revisions use ordinary
ref/SHA names and `~`, `^`, or range syntax; object paths (`HEAD:file`) and reflog
selectors are not accepted. Literal checkout paths must follow `--` and cannot
access Git metadata or escape the checkout.

- `status`: `--short`, `--branch`, `--porcelain`, `--porcelain=v1`, and
  `--untracked-files=no|normal|all`.
- `log`: `--oneline`, `--stat`, `--no-merges`, `--all`, `--name-only`,
  `--name-status`, and `-n N` or `--max-count=N` (1–100; default 20).
- `show`: `--oneline`, `--stat`, `--name-only`, and `--name-status`.
- `diff`: `--stat`, `--name-only`, `--name-status`, `--numstat`, `--summary`,
  `--cached`, and `--staged`.
- `ls-files`: `--cached`, `--others`, `--exclude-standard`, `--stage`,
  `--deleted`, and `--modified`.
- `ls-remote`: `--heads`, `--tags`, `--refs`, and `--symref`; it queries only
  the asset's HTTP(S) or SSH URL, using current asset credentials. SSH requires
  an explicit username, the key created by Configure SSH, and a server host key
  already trusted by the SOAR/broker execution account. It ignores
  `repo_name` and needs no local checkout. Redirects are disabled.

Local commands reuse the legacy shared checkout namespace. Commands cannot
change Git configuration, supply a URL/executable/environment, or run external
filters, diff/text conversion, paging, or recursive submodule queries.
Execution has a 60-second deadline and a combined 1 MiB stdout/stderr limit.
Exceeding either limit fails the action and discards incomplete output.
Completed Git failures return their exit code and sanitized output; validation
failures have no data rows. Known asset secrets are redacted, but returned
repository contents may still contain sensitive data.

### Configuration variables

This table lists the configuration variables required to operate Git. These variables are specified when configuring a Git asset in Splunk SOAR.

VARIABLE | REQUIRED | TYPE | DESCRIPTION
-------- | -------- | ---- | -----------
**repo_uri** | optional | string | Repo URI |
**branch_name** | optional | string | Branch Name (Default: master) |
**username** | optional | string | Username |
**password** | optional | password | Password |
**repo_name** | optional | string | Repo Name |
**access_token** | optional | password | Access token for the repository |

### Supported Actions

[test connectivity](#action-test-connectivity) - test connectivity <br>
[on poll](#action-on-poll) - Schedule regular cloning of a repository <br>
[configure ssh](#action-configure-ssh) - Create an RSA Key pair for SSH connectivity <br>
[list repos](#action-list-repos) - List repos configured/pulled <br>
[update file](#action-update-file) - Update (overwrite) contents of a file in the working directory <br>
[git status](#action-git-status) - Get the result of git status <br>
[git checkout](#action-git-checkout) - Checks out the provided branch in the local repository. Creates branch if it does not exist <br>
[delete file](#action-delete-file) - Delete a file from the local working directory <br>
[add file](#action-add-file) - Create a file in the local working directory <br>
[git commit](#action-git-commit) - Commit changes <br>
[git push](#action-git-push) - Push commits to the remote server <br>
[git pull](#action-git-pull) - Pull the repo <br>
[delete repo](#action-delete-repo) - Delete a cloned repository <br>
[clone repo](#action-clone-repo) - Clone the repo <br>
[list files](#action-list-files) - List files and directories in a local repository <br>
[get file](#action-get-file) - Retrieve a local repository file as text or save it to the vault <br>
[rename file](#action-rename-file) - Rename or move a tracked file in a local repository and stage the change <br>
[run git command](#action-run-git-command) - Run an approved read-only Git query

## action: 'test connectivity'

test connectivity

Type: **test** <br>
Read only: **True**

Basic test for app.

#### Action Parameters

No parameters are required for this action

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'on poll'

Schedule regular cloning of a repository

Type: **ingest** <br>
Read only: **False**

For regular cloning of a specified repository.

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**repo_url** | optional | Repository URL | string | `github repo` `gitlab repo` `bitbucket repo` `git repo` |
**branch** | optional | Branch | string | `github branch` `gitlab branch` `bitbucket branch` `git branch` |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.repo_url | string | `github repo` `gitlab repo` `bitbucket repo` `git repo` | |
action_result.parameter.branch | string | `github branch` `gitlab branch` `bitbucket branch` `git branch` | |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'configure ssh'

Create an RSA Key pair for SSH connectivity

Type: **generic** <br>
Read only: **False**

This action will generate a new RSA key pair to enable connecting via SSH. It will return the public key, which you should add to the repo that you wish to connect to.

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**force_new** | optional | Force create a new key pair | boolean | |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.force_new | boolean | | |
action_result.summary.rsa_pub_key | string | | ssh-rsa <key> |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'list repos'

List repos configured/pulled

Type: **investigate** <br>
Read only: **True**

#### Action Parameters

No parameters are required for this action

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.data.\*.repo_dirs.\* | string | `file path` | /opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo |
action_result.data.\*.repos.\* | string | | test_repo |
action_result.summary.total_repos | numeric | | |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'update file'

Update (overwrite) contents of a file in the working directory

Type: **generic** <br>
Read only: **False**

This action will overwrite the contents of the existing file with the specified input in the local working directory.<br>If <b>vault_id</b> is specified the contents are overwritten from the file in the vault, else from the data in the <b>contents</b> parameter. The <b>contents</b> parameter can only contain textual data.

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**file_path** | required | File path in repo to update | string | `file path` |
**contents** | optional | Contents (text) of the file | string | |
**vault_id** | optional | Vault ID | string | `vault id` |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.file_path | string | `file path` | |
action_result.parameter.contents | string | | |
action_result.parameter.vault_id | string | `vault id` | |
action_result.data.\*.file_path | string | `file path` | b |
action_result.data.\*.repo_dir | string | `file path` | /opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo |
action_result.data.\*.repo_name | string | | repo2 |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'git status'

Get the result of git status

Type: **investigate** <br>
Read only: **True**

#### Action Parameters

No parameters are required for this action

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.data.\*.repo_dir | string | `file path` | /opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo |
action_result.data.\*.staged.U.\* | string | `file path` | conflicted_file |
action_result.data.\*.staged.T.\* | string | `file path` | type_changed_file |
action_result.data.\*.staged.C.\* | string | `file path` | copied_file |
action_result.data.\*.staged.deleted.\* | string | `file path` | deleted_file |
action_result.data.\*.staged.modified.\* | string | `file path` | modified_file |
action_result.data.\*.staged.new_file.\* | string | `file path` | new_file |
action_result.data.\*.staged.renamed.\* | string | | old_file -> new_file |
action_result.data.\*.output | string | | On branch master Your branch is up-to-date with 'origin/master'. nothing to commit, working directory clean |
action_result.data.\*.unstaged.U.\* | string | `file path` | conflicted_file |
action_result.data.\*.unstaged.T.\* | string | `file path` | type_changed_file |
action_result.data.\*.unstaged.C.\* | string | `file path` | copied_file |
action_result.data.\*.unstaged.deleted.\* | string | `file path` | deleted_file |
action_result.data.\*.unstaged.modified.\* | string | `file path` | modified_file |
action_result.data.\*.unstaged.new_file.\* | string | `file path` | new_file |
action_result.data.\*.unstaged.renamed.\* | string | | old_file -> new_file |
action_result.data.\*.untracked_files.\* | string | `file path` | untracked_file |
action_result.summary.status | string | | |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'git checkout'

Checks out the provided branch in the local repository. Creates branch if it does not exist

Type: **generic** <br>
Read only: **False**

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**branch_name** | required | Branch name to checkout (default is 'master') | string | |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.branch_name | string | | |
action_result.data.\*.branch_name | string | | master |
action_result.data.\*.repo_dir | string | `file path` | /opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo |
action_result.data.\*.repo_name | string | | repo2 |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'delete file'

Delete a file from the local working directory

Type: **generic** <br>
Read only: **False**

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**file_path** | required | File path in repo to delete | string | `file path` |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.file_path | string | `file path` | |
action_result.data.\*.file_path | string | `file path` | n1 |
action_result.data.\*.repo_dir | string | `file path` | /opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo |
action_result.data.\*.repo_name | string | | repo2 |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'add file'

Create a file in the local working directory

Type: **generic** <br>
Read only: **False**

This action will create in the working directory a file with the specified input data.<br>If <b>vault_id</b> is specified the contents are picked from the file in the vault, else from the data in the <b>contents</b> parameter. The <b>contents</b> parameter can only contain textual data.

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**file_path** | required | File path in repo to add | string | `file path` |
**contents** | optional | Contents (text) of the file | string | |
**vault_id** | optional | Vault ID | string | `vault id` |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.file_path | string | `file path` | |
action_result.parameter.contents | string | | |
action_result.parameter.vault_id | string | `vault id` | |
action_result.data.\*.file_path | string | `file path` | n1 |
action_result.data.\*.repo_dir | string | `file path` | /opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo |
action_result.data.\*.repo_name | string | | repo2 |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'git commit'

Commit changes

Type: **generic** <br>
Read only: **False**

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**message** | required | Commit message (Default: committed from phantom) | string | |
**push** | optional | Push to remote after commit | boolean | |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.message | string | | |
action_result.parameter.push | boolean | | |
action_result.data.\*.branch_name | string | | master |
action_result.data.\*.commit_message | string | | committed from phantom |
action_result.data.\*.commit_sha | string | | |
action_result.data.\*.repo_dir | string | `file path` | /opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo |
action_result.data.\*.repo_name | string | | repo2 |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'git push'

Push commits to the remote server

Type: **generic** <br>
Read only: **False**

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**set_upstream** | optional | Set upstream for the branch if it does not exist on remote | boolean | |
**remote** | optional | Name of the remote | string | |
**remote_branch** | optional | Name of the remote branch | string | |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.set_upstream | boolean | | |
action_result.parameter.remote | string | | |
action_result.parameter.remote_branch | string | | |
action_result.data.\*.branch_name | string | | master |
action_result.data.\*.repo_dir | string | `file path` | /opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo |
action_result.data.\*.repo_name | string | | repo2 |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'git pull'

Pull the repo

Type: **investigate** <br>
Read only: **True**

#### Action Parameters

No parameters are required for this action

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.data.\*.branch_name | string | | master |
action_result.data.\*.repo_dir | string | `file path` | /opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo |
action_result.data.\*.repo_name | string | | repo2 |
action_result.data.\*.response | string | | Already up-to-date. |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'delete repo'

Delete a cloned repository

Type: **generic** <br>
Read only: **False**

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**repo_url** | optional | Repository URL | string | `github repo` `gitlab repo` `bitbucket repo` `git repo` |
**branch** | optional | Branch | string | `github branch` `gitlab branch` `bitbucket branch` `git branch` |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.repo_url | string | `github repo` `gitlab repo` `bitbucket repo` `git repo` | |
action_result.parameter.branch | string | `github branch` `gitlab branch` `bitbucket branch` `git branch` | |
action_result.data.\*.repo_dir | string | `file path` | /opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo |
action_result.data.\*.unable_to_delete.\* | string | `file path` | locked_file |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'clone repo'

Clone the repo

Type: **investigate** <br>
Read only: **True**

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**repo_url** | optional | Repository URL | string | `github repo` `gitlab repo` `bitbucket repo` `git repo` |
**branch** | optional | Branch | string | `github branch` `gitlab branch` `bitbucket branch` `git branch` |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.repo_url | string | `github repo` `gitlab repo` `bitbucket repo` `git repo` | |
action_result.parameter.branch | string | `github branch` `gitlab branch` `bitbucket branch` `git branch` | |
action_result.data.\*.branch_name | string | | master |
action_result.data.\*.repo_dir | string | `file path` | /opt/phantom/local_data/app_states/ff116964-86f7-4e29-8763-4462ce0d39a7/test_repo |
action_result.data.\*.repo_name | string | | repo2 |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'list files'

List files and directories in a local repository

Type: **investigate** <br>
Read only: **True**

Lists local tracked and untracked entries, excluding Git metadata and paths outside the repository. Regex filtering matches entry names. Directory entries have tracked=false because Git tracks files. Regex evaluation has a one-second total matching budget; exceeding it fails the action.

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**repo_name** | optional | Local repository name | string | |
**file_path** | optional | Directory path relative to the repository | string | `file path` |
**recursive** | optional | Include entries in subdirectories | boolean | |
**name_regex** | optional | Regular expression matching entry names (one second total matching budget) | string | |
**filter_type** | optional | Entry types to include | string | |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.repo_name | string | | |
action_result.parameter.file_path | string | `file path` | |
action_result.parameter.recursive | boolean | | |
action_result.parameter.name_regex | string | | |
action_result.parameter.filter_type | string | | |
action_result.data.\*.repo_name | string | | |
action_result.data.\*.repo_dir | string | `file path` | |
action_result.data.\*.search_path | string | | |
action_result.data.\*.files.\*.name | string | | |
action_result.data.\*.files.\*.path | string | `file path` | |
action_result.data.\*.files.\*.type | string | | |
action_result.data.\*.files.\*.tracked | boolean | | True False |
action_result.data.\*.files.\*.size_bytes | numeric | | |
action_result.summary.total_files | numeric | | |
action_result.summary.total_directories | numeric | | |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'get file'

Retrieve a local repository file as text or save it to the vault

Type: **investigate** <br>
Read only: **True**

Returns UTF-8 text with any UTF-8 BOM removed. Files containing NUL bytes or invalid UTF-8 are saved to the vault automatically. save_to_vault also saves text files, preserving their original bytes. vault_filename overrides the vault display name.

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**repo_name** | optional | Local repository name | string | |
**file_path** | required | File path relative to the repository | string | `file path` |
**save_to_vault** | optional | Save the file to the vault instead of returning text | boolean | |
**vault_filename** | optional | Filename to use in the vault | string | |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.repo_name | string | | |
action_result.parameter.file_path | string | `file path` | |
action_result.parameter.save_to_vault | boolean | | |
action_result.parameter.vault_filename | string | | |
action_result.data.\*.repo_name | string | | |
action_result.data.\*.repo_dir | string | `file path` | |
action_result.data.\*.file_path | string | `file path` | |
action_result.data.\*.file_name | string | | |
action_result.data.\*.contents | string | | |
action_result.data.\*.vault_id | string | `vault id` | |
action_result.data.\*.vault_filename | string | | |
action_result.data.\*.is_binary | boolean | | True False |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'rename file'

Rename or move a tracked file in a local repository and stage the change

Type: **generic** <br>
Read only: **False**

Moves a tracked file using git mv. Creates missing destination directories. The destination must not exist and both paths must remain within the repository. Git metadata cannot be renamed.

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**repo_name** | optional | Local repository name | string | |
**old_file_path** | required | Current file path relative to the repository | string | `file path` |
**new_file_path** | required | Destination path relative to the repository | string | `file path` |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.repo_name | string | | |
action_result.parameter.old_file_path | string | `file path` | |
action_result.parameter.new_file_path | string | `file path` | |
action_result.data.\*.repo_name | string | | |
action_result.data.\*.repo_dir | string | `file path` | |
action_result.data.\*.old_file_path | string | `file path` | |
action_result.data.\*.new_file_path | string | `file path` | |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

## action: 'run git command'

Run an approved read-only Git query

Type: **investigate** <br>
Read only: **True**

Supports status, log, show, diff, ls-files, and ls-remote with command-specific argument allowlists. Pass arguments as a JSON array; literal checkout paths must follow --. Local commands reuse shared checkouts. ls-remote queries only the asset URL using current asset credentials or its configured SSH key. No caller URLs, configuration, shell, or environment overrides are accepted. History is limited to 100 entries (20 by default), execution to 60 seconds, and combined output to 1 MiB. Exceeding a limit fails and discards incomplete output. No recursive submodule queries, paging, external diff/text conversion, or configured clean filters are run.

#### Action Parameters

PARAMETER | REQUIRED | DESCRIPTION | TYPE | CONTAINS
--------- | -------- | ----------- | ---- | --------
**repo_name** | optional | Local checkout name; defaults to the asset repository. Ignored for ls-remote. | string | |
**command** | required | Approved read-only Git command | string | |
**arguments** | required | JSON array of approved arguments, for example ["--oneline", "-n", "10"]. Paths must follow --. | string | |

#### Action Output

DATA PATH | TYPE | CONTAINS | EXAMPLE VALUES
--------- | ---- | -------- | --------------
action_result.status | string | | success failure |
action_result.message | string | | |
action_result.parameter.repo_name | string | | |
action_result.parameter.command | string | | |
action_result.parameter.arguments | string | | |
action_result.data.\*.repo_name | string | | |
action_result.data.\*.command | string | | |
action_result.data.\*.exit_code | numeric | | |
action_result.data.\*.stdout | string | | |
action_result.data.\*.stderr | string | | |
action_result.data.\*.truncated | boolean | | True False |
summary.total_objects | numeric | | 1 |
summary.total_objects_successful | numeric | | 1 |

______________________________________________________________________

Auto-generated Splunk SOAR Connector documentation.

Copyright 2026 Splunk Inc.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and limitations under the License.
