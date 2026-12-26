"""This module tests the ``norgesbank`` command line (Fire), with mocked HTTP."""

from __future__ import annotations  # For postponed evaluation of annotations

import io  # For a cp1252 standard output
import sys  # For patching the standard streams

import pytest  # For parametrising and expected exits

from norgesbank import cli as cli_module  # For the console-script entry point
from norgesbank.cli import main  # For running commands
from tests.conftest import (
    add_route,  # For serving fixture answers
    policy_rates,  # For the answer holding the policy rate alone
)


def test_data_csv(mocked, capsys):
    """This function checks data csv."""
    add_route("data/EXR/B.USD+JPY.NOK.SP", "exr_daily.csv")
    text = main(["data", "EXR", "B.USD+JPY.NOK.SP", "--start", "2026", "--no-labels"])
    assert text.splitlines()[0].startswith(
        "key,freq,base_cur,quote_cur,tenor,time_period,date,obs_value"
    )
    assert "2026-01-05" in text
    assert "Japanese yen" not in text


def test_data_wide_flag_anywhere(mocked):
    """This function checks data wide flag anywhere."""
    add_route("data/EXR/B.USD+JPY.NOK.SP", "exr_daily.csv")
    text = main(["data", "--wide", "EXR", "B.USD+JPY.NOK.SP", "--last-n", "2"])
    assert text.splitlines()[0] == "date,B.JPY.NOK.SP,B.USD.NOK.SP"


def test_printed_csv_has_no_blank_lines(mocked):
    """This function checks that the text Fire prints has plain line ends and none at the end (Fire adds one)."""
    add_route("data/EXR/all", "exr_daily.csv")
    text = main(["data", "EXR", "--tidy"])
    assert "\r" not in text
    assert not text.endswith("\n")


def test_data_to_file(mocked, tmp_path):
    """This function checks data to file."""
    add_route("data/EXR/all", "exr_daily.csv")
    out = tmp_path / "rates.parquet"
    assert (
        main(["data", "EXR", "--tidy", "--out", str(out)]) == f"Wrote 4 rows to {out}"
    )
    assert out.exists()


def test_shortcuts(mocked):
    """This function checks shortcuts."""
    add_route("data/EXR/B.USD+JPY.NOK.SP", "exr_daily.csv")
    add_route("data/IR/B.KPRA", "ir_policy.csv")
    add_route("data/IR/B.KPRA.SD.R", policy_rates("SD"))
    add_route("data/SHORT_RATES/M.NOWA", "nowa.csv")
    assert "NOK per 100 JPY" in main(["exchange-rates", "USD+JPY", "--tidy"])
    assert main(["policy-rate", "--start", "2026", "--tidy"]).splitlines() == [
        "date,freq,instrument_type,tenor,unit_measure,value,unit",
        "2026-01-05,B,KPRA,SD,R,4.0,R",
        "2026-01-06,B,KPRA,SD,R,4.0,R",
    ]
    assert "NOWA" in main(["nowa", "--freq", "M", "--tidy"])


def test_structure_commands(mocked):
    """This function checks structure commands."""
    add_route("dataflow/all/all/latest", "dataflows.xml")
    add_route("dataflow/NB/EXR/latest", "structure_exr.xml")
    add_route("availableconstraint/NB,EXR/all", "available_exr.xml")
    assert "SHORT_RATES" in main(["dataflows", "--search", "rates"])
    assert "BASE_CUR" in main(["dimensions", "EXR"])
    assert main(["codes", "EXR", "base_cur", "--with-data"]).splitlines() == [
        "code,name",
        "USD,US dollar",
        "JPY,Japanese yen",
    ]


def test_update_csv(mocked, tmp_path):
    """This function checks update csv."""
    add_route("data/EXR/B.USD.NOK.SP", "exr_daily.csv")
    path = tmp_path / "usd.csv"
    assert main(
        ["update-csv", str(path), "EXR", "B.USD.NOK.SP", "--start", "2026"]
    ) == (f"Added or revised 4 rows in {path}")
    assert main(
        ["update-csv", str(path), "EXR", "B.USD.NOK.SP", "--lookback-days", "5"]
    ) == (f"Added or revised 0 rows in {path}")


@pytest.mark.parametrize(
    "argv",
    [
        ["data", "EXR", "--last-n", "two"],
        ["data", "EXR", "--start", "yesterday"],
        ["--locale", "de", "dataflows"],
    ],
)
def test_errors_exit_1(mocked, capsys, argv):
    """This function checks errors exit 1."""
    with pytest.raises(SystemExit) as info:
        main(argv)
    assert info.value.code == 1
    assert capsys.readouterr().err.startswith("Error: ")


def test_service_error_exit_1(mocked, capsys):
    """This function checks service error exit 1."""
    add_route(
        "data/NOPE/all",
        "No Dataflow exists for query : NOPE",
        status=404,
        content_type="text/plain",
    )
    with pytest.raises(SystemExit):
        main(["data", "NOPE"])
    assert "No Dataflow exists" in capsys.readouterr().err


def test_cli_returns_none(monkeypatch):
    """This function checks cli returns none."""
    seen = []
    monkeypatch.setattr(cli_module, "main", lambda: seen.append(1) or "text")
    assert cli_module.cli() is None
    assert seen == [1]


def test_utf8_pipes(monkeypatch):
    """This function checks utf8 pipes."""
    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "__stdout__", out)
    monkeypatch.setattr(sys, "__stderr__", None)
    cli_module._utf8_pipes()
    assert out.encoding == "utf-8"
