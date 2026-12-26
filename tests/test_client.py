"""This module tests the client: requests sent, parsing, shapes, errors and files."""

from __future__ import annotations  # For postponed evaluation of annotations

import datetime as dt  # For a date bound
import json  # For SDMX-JSON bodies
from urllib.parse import (
    parse_qsl,  # For reading sent query parameters
    urlsplit,  # For splitting sent URLs
)

import pandas as pd  # For expected timestamps and stored CSVs
import polars as pl  # For checking polars results
import pytest  # For parametrising and expected errors
import requests  # For a caller's own session
import responses  # For routes outside the helper
from wrapkit.http import RateLimitError  # For refusing a faster request rate
from wrapkit.incremental import SchemaChangeError  # For the refused column change
from wrapkit.testing import (
    FakeResponse,  # For a canned answer
    FakeSession,  # For a session answering from a queue
)

from norgesbank import (
    BotChallengeError,  # For the bot challenge error
    NorgesBank,  # For the client under test
    NorgesBankError,  # For the base package error
    NorgesBankHTTPError,  # For the HTTP error
)
from norgesbank import client as nbc  # For the published request limit
from tests.conftest import (
    BASE,  # For the API root
    add_route,  # For serving fixture answers
    fixture,  # For reading fixture files
    policy_rates,  # For answers holding some of the policy rates
)

EXR_KEY = "B.USD+JPY.NOK.SP"
CSV_EN = {"format": "sdmx-csv", "locale": "en"}


def _sent(mocked, index=-1):
    """This function returns the query of a sent request as a dict."""
    return dict(parse_qsl(urlsplit(mocked.calls[index].request.url).query))


# -- data ----------------------------------------------------------------------


def test_data_long_frame(nb, mocked):
    """This function checks data long frame."""
    add_route(f"data/EXR/{EXR_KEY}", "exr_daily.csv", params=CSV_EN)
    frame = nb.data("EXR", EXR_KEY)
    assert list(frame["key"].unique()) == ["B.JPY.NOK.SP", "B.USD.NOK.SP"]
    assert frame.loc[0, "base_cur_label"] == "Japanese yen"
    assert frame.loc[0, "unit_mult"] == "2"
    assert frame.loc[0, "unit_mult_label"] == "Hundreds"
    assert frame.loc[0, "collection_label"] == "ECB concertation time 14:15 CET"
    assert frame["obs_value"].dtype == "float64"
    assert frame["date"].dtype == "datetime64[ns]"
    # Free-text attributes keep their value and lose their empty label column.
    assert frame.loc[0, "decimals"] == "4"
    assert "decimals_label" not in frame.columns
    assert "time_period_label" not in frame.columns


def test_data_without_labels(nb, mocked):
    """This function checks data without labels."""
    add_route(f"data/EXR/{EXR_KEY}", "exr_daily.csv")
    frame = nb.data("EXR", EXR_KEY, labels=False)
    assert not [c for c in frame.columns if c.endswith("_label")]
    assert frame.loc[0, "base_cur"] == "JPY"


def test_data_sends_bounds_and_counts(nb, mocked):
    """This function checks data sends bounds and counts."""
    add_route(f"data/EXR/{EXR_KEY}", "exr_daily.csv")
    nb.data("EXR", EXR_KEY, "2026-01", dt.date(2026, 1, 6), last_n=2)
    query = _sent(mocked)
    assert query == {
        "format": "sdmx-csv",
        "locale": "en",
        "startPeriod": "2026-01",
        "endPeriod": "2026-01-06",
        "lastNObservations": "2",
    }
    nb.data("EXR", EXR_KEY, first_n=1)
    assert _sent(mocked)["firstNObservations"] == "1"


def test_data_norwegian_locale(mocked):
    """This function checks data norwegian locale."""
    add_route(
        "data/EXR/all", "exr_daily.csv", params={"format": "sdmx-csv", "locale": "no"}
    )
    with NorgesBank(locale="NO") as nb:
        assert len(nb.data("EXR")) == 4


def test_data_wide(nb, mocked):
    """This function checks data wide."""
    add_route(f"data/EXR/{EXR_KEY}", "exr_daily.csv")
    wide = nb.data("EXR", EXR_KEY, wide=True)
    assert list(wide.columns) == ["date", "B.JPY.NOK.SP", "B.USD.NOK.SP"]
    assert wide["B.USD.NOK.SP"].tolist() == [10.1, 10.2]


