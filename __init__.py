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
"""Keep SDK checkout imports compatible with the installed GitPython package."""

import sys
from importlib.metadata import distribution
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


if __name__ == "git":
    dependency_init = distribution("GitPython").locate_file("git/__init__.py")
    spec = spec_from_file_location(__name__, dependency_init)
    if spec is None or spec.loader is None:
        raise ImportError("Unable to load the installed GitPython package")

    dependency = module_from_spec(spec)
    dependency.__path__.append(str(Path(__file__).resolve().parent))
    sys.modules[__name__] = dependency
    spec.loader.exec_module(dependency)
