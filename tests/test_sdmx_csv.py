"""This module tests the SDMX-CSV helpers in :mod:`norgesbank.sdmx_csv`."""

from __future__ import annotations  # For postponed evaluation of annotations

from norgesbank import sdmx_csv  # For the SDMX-CSV helpers under test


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


def test_split_plain_value():
    """This function checks that a cell without ``CODE: Name`` is kept whole, with an empty label."""
    assert sdmx_csv._split("NB:EXR(1.0)", sdmx_csv._STRUCTURE_ID) == ("NB:EXR(1.0)", "")