def test_data_tidy_exchange_rate_units(nb, mocked):
    """This function checks data tidy exchange rate units."""
    add_route(f"data/EXR/{EXR_KEY}", "exr_daily.csv")
    tidy = nb.data("EXR", EXR_KEY, tidy=True)
    assert list(tidy.columns) == [
        "date",
        "freq",
        "base_cur",
        "quote_cur",
        "tenor",
        "value",
        "unit",
    ]
    units = dict(zip(tidy["base_cur"], tidy["unit"], strict=False))
    assert units == {"JPY": "NOK per 100 JPY", "USD": "NOK per USD"}


def test_data_tidy_unit_measure(nb, mocked):
    """This function checks data tidy unit measure."""
    add_route("data/SHORT_RATES/B.NOWA", "nowa.csv")
    tidy = nb.nowa(tidy=True)
    assert dict(zip(tidy["unit_measure"], tidy["unit"], strict=False)) == {
        "R": "R",
        "V": "V millions",
    }


def test_data_as_polars(nb, mocked):
    """This function checks data as polars."""
    add_route(f"data/EXR/{EXR_KEY}", "exr_daily.csv")
    frame = nb.data("EXR", EXR_KEY, tidy=True, as_polars=True)
    assert isinstance(frame, pl.DataFrame)
    assert frame.height == 4


def test_data_no_records_is_empty(nb, mocked):
    """This function checks data no records is empty."""
    add_route(
        "data/EXR/B.XXX.NOK.SP",
        "No Results Found",
        status=404,
        content_type="text/plain",
    )
    assert nb.data("EXR", "B.XXX.NOK.SP").empty
    assert nb.data("EXR", "B.XXX.NOK.SP", wide=True).columns.tolist() == ["date"]
    assert nb.data("EXR", "B.XXX.NOK.SP", tidy=True).empty


def test_no_records_is_an_error_where_an_answer_is_required(nb, mocked):
    """This function checks that a "no data" 404 raises when the call does not allow it."""
    add_route(
        "data/EXR/B.XXX.NOK.SP",
        "No Results Found",
        status=404,
        content_type="text/plain",
    )
    with pytest.raises(NorgesBankHTTPError) as info:
        nb._request("data/EXR/B.XXX.NOK.SP")
    assert info.value.status_code == 404
    assert info.value.detail == "No Results Found"


def test_data_empty_body_is_empty(nb, mocked):
    """This function checks data empty body is empty."""
    add_route("data/EXR/B.XXX.NOK.SP", "")
    assert nb.data("EXR", "B.XXX.NOK.SP").empty


def test_data_header_only_is_empty(nb, mocked):
    """This function checks data header only is empty."""
    header = fixture("exr_daily.csv").splitlines()[0]
    add_route("data/EXR/all", header + "\n")
    assert nb.data("EXR").empty


def test_unknown_flow_is_http_error(nb, mocked):
    """This function checks unknown flow is http error."""
    add_route(
        "data/NOPE/all",
        "<html><body><h1>No Dataflow exists for query : NOPE</h1></body></html>",
        status=404,
        content_type="text/html",
    )
    with pytest.raises(NorgesBankHTTPError) as info:
        nb.data("NOPE")
    assert info.value.status_code == 404
    assert info.value.detail == "No Dataflow exists for query : NOPE"
    assert "[404]" in str(info.value)


def test_server_error_without_body(nb, mocked):
    """This function checks server error without body."""
    add_route("data/EXR/all", "", status=400, content_type="text/plain")
    with pytest.raises(NorgesBankHTTPError, match=r"\[400\]$"):
        nb.data("EXR")


def test_not_sdmx_csv(nb, mocked):
    """This function checks not sdmx csv."""
    add_route(
        "data/EXR/all",
        "FREQ;Frequency;TIME_PERIOD;OBS_VALUE\nB;Business;2026-01-05;1\n",
    )
    with pytest.raises(NorgesBankError, match="not SDMX-CSV"):
        nb.data("EXR")


def test_bot_challenge_header(nb, mocked):
    """This function checks bot challenge header."""
    add_route("data/EXR/all", "", status=403, headers={"cf-mitigated": "challenge"})
    with pytest.raises(BotChallengeError, match="bot challenge"):
        nb.data("EXR")


def test_bot_challenge_page(nb, mocked):
    """This function checks bot challenge page."""
    page = "<html><head><title>Just a moment...</title></head></html>"
    add_route("data/EXR/all", page, status=403, content_type="text/html; charset=UTF-8")
    with pytest.raises(BotChallengeError):
        nb.data("EXR")


def test_plain_html_error_is_not_a_challenge(nb, mocked):
    """This function checks plain html error is not a challenge."""
    add_route(
        "data/EXR/all", "<html>Bad request</html>", status=400, content_type="text/html"
    )
    with pytest.raises(NorgesBankHTTPError, match="Bad request"):
        nb.data("EXR")


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"wide": True, "tidy": True}, "not both"),
        ({"last_n": 0}, "at least 1"),
        ({"first_n": True}, "at least 1"),
        ({"start": "last week"}, "is not a period"),
    ],
)
def test_data_argument_errors(nb, kwargs, message):
    """This function checks data argument errors."""
    with pytest.raises(ValueError, match=message):
        nb.data("EXR", "B.USD.NOK.SP", **kwargs)


