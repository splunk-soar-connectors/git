**Unreleased**

* Ported the connector to the Splunk SOAR SDK.
* Replaced the List Repos and Git Status custom views with native tables while retaining structured result fields and raw Git status output.
* Restored credential sensitivity, action metadata, and unstaged deletion results.
* The SDK uses the native `test_connectivity` identifier and supports Python 3.13 and 3.15; Python 3.9 is no longer supported.
* Preserved the legacy `on_poll` repository URL and branch overrides, including the manifest `main` default and asset fallback for omitted or empty overrides, using explicit SDK action registration. Scheduled execution and Poll Now still require installed-SOAR validation.

* Added native table columns for action data, parameters, and SSH summaries; status and message remain available on action results. Native table column order follows the SDK model declarations.
* Restored the Git Status success message while preserving raw Git output in the result data.

* Added List Files, Get File, and Rename File using native SDK tables, preserving literal filename whitespace and excluding Git metadata and escaping paths. Regex filtering has a one-second total matching budget.
* Preserved empty vault files and original binary/BOM bytes when adding or updating files; Get File supports byte-preserving vault export.
