"""Hiro desktop server package."""

import os
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version

# Stdlib-only and self-referential: `hiro` (incl. `hiro stop`)
# still imports even if a sibling package like hiro_commons is missing from a
# half-synced venv — the recovery command must not depend on what it recovers.
# The version reader's rule (hiro_commons.versions.of), stdlib-only here: the version handed to the process
# (HIRO_VERSION: an image, `hiro-work up`, or the core for its channels), else the one stamped in the package.
try:
    __version__ = os.environ.get("HIRO_VERSION", "").strip() or _pkg_version("hirocli")
except PackageNotFoundError:  # raw source tree, not installed
    __version__ = "0.0.0+unknown"