def test_bad_key_and_flow(nb):
    """This function checks bad key and flow."""
    with pytest.raises(ValueError, match="not a series key"):
        nb.data("EXR", "B/USD")
    with pytest.raises(ValueError, match="not a dataflow reference"):
        nb.data("NB,EXR,1.0,x")


def test_pinned_version_uses_full_reference(nb, mocked):
    """This function checks pinned version uses full reference."""
    add_route("data/NB,EXR,1.0/all", "exr_daily.csv")
    assert len(nb.data("NB,EXR,1.0")) == 4


def test_retry_then_success(nb, mocked, sleeps):
    """This function checks retry then success."""
    add_route("data/EXR/all", "busy", status=503, content_type="text/plain")
    add_route("data/EXR/all", "exr_daily.csv")
    assert len(nb.data("EXR")) == 4
    assert len(mocked.calls) == 2


def test_requests_are_spaced(nb, mocked, sleeps):
    """This function checks requests are spaced."""
    add_route("data/EXR/all", "exr_daily.csv")
    nb.data("EXR")
    nb.data("EXR")
    assert sleeps
    assert 1.0 < max(sleeps) <= 2.0  # less the time the first request took


def test_user_agent(nb, mocked):
    """This function checks user agent."""
    add_route("data/EXR/all", "exr_daily.csv")
    nb.data("EXR")
    agent = mocked.calls[0].request.headers["User-Agent"]
    assert agent.startswith("Mozilla/5.0 (compatible; norgesbank-client/")


# -- shortcuts -----------------------------------------------------------------


def test_exchange_rates(nb, mocked):
    """This function checks exchange rates."""
    add_route("data/EXR/B.USD+JPY.NOK.SP", "exr_daily.csv")
    frame = nb.exchange_rates(["USD", "JPY"], start="2026")
    assert len(frame) == 4
    assert _sent(mocked)["startPeriod"] == "2026"


def test_exchange_rates_all_currencies(nb, mocked):
    """This function checks exchange rates all currencies."""
    add_route("data/EXR/M..NOK.SP", "exr_daily.csv")
    nb.exchange_rates(freq="M", wide=True)
    assert mocked.calls[0].request.url.startswith(f"{BASE}/data/EXR/M..NOK.SP?")


@pytest.mark.parametrize("currencies", [[], "", pd.Series([], dtype=str)])
def test_exchange_rates_refuses_an_empty_selection(nb, mocked, currencies):
    """This function checks that an empty selection of currencies is not read as all of them."""
    add_route("data/EXR/B..NOK.SP", "exr_daily.csv")
    with pytest.raises(ValueError, match="names no currency"):
        nb.exchange_rates(currencies)


def test_policy_rate(nb, mocked):
    """This function checks that the policy rate comes alone, one row per date."""
    add_route("data/IR/B.KPRA", "ir_policy.csv")
    add_route("data/IR/B.KPRA.SD.R", policy_rates("SD"))
    frame = nb.policy_rate(last_n=2)
    assert frame["key"].unique().tolist() == ["B.KPRA.SD.R"]
    assert frame["obs_value"].tolist() == [4.0, 4.0]
    assert frame.loc[0, "instrument_type_label"] == "Key policy rate"
    # The overnight lending rate and the reserve rate stay reachable.
    rates = nb.data("IR", "B.KPRA", tidy=True)
    assert rates.groupby("tenor")["value"].first().to_dict() == {
        "OL": 5.0,
        "RR": 3.0,
        "SD": 4.0,
    }


# -- structure -----------------------------------------------------------------


def test_dataflows(nb, mocked):
    """This function checks dataflows."""
    add_route(
        "dataflow/all/all/latest",
        "dataflows.xml",
        params={"detail": "allstubs"},
        content_type="application/xml",
    )
    flows = nb.dataflows()
    assert flows["flow"].tolist() == ["EXR", "IR", "SHORT_RATES"]
    assert flows.loc[0, "name"] == "Exchange rates"
    assert nb.dataflows(search="short")["flow"].tolist() == ["SHORT_RATES"]
    assert nb.dataflows(search="EXCHANGE")["flow"].tolist() == ["EXR"]
    assert len(mocked.calls) == 1  # remembered


