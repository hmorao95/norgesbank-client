"""This module is a typed Python wrapper for Norges Bank's open data API (SDMX)."""

from __future__ import annotations  # For postponed evaluation of annotations

# Re-export the public surface so callers can do `from norgesbank import
# NorgesBank` without reaching into the private submodules.
from norgesbank.client import NorgesBank  # For re-exporting the client
from norgesbank.exceptions import (
    BotChallengeError,  # For re-exporting the bot challenge error
    NorgesBankError,  # For re-exporting the base error
    NorgesBankHTTPError,  # For re-exporting the HTTP error
)

# Keep in sync with [project.version] in pyproject.toml and CITATION.cff.
__version__ = "0.2.0"

# __all__ defines the supported API and what `from norgesbank import *` exposes.
__all__ = [
    "BotChallengeError",
    "NorgesBank",
    "NorgesBankError",
    "NorgesBankHTTPError",
    "__version__",
]
