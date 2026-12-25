"""This module tests the SDMX-CSV helpers in :mod:`norgesbank.sdmx_csv`."""

from __future__ import annotations  # For postponed evaluation of annotations

import pytest  # For parametrising

from norgesbank import sdmx_csv  # For the SDMX-CSV helpers under test
from tests.conftest import fixture  # For reading fixture files


def test_paired_csv_without_action_and_short_rows():
    """This function checks paired csv without action and short rows."""
    text = "STRUCTURE,STRUCTURE_ID,FREQ:Frequency,TIME_PERIOD:Time Period,OBS_VALUE:Observation Value,NOTE:Note\n"
    text += "dataflow,NB:X(1.0): X,B: Business,2026,1\n"
    paired = sdmx_csv.paired_csv(text)
    lines = paired.splitlines()
    assert lines[0].startswith(
        "STRUCTURE,STRUCTURE_ID,STRUCTURE_NAME,ACTION,FREQ,Frequency,TIME_PERIOD"
    )
    assert lines[1] == "dataflow,NB:X(1.0),X,,B,Business,2026,,1,,,"


def test_long_frame_without_values():
    """This function checks that an answer without ``OBS_VALUE`` is still read."""
    text = "STRUCTURE,STRUCTURE_ID,ACTION,FREQ:Frequency,TIME_PERIOD:Time Period\n"
    text += "dataflow,NB:X(1.0): X,I,B: Business,2026\n"
    frame = sdmx_csv.long_frame(text, labels=False)
    assert frame.columns.tolist() == ["key", "freq", "time_period", "date"]


def test_split_plain_value():
    """This function checks that a cell without ``CODE: Name`` is kept whole, with an empty label."""
    assert sdmx_csv._split("NB:EXR(1.0)", sdmx_csv._STRUCTURE_ID) == ("NB:EXR(1.0)", "")


@pytest.mark.parametrize("code", ["I44", "TWI"])
def test_krone_indices_have_no_unit_in_kroner(code):
    """This function checks that the two index numbers of the exchange-rate dataflow read ``index``."""
    text = fixture("exr_daily.csv").replace("USD: US dollar", f"{code}: Krone index")
    tidy = sdmx_csv.tidy_frame(sdmx_csv.long_frame(text, labels=True))
    assert dict(zip(tidy["base_cur"], tidy["unit"], strict=True)) == {
        code: "index",
        "JPY": "NOK per 100 JPY",
    }


@pytest.mark.parametrize(
    ("values", "warned"),
    [
        (("NCB 09/2026", "10.2"), "1 of 4 observations is text"),
        (("NCB 09/2026", "2026-02-27"), "2 of 4 observations are text"),
        (("", "NaN"), ""),
    ],
)
def test_text_observations_are_reported(caplog, values, warned):
    """This function checks that text which ``obs_value`` cannot hold is logged, and a missing number is not."""
    text = fixture("exr_daily.csv")
    for old, new in zip(("10.1000", "10.2000"), values, strict=True):
        text = text.replace(f",{old},", f",{new},")
    with caplog.at_level("WARNING", logger="norgesbank"):
        frame = sdmx_csv.long_frame(text, labels=True)
    assert len(frame) == 4
    assert warned in caplog.text
    assert bool(caplog.text) == bool(warned)