def test_dataflows_json(nb, mocked):
    """This function checks dataflows json."""
    body = json.dumps(
        {
            "data": {
                "dataflows": [
                    {
                        "id": "EXR",
                        "agencyID": "NB",
                        "version": "1.0",
                        "name": "Exchange rates",
                    }
                ]
            }
        }
    )
    add_route("dataflow/all/all/latest", body, content_type="application/json")
    assert nb.dataflows()["flow"].tolist() == ["EXR"]


def test_structure_and_dimensions(nb, mocked):
    """This function checks structure and dimensions."""
    add_route(
        "dataflow/NB/EXR/latest",
        "structure_exr.xml",
        params={"references": "descendants"},
    )
    dims = nb.dimensions("EXR")
    assert dims["dimension"].tolist() == ["FREQ", "BASE_CUR", "QUOTE_CUR", "TENOR"]
    assert dims.loc[1, "name"] == "Base Currency"
    assert dims.loc[1, "codelist"] == "CL_CURRENCY"
    assert dims.loc[1, "codes"] == 4
    assert nb.structure("NB,EXR").name == "Exchange rates"
    assert len(mocked.calls) == 1  # remembered


def test_structure_json(nb, mocked):
    """This function checks structure json."""
    body = json.dumps(
        {
            "data": {
                "dataflows": [
                    {
                        "id": "EXR",
                        "agencyID": "NB",
                        "version": "1.0",
                        "name": "Exchange rates",
                        "structure": "urn:sdmx:org.sdmx.infomodel.datastructure.DataStructure=NB:DSD_EXR(1.0)",
                    }
                ],
                "dataStructures": [
                    {
                        "id": "DSD_EXR",
                        "version": "1.0",
                        "dataStructureComponents": {
                            "dimensionList": {
                                "dimensions": [{"id": "FREQ", "position": 1}]
                            }
                        },
                    }
                ],
            }
        }
    )
    add_route("dataflow/NB/EXR/latest", body, content_type="application/json")
    dims = nb.dimensions("EXR")
    assert dims.loc[0, "dimension"] == "FREQ"
    assert not dims.loc[0, "codelist"]
    assert dims.loc[0, "codes"] == 0


def test_structure_missing_flow(nb, mocked):
    """This function checks structure missing flow."""
    add_route("dataflow/NB/IR/latest", "structure_exr.xml")
    with pytest.raises(NorgesBankError, match="sent no dataflow NB,IR"):
        nb.structure("IR")


def test_codes(nb, mocked):
    """This function checks codes."""
    add_route("dataflow/NB/EXR/latest", "structure_exr.xml")
    codes = nb.codes("EXR", "base_cur")
    assert codes["code"].tolist() == ["USD", "EUR", "JPY", "NOK"]
    assert nb.codes("EXR", "BASE_CUR", search="dollar")["code"].tolist() == ["USD"]
    assert nb.codes("EXR", "unit_mult")["name"].tolist() == ["Units", "Hundreds"]
    with pytest.raises(ValueError, match="has no dimension 'nope'"):
        nb.codes("EXR", "nope")


def test_codes_with_data(nb, mocked):
    """This function checks codes with data."""
    add_route("dataflow/NB/EXR/latest", "structure_exr.xml")
    add_route("availableconstraint/NB,EXR/all", "available_exr.xml")
    assert nb.codes("EXR", "base_cur", with_data=True)["code"].tolist() == [
        "USD",
        "JPY",
    ]


def test_codes_with_data_refuses_an_attribute(nb, mocked):
    """This function checks that an attribute, for which the service lists no codes with data, is refused."""
    add_route("dataflow/NB/EXR/latest", "structure_exr.xml")
    add_route("availableconstraint/NB,EXR/all", "available_exr.xml")
    with pytest.raises(ValueError, match="'unit_mult' is an attribute"):
        nb.codes("EXR", "unit_mult", with_data=True)
    assert len(mocked.calls) == 1  # the structure only


def test_mapping_key_is_checked_like_a_text_key(nb, mocked):
    """This function checks that an open mapping asks for all series and one with a wrong code is refused."""
    add_route("dataflow/NB/EXR/latest", "structure_exr.xml")
    add_route("data/EXR/...", "exr_daily.csv")
    add_route("data/EXR/B.USD,JPY..", "No Results Found", status=404)
    add_route("data/EXR/all", "exr_daily.csv")
    assert len(nb.data("EXR", {})) == 4
    assert urlsplit(mocked.calls[-1].request.url).path == "/api/data/EXR/all"
    with pytest.raises(ValueError, match="not a series key"):
        nb.data("EXR", {"freq": "B", "base_cur": "USD,JPY"})


