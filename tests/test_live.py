"""This module holds one optional smoke test against the real API (``pytest -m live``)."""

from __future__ import annotations  # For postponed evaluation of annotations

import pytest  # For the live marker

from norgesbank import NorgesBank  # For the client under test


@pytest.mark.live
def test_live_exchange_rate():
    """This function makes two requests, two seconds apart: the latest USD rate and the policy rate."""
    with NorgesBank() as nb:
        usd = nb.exchange_rates("USD", last_n=2, tidy=True)
        rate = nb.policy_rate(last_n=1)
    assert len(usd) == 2
    assert usd["unit"].tolist() == ["NOK per USD", "NOK per USD"]
    assert len(rate) == 1
