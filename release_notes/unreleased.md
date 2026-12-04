**Unreleased**

* Ported the connector to the Splunk SOAR SDK.
* Replaced the List Repos and Git Status custom views with native SDK tables and added table columns for action data, parameters, and SSH summaries.
* Changed the connectivity action identifier to `test_connectivity` and replaced Python 3.9 support with Python 3.13 and 3.15.
* Added List Files, Get File, and Rename File for filtered directory listings, text or vault export, and staged file renames. The new actions reject Git metadata and paths outside the repository; regex matching has a one-second total budget.
* Fixed Add File and Update File replacing empty vault files with inline contents.
* Fixed SDK packaging from a checkout directory named `git`.