def test_build_key_and_mapping_key(nb, mocked):
    """This function checks build key and mapping key."""
    add_route("dataflow/NB/EXR/latest", "structure_exr.xml")
    add_route("data/EXR/B.USD+JPY..SP", "exr_daily.csv")
    assert (
        nb.build_key("EXR", {"freq": "B", "base_cur": ["USD", "JPY"], "tenor": "SP"})
        == "B.USD+JPY..SP"
    )
    assert nb.build_key("EXR") == "..."
    assert len(nb.data("EXR", {"freq": "B", "base_cur": "USD+JPY", "tenor": "SP"})) == 4
    with pytest.raises(ValueError, match="Unknown dimension"):
        nb.build_key("EXR", {"currency": "USD"})


@pytest.mark.parametrize("codes", [[], (), pd.Series([], dtype=str), iter([])])
def test_mapping_key_refuses_an_empty_selection(nb, mocked, codes):
    """This function checks that an empty list of codes in a mapping is not read as every code."""
    add_route("dataflow/NB/EXR/latest", "structure_exr.xml")
    add_route("data/EXR/B...", "exr_daily.csv")
    with pytest.raises(ValueError, match=r"base_cur=.* names no code"):
        nb.data("EXR", {"freq": "B", "base_cur": codes})
    assert nb.build_key("EXR", {"freq": "B", "base_cur": None}) == "B..."


def test_availability_xml(nb, mocked):
    """This function checks availability xml."""
    add_route("availableconstraint/NB,EXR/B.USD.NOK.SP", "available_exr.xml")
    found = nb.availability("EXR", "B.USD.NOK.SP")
    assert found.flow == "NB,EXR"
    assert found.series == 2
    assert found.codes["BASE_CUR"] == ("USD", "JPY")
    assert found.start == pd.Timestamp("1960-01-04")


def test_availability_pinned_json(nb, mocked):
    """This function checks availability pinned json."""
    body = json.dumps(
        {
            "data": {
                "contentConstraints": [
                    {
                        "type": "Actual",
                        "cubeRegions": [
                            {"keyValues": [{"id": "BASE_CUR", "values": ["USD"]}]}
                        ],
                    }
                ]
            }
        }
    )
    add_route(
        "availableconstraint/NB,EXR,1.0/all", body, content_type="application/json"
    )
    assert nb.availability("NB,EXR,1.0").codes == {"BASE_CUR": ("USD",)}


@pytest.mark.parametrize(
    "body",
    [
        json.dumps({"data": {"contentConstraints": []}}),
        fixture("dataflows.xml"),
    ],
)
def test_availability_missing(nb, mocked, body):
    """This function checks availability missing."""
    add_route("availableconstraint/NB,EXR/all", body)
    with pytest.raises(NorgesBankError, match="no availability"):
        nb.availability("EXR")


def test_not_xml(nb, mocked):
    """This function checks not xml."""
    add_route("availableconstraint/NB,EXR/all", "<oops")
    with pytest.raises(NorgesBankError, match="not XML"):
        nb.availability("EXR")


# -- configuration -------------------------------------------------------------


def test_bad_locale():
    """This function checks bad locale."""
    with pytest.raises(ValueError, match="locale must be one of en, no"):
        NorgesBank(locale="de")


def test_rate_limit_is_a_ceiling():
    """This function checks rate limit is a ceiling."""
    with pytest.raises(RateLimitError):
        NorgesBank(requests_per_second=5)
    NorgesBank(requests_per_second=0.1).close()


def test_caller_session_is_not_closed(mocked):
    """This function checks caller session is not closed."""
    session = requests.Session()
    with NorgesBank(session=session, base_url=f"{BASE}/") as nb:
        assert nb.base_url == BASE
    assert session.adapters  # still usable
    session.close()


def test_repr():
    """This function checks that the repr names the locale and the timeout."""
    assert (
        repr(NorgesBank(locale="no", timeout=5)) == "NorgesBank(locale='no', timeout=5)"
    )


def test_user_agent_replaces_a_session_one():
    """This function checks that every request sends the client's User-Agent, even through a caller's session."""
    session = FakeSession(FakeResponse(text=fixture("exr_daily.csv")))
    session.headers["User-Agent"] = "someone-else/1.0"
    nb = NorgesBank(session=session)
    nb.data("EXR")
    ((method, url, kwargs),) = session.calls
    assert (method, url) == ("GET", f"{BASE}/data/EXR/all")
    assert kwargs["headers"]["User-Agent"] == nb.user_agent
    assert nb.user_agent.startswith("Mozilla/5.0 (compatible; norgesbank-client/")
    assert kwargs["timeout"] == pytest.approx(60.0)


def test_throttle_is_shared_by_host_and_port():
    """This function checks that the throttle key is the base URL's host, with its port if any."""
    assert NorgesBank()._throttle_key() == "data.norges-bank.no"
    assert (
        NorgesBank(base_url="http://localhost:8080/api")._throttle_key()
        == "localhost:8080"
    )


