"""
This module holds shared pytest fixtures for the norgesbank test-suite.

The files in ``tests/fixtures`` are synthetic answers in the shape of Norges
Bank's API (see ``tests/fixtures/NOTICE.md``). ``responses`` serves them;
an unregistered URL fails the test, so nothing reaches the network.
"""

from __future__ import annotations  # For postponed evaluation of annotations

from pathlib import Path  # For the fixtures folder
from typing import TYPE_CHECKING  # For imports needed only by the type checker

import pytest  # For the fixtures
import responses  # For mocking the API's answers
from responses import matchers  # For matching query parameters
from wrapkit.testing import cli_logger_fixture  # For resetting the package logger

from norgesbank import NorgesBank  # For the client fixture
from norgesbank.cli import _CLI_HANDLER_FLAG  # For the CLI handler flag

if TYPE_CHECKING:
    from collections.abc import Iterator  # For the generator fixtures' type hints

# wrapkit's fixtures: a fresh throttle history and recorded sleeps.
pytest_plugins = ["wrapkit.testing"]

# Root URL every mocked route is registered against.
BASE = "https://data.norges-bank.no/api"

# Where the synthetic answers live.
FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    """
    This function returns a fixture's text.

    Args:
        name: The file name.

    Returns:
        Its content.
    """
    return (FIXTURES / name).read_text("utf-8")


def policy_rates(*tenors: str) -> str:
    """
    This function returns the policy-rate fixture with the rows of some tenors only.

    Args:
        *tenors: The tenor codes to keep (``SD``, ``OL``, ``RR``).

    Returns:
        The answer to a key that asks for these tenors.
    """
    head, *rows = fixture("ir_policy.csv").splitlines()
    kept = [r for r in rows if any(f",{tenor}: " in r for tenor in tenors)]
    return "\n".join([head, *kept]) + "\n"


def add_route(
    path: str,
    body: str,
    *,
    params: dict[str, str] | None = None,
    status: int = 200,
    content_type: str = "text/csv;charset=UTF-8",
    headers: dict[str, str] | None = None,
) -> None:
    """
    This function registers an answer for a path below the API root.

    Args:
        path: Such as ``data/EXR/B.USD.NOK.SP``.
        body: The body to serve (or a fixture file name ending in ``.csv``
            or ``.xml``).
        params: When given, the route only matches exactly this query.
        status: The HTTP status.
        content_type: The Content-Type.
        headers: Extra headers.
    """
    text = fixture(body) if body.endswith((".csv", ".xml")) else body
    match = [matchers.query_param_matcher(params)] if params is not None else []
    responses.add(
        responses.GET,
        f"{BASE}/{path}",
        body=text.encode("utf-8"),
        status=status,
        content_type=content_type,
        headers=headers or {},
        match=match,
    )


@pytest.fixture
def mocked() -> Iterator[responses.RequestsMock]:
    """This function activates ``responses``; every request must hit a registered route."""
    with responses.mock as rsps:
        yield rsps


@pytest.fixture
def nb(mocked: responses.RequestsMock) -> Iterator[NorgesBank]:
    """This function returns a client whose requests are served by ``responses``."""
    with NorgesBank() as instance:
        yield instance


# Undo any CLI logging setup a test made, so tests stay independent.
_reset_package_logger = cli_logger_fixture("norgesbank", _CLI_HANDLER_FLAG)


@pytest.fixture(autouse=True)
def sleeps(wrapkit_fresh_throttles: None, wrapkit_sleeps: list[float]) -> list[float]:
    """
    This function records wrapkit's throttle and retry sleeps instead of sleeping.

    The throttle's request history is shared per host across clients, so it
    is also cleared, letting each test start with a fresh budget.

    Returns:
        The seconds each sleep asked for, in order.
    """
    return wrapkit_sleeps
