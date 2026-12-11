"""A typed Python wrapper for Norges Bank's open data API (SDMX)."""

from __future__ import annotations

# Re-export the public surface so callers can do `from norgesbank import
# NorgesBank` without reaching into the private submodules.
from norgesbank.client import NorgesBank
from norgesbank.exceptions import (
    BotChallengeError,
    NorgesBankError,
    NorgesBankHTTPError,
)

# Keep in sync with [project.version] in pyproject.toml and CITATION.cff.
__version__ = "0.1.0"

# __all__ defines the supported API and what `from norgesbank import *` exposes.
__all__ = [
    "BotChallengeError",
    "NorgesBank",
    "NorgesBankError",
    "NorgesBankHTTPError",
    "__version__",
]
