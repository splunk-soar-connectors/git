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
