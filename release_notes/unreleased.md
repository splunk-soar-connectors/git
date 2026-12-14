**Unreleased**

* Ported the connector to the Splunk SOAR SDK, raising the minimum supported SOAR version from 6.3.0 to 7.0.0.
* Replaced the List Repos and Git Status custom views with native SDK tables and added table columns for action data, parameters, and SSH summaries. Update playbook datapaths for list items: List Repos uses `action_result.data.*.repos.*` and `action_result.data.*.repo_dirs.*`; Git Status uses nested paths such as `action_result.data.*.staged.modified.*` and `action_result.data.*.unstaged.deleted.*`.
* Changed the connectivity action identifier to `test_connectivity` and replaced Python 3.9 support with Python 3.13 and 3.15.
* Added List Files, Get File, and Rename File for filtered directory listings, text or vault export, and staged file renames. The new actions reject Git metadata and paths outside the repository; regex matching has a one-second total budget.
* Fixed Add File and Update File replacing empty vault files with inline contents.
* Fixed SDK packaging from a checkout directory named `git`.

* Fixed symlink deletion, container-scoped vault lookup, failed-action parameter retention, SSH failure summaries, and sparse Git Status output.
* Pruned Git metadata before recursive file traversal and rejected untracked renames before creating destination directories.
* Polling now rejects existing checkouts with a different repository or branch instead of silently pulling an unrelated upstream.

* Made SSH key replacement recoverable and restored file contents or symlinks when Add File, Update File, or Delete File cannot stage a change. Recovery data is retained with its location reported if restoration fails.
* Added the created commit SHA to Git Commit results, including local commits whose push fails, with guidance to retry Git Push.
* Changed incomplete Delete Repo operations to return failure and include the surviving checkout root in `unable_to_delete`.

* Fixed Test Connectivity validation for slash-delimited branch names and rejected tag-only matches.
* Git Pull now uses current asset credentials without changing the saved remote or tracking branch, and supports anonymous HTTP(S) repositories.
* Kept List Repos names aligned with their directory paths and corrected the advertised Git Commit default message.

* Added inline file contents to the Get File native results table.

* Added Run Git Command for restricted read-only Git queries, with current asset authentication for remote ref queries, bounded execution/output, and native result columns.

* Restored legacy trailing-slash normalization for repository URLs passed to Git.

* Fixed Git Push and Git Commit with push to use current HTTP(S) asset credentials for saved remote destinations.
* Blocked Git metadata access through Add File, Update File, and Delete File, including symlink aliases.
* Fixed Delete File to stage literal filenames without matching other files and to delete tracked dangling symlinks.
* Removed newly created empty destination directories when Add File or Rename File fails.

* Isolated SSH key selection for each Git invocation, including saved SSH remotes, to prevent cross-asset command reuse in shared Python hosts.

* Fixed Git Pull to fetch the active branch's configured upstream while refreshing asset credentials.