def test_request_is_logged(nb, mocked, caplog):
    """This function checks that each request and its status are logged at DEBUG."""
    add_route("data/EXR/all", "exr_daily.csv")
    with caplog.at_level("DEBUG", logger="norgesbank"):
        nb.data("EXR")
    assert "GET data/EXR/all format=sdmx-csv" in caplog.text
    assert "HTTP 200 for data/EXR/all" in caplog.text


def test_rate_limit_source():
    """This function checks rate limit source."""
    assert nbc.RATE_LIMIT.requests_per_second == pytest.approx(0.5)
    assert "no published limit" in nbc.RATE_LIMIT.source


# -- files -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "suffix"),
    [("to_csv", "csv"), ("to_excel", "xlsx"), ("to_parquet", "parquet")],
)
def test_files(nb, mocked, tmp_path, method, suffix):
    """This function checks files."""
    add_route(f"data/EXR/{EXR_KEY}", "exr_daily.csv")
    path = tmp_path / f"rates.{suffix}"
    assert getattr(nb, method)(path, "EXR", EXR_KEY, tidy=True) == 4
    assert path.stat().st_size > 0


def test_files_refuse_polars(nb, tmp_path):
    """This function checks files refuse polars."""
    with pytest.raises(ValueError, match="as_polars"):
        nb.to_csv(tmp_path / "x.csv", "EXR", as_polars=True)


def _exr(values):
    """This function returns the USD rows of the EXR fixture with new values for 2026-01-06."""
    head, *rows = fixture("exr_daily.csv").splitlines()
    usd = [r for r in rows if ",USD:" in r]
    usd[1] = usd[1].replace(",10.2000,", f",{values},")
    return "\n".join([head, *usd]) + "\n"


def test_update_csv(nb, mocked, tmp_path):
    """This function checks update csv."""
    path = tmp_path / "usd.csv"
    add_route("data/EXR/B.USD.NOK.SP", _exr("10.2000"))
    first = nb.update_csv(path, "EXR", "B.USD.NOK.SP", start="2026-01")
    assert len(first) == 2
    assert _sent(mocked)["startPeriod"] == "2026-01"

    # Nothing changed: the file is left alone; the look-back sets the start.
    stamp = path.stat().st_mtime_ns
    assert nb.update_csv(path, "EXR", "B.USD.NOK.SP").empty
    assert _sent(mocked)["startPeriod"] == "2025-12-07"  # 2026-01-06 less 30 days
    assert path.stat().st_mtime_ns == stamp

    # A revision overwrites the stored value.
    mocked.replace(
        responses.GET,
        f"{BASE}/data/EXR/B.USD.NOK.SP",
        body=_exr("10.3000"),
        content_type="text/csv",
    )
    changed = nb.update_csv(path, "EXR", "B.USD.NOK.SP", lookback_days=0)
    assert changed["value"].tolist() == [10.3]
    stored = pd.read_csv(path)
    assert stored["value"].tolist() == [10.1, 10.3]


def test_update_csv_default_lookback(nb, mocked, tmp_path):
    """This function checks update csv default lookback."""
    path = tmp_path / "usd.csv"
    path.write_text("date,freq,value,unit\n2026-03-31,B,1.0,\n", encoding="utf-8")
    add_route("data/EXR/all", "")
    assert nb.update_csv(path, "EXR").empty
    assert _sent(mocked)["startPeriod"] == "2026-03-01"


def test_update_csv_nothing_to_write(nb, mocked, tmp_path):
    """This function checks update csv nothing to write."""
    path = tmp_path / "none.csv"
    add_route("data/EXR/all", "")
    assert nb.update_csv(path, "EXR").empty
    assert not path.exists()


def test_update_csv_refuses_other_columns(nb, mocked, tmp_path):
    """This function checks that a stored file with other columns raises SchemaChangeError and is left alone."""
    path = tmp_path / "usd.csv"
    path.write_text("date,freq,value,unit\n2026-03-31,B,1.0,\n", encoding="utf-8")
    written = path.read_bytes()
    add_route("data/EXR/all", "exr_daily.csv")
    with pytest.raises(SchemaChangeError, match="base_cur"):
        nb.update_csv(path, "EXR")
    assert path.read_bytes() == written


def test_update_csv_no_dates(nb, mocked, tmp_path):
    """This function checks update csv no dates."""
    path = tmp_path / "blank.csv"
    path.write_text(
        "date,freq,base_cur,quote_cur,tenor,value,unit\n,,,,,,\n", encoding="utf-8"
    )
    add_route("data/EXR/all", "exr_daily.csv")
    nb.update_csv(path, "EXR")
    assert "startPeriod" not in _sent(mocked)


