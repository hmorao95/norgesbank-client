"""Shared pytest fixtures for the norgesbank test-suite.

The files in ``tests/fixtures`` are synthetic answers in the shape of Norges
Bank's API (see ``tests/fixtures/NOTICE.md``). ``responses`` serves them;
an unregistered URL fails the test, so nothing reaches the network.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
import responses
import wrapkit.http
from responses import matchers

from norgesbank import NorgesBank
from norgesbank.__main__ import _CLI_HANDLER_FLAG

if TYPE_CHECKING:
    from collections.abc import Iterator

# Root URL every mocked route is registered against.
BASE = "https://data.norges-bank.no/api"

# Where the synthetic answers live.
FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    """Return a fixture's text.

    Args:
        name: The file name.

    Returns:
        Its content.
    """
    return (FIXTURES / name).read_text("utf-8")


def add_route(
    path: str,
    body: str,
    *,
    params: dict[str, str] | None = None,
    status: int = 200,
    content_type: str = "text/csv;charset=UTF-8",
    headers: dict[str, str] | None = None,
) -> None:
    """Register an answer for a path below the API root.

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
    """Activate ``responses``; every request must hit a registered route."""
    with responses.mock as rsps:
        yield rsps


@pytest.fixture
def nb(mocked: responses.RequestsMock) -> Iterator[NorgesBank]:
    """Return a client whose requests are served by ``responses``."""
    with NorgesBank() as instance:
        yield instance


@pytest.fixture(autouse=True)
def _reset_package_logger() -> Iterator[None]:
    """Undo any CLI logging setup a test made, so tests stay independent."""
    yield
    log = logging.getLogger("norgesbank")
    for handler in list(log.handlers):
        if getattr(handler, _CLI_HANDLER_FLAG, False):
            log.removeHandler(handler)
            handler.close()
    log.setLevel(logging.NOTSET)


@pytest.fixture(autouse=True)
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record wrapkit's throttle and retry sleeps instead of sleeping.

    The throttle's request history is shared per host across clients, so it
    is also cleared, letting each test start with a fresh budget.

    Returns:
        The seconds each sleep asked for, in order.
    """
    recorded: list[float] = []
    fake_time = SimpleNamespace(
        sleep=recorded.append, monotonic=time.monotonic, time=time.time
    )
    monkeypatch.setattr(wrapkit.http, "time", fake_time)
    monkeypatch.setattr(wrapkit.http, "_SHARED", {})
    return recorded
