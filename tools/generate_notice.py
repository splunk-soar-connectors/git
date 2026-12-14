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
"""Include bundled tooling packages while retaining the SDK NOTICE renderer."""

import json
from pathlib import Path
import re
import subprocess
import sys

from soar_sdk.cli.manifests.notice import NoticeGenerator


class BundledNoticeGenerator(NoticeGenerator):
    """Override SDK 8.0.2's license collection until it supports --with-system."""

    def get_license_info(self, package_names: list[str]) -> list[dict]:
        result = subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-m",
                "piplicenses",
                "--format=json",
                "--with-license-file",
                "--no-license-path",
                "--with-urls",
                "--with-notice-file",
                "--with-system",
                "--packages",
                *package_names,
            ],
            cwd=self.project_context,
            capture_output=True,
            text=True,
            check=True,
        )
        entries = json.loads(result.stdout)
        expected = {re.sub(r"[-_.]+", "-", name).lower() for name in package_names}
        actual = {re.sub(r"[-_.]+", "-", entry["Name"]).lower() for entry in entries}
        if actual != expected:
            raise RuntimeError(
                f"License collection mismatch: missing={sorted(expected - actual)}, "
                f"unexpected={sorted(actual - expected)}"
            )
        for entry in entries:
            for field in ("LicenseText", "NoticeText"):
                if entry.get(field) == "UNKNOWN":
                    entry[field] = None
        return entries


if __name__ == "__main__":
    project = Path(__file__).resolve().parents[1]
    BundledNoticeGenerator(project).generate(project / "NOTICE")