EXR_COLUMNS = "date,freq,base_cur,quote_cur,tenor,value,unit"


def _exr_answer(*rows):
    """This function returns an exchange-rate answer holding (frequency, currency, date, value) rows."""
    head = fixture("exr_daily.csv").splitlines()[0]
    lines = [
        f"dataflow,NB:EXR(1.0): Exchange rates,I,{freq}: x,{code}: x,NOK: x,SP: Spot,{day},{value},4,false,0: Units,C: x"
        for freq, code, day, value in rows
    ]
    return "\n".join([head, *lines]) + "\n"


def _write_exr(path, *rows):
    """This function stores a tidy extract of (currency, date, value, unit) business-day rows."""
    lines = [f"{day},B,{code},NOK,SP,{value},{unit}" for code, day, value, unit in rows]
    path.write_text("\n".join([EXR_COLUMNS, *lines]) + "\n", encoding="utf-8")


def _dates_by_currency(path):
    """This function returns the stored dates of each currency."""
    stored = pd.read_csv(path)
    return stored.groupby("base_cur")["date"].apply(list).to_dict()


def test_update_csv_fetches_a_new_series_from_the_files_start(nb, mocked, tmp_path):
    """This function checks that a series new to the file does not get the look-back window only."""
    path = tmp_path / "rates.csv"
    _write_exr(
        path,
        ("USD", "2026-01-05", 10.1, "NOK per USD"),
        ("USD", "2026-03-31", 10.2, "NOK per USD"),
    )
    add_route(
        "data/EXR/.USD+EUR+VND.NOK.SP",
        _exr_answer(
            ("B", "USD", "2026-03-31", 10.2),
            ("B", "VND", "2026-03-31", 0.4),
            ("M", "EUR", "2026-03", 11.5),
        ),
        params={**CSV_EN, "startPeriod": "2026-03-01"},
    )
    # The codes of the two new series, combined: the answer also holds others.
    add_route(
        "data/EXR/B+M.EUR+VND.NOK.SP",
        _exr_answer(
            ("B", "VND", "2026-01-05", 0.3),
            ("B", "VND", "2026-03-31", 0.4),
            ("M", "EUR", "2026-02", 11.4),
            ("M", "EUR", "2026-03", 11.5),
            ("M", "VND", "2026-02", 0.35),
        ),
        params={**CSV_EN, "startPeriod": "2026-01-05"},
    )
    changed = nb.update_csv(path, "EXR", ".USD+EUR+VND.NOK.SP")
    assert _dates_by_currency(path) == {
        "EUR": ["2026-02-01", "2026-03-01"],
        "USD": ["2026-01-05", "2026-03-31"],
        "VND": ["2026-01-05", "2026-03-31"],
    }
    assert len(changed) == 4
    # The file now holds the three series: one request is enough again.
    before = len(mocked.calls)
    mocked.replace(
        responses.GET,
        f"{BASE}/data/EXR/.USD+EUR+VND.NOK.SP",
        body=_exr_answer(("B", "USD", "2026-03-31", 10.2)),
        content_type="text/csv",
    )
    assert nb.update_csv(path, "EXR", ".USD+EUR+VND.NOK.SP").empty
    assert len(mocked.calls) == before + 1


@pytest.mark.parametrize(
    ("first", "start"),
    [("2026-03-30", None), ("2026-01-05", "2026-03")],
)
def test_update_csv_new_series_inside_the_fetched_period(
    nb, mocked, tmp_path, first, start
):
    """This function checks that nothing more is asked when the period fetched reaches back far enough, or was given."""
    path = tmp_path / "rates.csv"
    _write_exr(
        path,
        ("USD", first, 10.1, "NOK per USD"),
        ("USD", "2026-03-31", 10.2, "NOK per USD"),
    )
    add_route(
        "data/EXR/B..NOK.SP",
        _exr_answer(("B", "USD", "2026-03-31", 10.2), ("B", "VND", "2026-03-31", 0.4)),
    )
    assert len(nb.update_csv(path, "EXR", "B..NOK.SP", start)) == 1
    assert len(mocked.calls) == 1


def test_update_csv_new_series_without_an_answer_of_its_own(
    nb, mocked, tmp_path, caplog
):
    """This function checks that a new series which cannot be completed is named in a warning."""
    path = tmp_path / "rates.csv"
    _write_exr(
        path,
        ("USD", "2026-01-05", 10.1, "NOK per USD"),
        ("USD", "2026-03-31", 10.2, "NOK per USD"),
    )
    add_route(
        "data/EXR/B..NOK.SP",
        _exr_answer(("B", "USD", "2026-03-31", 10.2), ("B", "VND", "2026-03-31", 0.4)),
    )
    add_route("data/EXR/B.VND.NOK.SP", "No Results Found", status=404)
    with caplog.at_level("WARNING", logger="norgesbank"):
        assert len(nb.update_csv(path, "EXR", "B..NOK.SP")) == 1
    assert "B.VND.NOK.SP" in caplog.text
    assert "start='2026-01-05'" in caplog.text


