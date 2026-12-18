"""This module defines the exception types raised by the :mod:`norgesbank` package."""

from __future__ import annotations  # For postponed evaluation of annotations


class NorgesBankError(RuntimeError):
    """
    This class is the base class for all errors raised by this package.

    It is also raised when the service sends something that is not the SDMX
    message expected (``wrapkit.sdmx`` raises it under this class).
    """


class NorgesBankHTTPError(NorgesBankError):
    """This class is raised when the Norges Bank API answers with a non-success status code."""

    def __init__(self, status_code: int, url: str, message: str = "") -> None:
        """
        This method stores request context alongside the human-readable message.

        Args:
            status_code: HTTP status code returned by the service.
            url: URL that produced the error.
            message: Optional detail extracted from the response body.
        """
        # Kept as attributes so callers can branch on them programmatically
        # instead of parsing the formatted message.
        self.status_code = status_code
        self.url = url
        self.detail = message
        # Only append the body detail when there is one, to avoid a dangling ": ".
        detail = f": {message}" if message else ""
        super().__init__(f"Norges Bank request to {url} failed [{status_code}]{detail}")


class BotChallengeError(NorgesBankError):
    """
    This class is raised when the site's CDN (Cloudflare) answers with a bot challenge.

    The client never tries to pass a challenge. Wait, slow down
    (``requests_per_second``) or fetch the data in a browser instead.
    """

    def __init__(self, url: str) -> None:
        """
        This method records the URL that was challenged.

        Args:
            url: The URL of the challenged request.
        """
        self.url = url
        super().__init__(
            f"Norges Bank's CDN answered {url} with a bot challenge instead of "
            "data. The client does not try to pass it: wait a while, lower "
            "requests_per_second, or download the data in a browser."
        )
