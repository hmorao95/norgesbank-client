"""Tests of the exception types in :mod:`norgesbank.exceptions`."""

from __future__ import annotations

from norgesbank.exceptions import (
    BotChallengeError,
    NorgesBankError,
    NorgesBankHTTPError,
)


def test_errors_share_a_base():
    """Every package error derives from NorgesBankError, a RuntimeError."""
    assert issubclass(NorgesBankError, RuntimeError)
    assert issubclass(NorgesBankHTTPError, NorgesBankError)
    assert issubclass(BotChallengeError, NorgesBankError)


def test_http_error_keeps_its_context():
    """NorgesBankHTTPError keeps the status, URL and detail as attributes."""
    error = NorgesBankHTTPError(404, "https://example.test/data", "No Results Found")
    assert (error.status_code, error.url, error.detail) == (
        404,
        "https://example.test/data",
        "No Results Found",
    )
    assert str(error) == (
        "Norges Bank request to https://example.test/data failed [404]: No Results Found"
    )


def test_http_error_without_detail():
    """Without a detail, the message ends at the status."""
    error = NorgesBankHTTPError(500, "https://example.test/data")
    assert str(error) == "Norges Bank request to https://example.test/data failed [500]"


def test_challenge_names_the_url():
    """BotChallengeError records the challenged URL and says it is not passed."""
    error = BotChallengeError("https://example.test/data")
    assert error.url == "https://example.test/data"
    assert "does not try to pass it" in str(error)