@pytest.mark.parametrize("start", [None, "2026-03"])
def test_update_csv_corrects_the_unit_of_stored_krone_indices(
    nb, mocked, tmp_path, start
):
    """This function checks that a file with ``NOK per I44`` does not end up with two units for one series."""
    path = tmp_path / "rates.csv"
    _write_exr(
        path,
        ("I44", "2026-01-05", 110.123, "NOK per I44"),
        ("I44", "2026-03-31", 111.0, "NOK per I44"),
        ("USD", "2026-01-05", 10.1, "NOK per USD"),
        ("USD", "2026-03-31", 10.2, "NOK per USD"),
    )
    add_route(
        "data/EXR/B..NOK.SP",
        _exr_answer(
            ("B", "I44", "2026-03-31", 111.0), ("B", "USD", "2026-03-31", 10.2)
        ),
    )
    changed = nb.update_csv(path, "EXR", "B..NOK.SP", start)
    assert changed["unit"].tolist() == ["index", "index"]
    stored = pd.read_csv(path)
    assert stored["unit"].tolist() == ["index", "index", "NOK per USD", "NOK per USD"]
    assert stored["value"].tolist() == [110.123, 111.0, 10.1, 10.2]
    assert nb.update_csv(path, "EXR", "B..NOK.SP", start).empty


def test_update_csv_file_with_three_policy_rates(nb, mocked, tmp_path):
    """This function checks a file saved when policy_rate() returned three rates: all go on, or the key is refused."""
    path = tmp_path / "policy.csv"
    add_route("data/IR/B.KPRA", "ir_policy.csv")
    add_route("data/IR/B.KPRA.SD.R", policy_rates("SD"))
    nb.data("IR", "B.KPRA", tidy=True).iloc[[0, 2, 4]].to_csv(path, index=False)
    written = path.read_bytes()
    for start in (None, "2026"):
        with pytest.raises(ValueError, match=r"also holds .* OL, RR.*delete"):
            nb.update_csv(path, "IR", "B.KPRA.SD.R", start)
    assert path.read_bytes() == written

    # The key of all three goes on with all three.
    changed = nb.update_csv(path, "IR", "B.KPRA")
    assert changed["tenor"].tolist() == ["OL", "RR", "SD"]
    assert pd.read_csv(path).groupby("date").size().tolist() == [3, 3]


def test_update_csv_policy_rates_in_a_file_with_another_column_order(
    nb, mocked, tmp_path
):
    """This function checks that the key is compared by the dimensions' order, not by the file's columns."""
    path = tmp_path / "policy.csv"
    add_route("data/IR/B.KPRA", "ir_policy.csv")
    add_route("data/IR/B.KPRA.SD.R", policy_rates("SD"))
    rates = nb.data("IR", "B.KPRA", tidy=True).iloc[[0, 2, 4]]
    rates[["tenor", *rates.columns.drop("tenor")]].to_csv(path, index=False)
    with pytest.raises(ValueError, match="also holds the rates with tenor OL, RR,"):
        nb.update_csv(path, "IR", "B.KPRA.SD.R")
    assert len(nb.update_csv(path, "IR", "B.KPRA")) == 3


def test_update_csv_file_with_the_policy_rate_alone(nb, mocked, tmp_path):
    """This function checks that a file holding the policy rate alone is updated with its key."""
    path = tmp_path / "policy.csv"
    add_route("data/IR/B.KPRA.SD.R", policy_rates("SD"))
    nb.policy_rate(tidy=True).head(1).to_csv(path, index=False)
    assert len(nb.update_csv(path, "IR", "B.KPRA.SD.R")) == 1
    assert pd.read_csv(path)["date"].tolist() == ["2026-01-05", "2026-01-06"]


@pytest.mark.parametrize(
    ("content", "days", "message"),
    [
        ("date,value\n2026-01-01,1\n", -1, "zero or more"),
        ("date,value\n2026-01-01,1\n", True, "zero or more"),
        ("key,obs_value\nB,1\n", 30, "not a tidy extract"),
    ],
)
def test_update_csv_errors(nb, tmp_path, content, days, message):
    """This function checks update csv errors."""
    path = tmp_path / "bad.csv"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        nb.update_csv(path, "EXR", lookback_days=days)


# -- helpers -----------------------------------------------------------------------


def test_detail_is_short():
    """This function checks detail is short."""
    assert len(nbc._detail("x" * 1000)) == 300
