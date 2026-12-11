"""HTTP client for Norges Bank's open data API (SDMX REST).

The public entry point is :class:`NorgesBank`. It wraps the SDMX REST service
at ``https://data.norges-bank.no/api`` (a Fusion Registry): the dataflow list,
a dataflow's structure, the codes that have data, and the data themselves,
returned as the long, wide or tidy :class:`pandas.DataFrame` shared with the
author's other SDMX wrappers. Parsing is :mod:`wrapkit.sdmx`'s; this module
builds the requests, unpacks Norges Bank's labelled SDMX-CSV and maps errors.
"""

from __future__ import annotations

import csv
import io
import numbers
import re
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast, overload
from urllib.parse import urlsplit

import pandas as pd
import requests
from wrapkit import sdmx
from wrapkit.frames import as_polars as _to_polars
from wrapkit.http import RateLimit, RetryPolicy, Throttle, get_with_retries, user_agent
from wrapkit.incremental import read_existing, select_new, upsert
from wrapkit.io import write_frame
from wrapkit.log import package_logger

from norgesbank.exceptions import (
    BotChallengeError,
    NorgesBankError,
    NorgesBankHTTPError,
)

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Mapping, Sequence
    from typing import Self

    import polars as pl

DEFAULT_BASE_URL = "https://data.norges-bank.no/api"
DEFAULT_TIMEOUT = 60.0
#: The maintenance agency of every Norges Bank dataflow.
AGENCY = "NB"
#: The languages of labels (``locale``): English or Norwegian.
LOCALES = ("en", "no")
# update_csv re-fetches this many days before the earliest of the series'
# last stored dates. Rates and exchange rates are rarely revised.
DEFAULT_LOOKBACK_DAYS = 30

# Norges Bank publishes no request limit for the API (none is stated on the
# open-data pages, read 2026-12-11; data.norges-bank.no/robots.txt sets no
# Crawl-delay, and www.norges-bank.no/robots.txt asks crawlers for 5 s). The
# client keeps to one request every two seconds. Every client of the same host
# shares this budget in the process.
RATE_LIMIT = RateLimit(
    requests_per_second=0.5,
    source=(
        "no published limit; client default (none stated at "
        "https://www.norges-bank.no/en/topics/statistics/open-data/, "
        "read 2026-12-11)"
    ),
)

# Retries for transient failures (429, 5xx, dropped connections). A numeric
# Retry-After is honoured in full up to two minutes; every attempt waits on
# the throttle.
RETRY_POLICY = RetryPolicy(max_retries=3)

# The package logger. As a library it only emits records; its NullHandler keeps
# them silent until an application (or the CLI) attaches a handler. The API is
# public and keyless, so there is nothing to redact.
_log = package_logger("norgesbank")

_SOURCE = "Norges Bank"
_REPO = "https://github.com/hmorao95/norgesbank-client"

# A 404 body meaning "nothing matches the query" rather than "no such
# dataflow". Fusion Registry writes "No Results Found" or "No data for data
# query"; NSI services write "NoRecordsFound".
_NO_DATA = re.compile(
    r"no\s+(?:results|data|records)\s+(?:found|for)|norecordsfound", re.IGNORECASE
)

# SDMX-CSV 2.0 with ``labels=both``, as ``format=sdmx-csv`` answers: a header
# cell is ``ID:Name``, a coded cell ``CODE: Name`` and the dataflow cell
# ``NB:EXR(1.0): Exchange rates``.
_CODED = re.compile(r"^([A-Za-z0-9_@$\-.]+): (.*)$", re.DOTALL)
_STRUCTURE_ID = re.compile(r"^(.+?\([^)]*\)): (.*)$", re.DOTALL)
_LEAD = ("STRUCTURE", "STRUCTURE_ID", "STRUCTURE_NAME", "ACTION")

# Markup in an error body, removed for the one-line message.
_TAGS = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"\s+")
_DETAIL_CHARS = 300


def _version() -> str:
    """Return the installed version, for the User-Agent.

    Returns:
        The distribution's version, or ``0.0.0`` when it is not installed.
    """
    try:
        return metadata.version("norgesbank-client")
    except metadata.PackageNotFoundError:  # pragma: no cover - running from a checkout
        return "0.0.0"


class NorgesBank:
    """A thin, typed wrapper over Norges Bank's open data API.

    Example:
        >>> nb = NorgesBank()
        >>> nb.exchange_rates("USD+EUR", start="2024", tidy=True).columns.tolist()
        ['date', 'freq', 'base_cur', 'quote_cur', 'tenor', 'value', 'unit']

    The client can be used as a context manager to ensure the underlying HTTP
    session is closed::

        with NorgesBank() as nb:
            nb.policy_rate(start="2020")
    """

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        locale: str = "en",
        timeout: float = DEFAULT_TIMEOUT,
        session: requests.Session | None = None,
        requests_per_second: float | None = None,
    ) -> None:
        """Configure the client.

        There is no response cache: every call asks the service.

        Args:
            base_url: Root URL of the API.
            locale: Language of the labels, ``"en"`` (default) or ``"no"``.
            timeout: Per-request timeout in seconds.
            session: An existing :class:`requests.Session` to reuse. When
                omitted, the client creates and owns one.
            requests_per_second: Request rate. ``None`` (default) or ``0``
                means :data:`RATE_LIMIT`, one request every two seconds; a
                slower rate is allowed. Every client of the same host shares
                one budget.

        Raises:
            ValueError: If ``locale`` is not ``"en"`` or ``"no"``.
            RateLimitError: If ``requests_per_second`` is faster than
                :data:`RATE_LIMIT` (``wrapkit.http.RateLimitError``).
        """  # ruff: ignore[extraneous-docstring-exception] - RateLimitError propagates from wrapkit Throttle
        language = str(locale).strip().lower()
        if language not in LOCALES:
            msg = f"locale must be one of {', '.join(LOCALES)}, got {locale!r}."
            raise ValueError(msg)
        self.locale = language
        # Strip a trailing slash so path joins never produce a double slash.
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._session = session or requests.Session()
        self._owns_session = session is None
        # Sent with every request, also on a session the caller passed in.
        self._headers = {
            "User-Agent": user_agent("norgesbank-client", _version(), _REPO)
        }
        # One throttle per host, shared by every client in the process, gates
        # every network request (retries included).
        self._throttle = Throttle(
            requests_per_second,
            _log,
            limit=RATE_LIMIT,
            key=urlsplit(self.base_url).netloc or self.base_url,
        )
        # In-memory memos, per client: never written to disk.
        self._flows: pd.DataFrame | None = None
        self._structures: dict[tuple[str, str, str | None], sdmx.Structure] = {}

    def __enter__(self) -> Self:
        """Return ``self`` for use in a ``with`` block."""
        return self

    def __exit__(self, *_exc: object) -> None:
        """Close the session on context-manager exit."""
        self.close()

    def close(self) -> None:
        """Close the underlying HTTP session if this client created it."""
        if self._owns_session:
            self._session.close()

    # -- low-level ---------------------------------------------------------

    def _request(
        self,
        path: str,
        params: Mapping[str, str] | None = None,
        *,
        missing_ok: bool = False,
    ) -> str | None:
        """Perform a GET request and return the body as text.

        Every request goes through here: the throttle, retries, UTF-8
        decoding, bot-challenge detection and error mapping.

        Args:
            path: The path below the base URL (``data/EXR/B.USD.NOK.SP``).
            params: The query parameters.
            missing_ok: Return ``None`` for a 404 that means "no data".

        Returns:
            The body (without a byte-order mark), or ``None`` for "no data".

        Raises:
            BotChallengeError: If the CDN answered with a bot challenge.
            NorgesBankHTTPError: If the status is not a success code.
        """
        url = f"{self.base_url}/{path}"
        response = get_with_retries(
            self._session,
            url,
            policy=RETRY_POLICY,
            throttle=self._throttle,
            logger=_log,
            label=path,
            params=dict(params or {}),
            headers=self._headers,
            timeout=self.timeout,
        )
        # The service declares UTF-8; pin it so labels never depend on guessing.
        response.encoding = "utf-8"
        if _is_challenge(response):
            raise BotChallengeError(response.url)
        text = response.text.removeprefix("\ufeff")
        if (
            response.status_code == requests.codes.not_found
            and missing_ok
            and _NO_DATA.search(text)
        ):
            _log.debug("No data for %s", path)
            return None
        if not response.ok:
            raise NorgesBankHTTPError(response.status_code, response.url, _detail(text))
        return text

    def _text(self, path: str, params: Mapping[str, str] | None = None) -> str:
        """Return the body of a request that must succeed.

        Args:
            path: The path below the base URL.
            params: The query parameters.

        Returns:
            The body.

        Raises:
            NorgesBankError: If the service answered "no data" (never, as
                ``missing_ok`` is off).
        """
        text = self._request(path, params)
        if text is None:  # pragma: no cover - only with missing_ok=True
            msg = f"No answer from {_SOURCE} for {path}."
            raise NorgesBankError(msg)
        return text

    # -- structure -----------------------------------------------------------

    def dataflows(self, search: str | None = None) -> pd.DataFrame:
        """List the dataflows (datasets) of the API.

        One request (``dataflow/all/all/latest``, stubs only), remembered by
        the client.

        Args:
            search: Keep only the dataflows whose id or name contains this
                text (case-insensitive).

        Returns:
            Columns ``agency``, ``flow``, ``version``, ``name`` and
            ``structure`` (the data structure's id), sorted by flow.
        """
        if self._flows is None:
            text = self._text("dataflow/all/all/latest", {"detail": "allstubs"})
            parse = (
                sdmx.parse_dataflows_json
                if _is_json(text)
                else sdmx.parse_dataflows_xml
            )
            self._flows = parse(text, source=_SOURCE, error=NorgesBankError)
            _log.info("Found %d dataflows", len(self._flows))
        flows = self._flows
        if search:
            needle = str(search).lower()
            hit = flows["flow"].str.lower().str.contains(needle, regex=False) | flows[
                "name"
            ].str.lower().str.contains(needle, regex=False)
            flows = flows[hit]
        return flows.reset_index(drop=True)

    def structure(self, flow: str) -> sdmx.Structure:
        """Fetch a dataflow's structure: dimensions, attributes and code lists.

        One request (``dataflow/NB/{id}/latest?references=descendants``) the
        first time; remembered by the client.

        Args:
            flow: The dataflow: ``EXR``, ``NB,EXR`` or ``NB,EXR,1.0``.

        Returns:
            The parsed structure (see :class:`wrapkit.sdmx.Structure`).
        """
        ref = _flow(flow)
        memo = (ref.agency or AGENCY, ref.id, ref.version)
        if memo not in self._structures:
            text = self._text(
                f"dataflow/{ref.structure_path()}", {"references": "descendants"}
            )
            parse = (
                sdmx.parse_structure_json
                if _is_json(text)
                else sdmx.parse_structure_xml
            )
            self._structures[memo] = parse(
                text, ref, source=_SOURCE, error=NorgesBankError
            )
        return self._structures[memo]

    def dimensions(self, flow: str) -> pd.DataFrame:
        """Describe the dimensions of a dataflow's series key, in key order.

        Args:
            flow: The dataflow (see :meth:`structure`).

        Returns:
            Columns ``position``, ``dimension`` (the id), ``name`` (the
            concept's name), ``codelist`` and ``codes`` (how many codes the
            list has).
        """
        spec = self.structure(flow)
        rows = [
            {
                "position": dim.position,
                "dimension": dim.id,
                "name": sdmx.concept_name(spec, dim),
                "codelist": dim.codelist[1] if dim.codelist else "",
                "codes": len(spec.codelists.get(dim.codelist, {}))
                if dim.codelist
                else 0,
            }
            for dim in spec.dimensions
        ]
        return pd.DataFrame(
            rows, columns=["position", "dimension", "name", "codelist", "codes"]
        )

    def codes(
        self,
        flow: str,
        dimension: str,
        search: str | None = None,
        *,
        with_data: bool = False,
    ) -> pd.DataFrame:
        """List the codes of one dimension (or attribute) of a dataflow.

        Args:
            flow: The dataflow (see :meth:`structure`).
            dimension: The dimension id, in any case (``base_cur``).
            search: Keep only codes whose code or name contains this text
                (case-insensitive).
            with_data: Keep only the codes that have data (one more request,
                see :meth:`availability`).

        Returns:
            Columns ``code`` and ``name``, in the code list's order.

        Raises:
            ValueError: If the dataflow has no such dimension.
        """
        spec = self.structure(flow)
        wanted = str(dimension).strip().upper()
        found = {c.id.upper(): c for c in (*spec.dimensions, *spec.attributes)}.get(
            wanted
        )
        if found is None:
            dims = ", ".join(d.id for d in spec.dimensions)
            msg = f"{spec.flow.id} has no dimension {dimension!r}; its dimensions are {dims}."
            raise ValueError(msg)
        listing = spec.codelists.get(found.codelist, {}) if found.codelist else {}
        frame = pd.DataFrame(
            {"code": list(listing), "name": list(listing.values())},
            columns=["code", "name"],
        )
        if with_data:
            have = set(self.availability(flow).codes.get(found.id, ()))
            frame = frame[frame["code"].isin(have)]
        if search:
            needle = str(search).lower()
            hit = frame["code"].str.lower().str.contains(needle, regex=False) | frame[
                "name"
            ].str.lower().str.contains(needle, regex=False)
            frame = frame[hit]
        return frame.reset_index(drop=True)

    def build_key(self, flow: str, values: Mapping[str, object] | None = None) -> str:
        """Build a series key from dimension values, in the structure's order.

        Args:
            flow: The dataflow (see :meth:`structure`).
            values: Dimension id (any case) to a code, a ``+``-joined string
                of codes, a list of codes or ``None`` (any). A dimension left
                out is a wildcard.

        Returns:
            The key, such as ``B.USD+EUR.NOK.SP``.
        """
        spec = self.structure(flow)
        return sdmx.build_key([d.id for d in spec.dimensions], dict(values or {}))

    def availability(
        self, flow: str, key: str | Mapping[str, object] | None = None
    ) -> sdmx.Availability:
        """Ask which codes (and periods) have data, for a dataflow or a key.

        One request: ``availableconstraint/NB,{id}/{key}``.

        Args:
            flow: The dataflow (see :meth:`structure`).
            key: Restrict to this key (see :meth:`data`); everything when
                ``None``.

        Returns:
            The "actual" content constraint: the codes with data per
            dimension and, when the service gives them, the series and
            observation counts, the time range and the update time.

        Raises:
            NorgesBankError: If the answer holds no actual constraint.
        """
        ref = _flow(flow)
        target = f"{ref.agency or AGENCY},{ref.id}" + (
            f",{ref.version}" if ref.version else ""
        )
        text = self._text(f"availableconstraint/{target}/{self._key(flow, key)}")
        if _is_json(text):
            found = sdmx.actual_constraint_json(
                sdmx.parse_json(text, source=_SOURCE, error=NorgesBankError)
            )
            if found is not None:
                return sdmx.availability_json(found)
        else:
            root = sdmx.parse_xml(text, source=_SOURCE, error=NorgesBankError)
            if constraints := sdmx.actual_constraints_xml(root):
                return sdmx.availability_xml(constraints[0])
        msg = f"{_SOURCE} sent no availability for {ref.text()}."
        raise NorgesBankError(msg)

    # -- data ----------------------------------------------------------------

    def _key(self, flow: str, key: str | Mapping[str, object] | None) -> str:
        """Turn a key argument into the key's text.

        Args:
            flow: The dataflow (for a mapping key, its structure is needed).
            key: A key string, a mapping of dimension values, or ``None``.

        Returns:
            The key (``all`` for everything).
        """
        if key is None:
            return "all"
        if isinstance(key, str):
            return sdmx.key_text(key, example="B.USD.NOK.SP")
        return self.build_key(flow, key) or "all"

    @overload
    def data(
        self,
        flow: str,
        key: str | Mapping[str, object] | None = ...,
        start: str | dt.date | None = ...,
        end: str | dt.date | None = ...,
        *,
        first_n: int | None = ...,
        last_n: int | None = ...,
        labels: bool = ...,
        wide: bool = ...,
        tidy: bool = ...,
        as_polars: Literal[False] = ...,
    ) -> pd.DataFrame: ...

    @overload
    def data(
        self,
        flow: str,
        key: str | Mapping[str, object] | None = ...,
        start: str | dt.date | None = ...,
        end: str | dt.date | None = ...,
        *,
        first_n: int | None = ...,
        last_n: int | None = ...,
        labels: bool = ...,
        wide: bool = ...,
        tidy: bool = ...,
        as_polars: Literal[True],
    ) -> pl.DataFrame: ...

    def data(  # ruff: ignore[too-many-parameters] - the SDMX data query's options
        self,
        flow: str,
        key: str | Mapping[str, object] | None = None,
        start: str | dt.date | None = None,
        end: str | dt.date | None = None,
        *,
        first_n: int | None = None,
        last_n: int | None = None,
        labels: bool = True,
        wide: bool = False,
        tidy: bool = False,
        as_polars: bool = False,
    ) -> pd.DataFrame | pl.DataFrame:
        """Fetch observations of a dataflow.

        One request: ``data/{flow}/{key}?format=sdmx-csv``. A mapping key
        needs the structure too (one more request, the first time).

        Args:
            flow: The dataflow: ``EXR``, ``NB,EXR`` or ``NB,EXR,1.0``.
            key: Codes joined by dots, ``+`` between alternatives and an
                empty part for any (``B.USD+EUR.NOK.SP``); a mapping of
                dimension values (see :meth:`build_key`); ``None`` or
                ``"all"`` for every series.
            start: First period: ``2024``, ``2024-Q2``, ``2024-06``,
                ``2024-06-03`` or a date.
            end: Last period, inclusive; a coarser label covers its whole
                period.
            first_n: Only the first ``n`` observations of each series.
            last_n: Only the last ``n`` observations of each series.
            labels: Keep the label columns (``base_cur_label``, ...) in the
                long frame.
            wide: Return ``date`` plus one column per series key.
            tidy: Return the tidy shape (``date``, the dimensions, ``value``,
                ``unit``).
            as_polars: Return a ``polars.DataFrame`` (needs the ``polars``
                extra).

        Returns:
            The long frame (one row per series and observation: ``key``, each
            dimension's code and label, ``time_period``, ``date``,
            ``obs_value`` and the attributes), sorted by key then date, or
            the wide or tidy shape. Empty when nothing matches.

        Raises:
            ValueError: If both ``wide`` and ``tidy`` are asked for, or an
                argument is not valid.
        """
        if wide and tidy:
            msg = "Pass wide=True or tidy=True, not both."
            raise ValueError(msg)
        ref = _flow(flow)
        params = {"format": "sdmx-csv", "locale": self.locale}
        for name, value in (("startPeriod", start), ("endPeriod", end)):
            if (
                bound := sdmx.period_bound(value, name.removesuffix("Period"))
            ) is not None:
                params[name] = bound
        for name, count in (
            ("firstNObservations", first_n),
            ("lastNObservations", last_n),
        ):
            if count is not None:
                params[name] = str(_positive(count, name))
        key_text = self._key(flow, key)
        text = self._request(
            f"data/{_data_ref(ref)}/{key_text}", params, missing_ok=True
        )
        long = _long_frame(text or "", labels=labels)
        _log.info("Fetched %d observations of %s/%s", len(long), ref.id, key_text)
        if wide:
            result = sdmx.to_wide(long)
        elif tidy:
            result = _tidy(long)
        else:
            result = long
        return _to_polars(result, "norgesbank-client") if as_polars else result

    # -- convenience -------------------------------------------------------

    def exchange_rates(  # ruff: ignore[too-many-parameters] - the data query's options
        self,
        currencies: str | Sequence[str] | None = None,
        start: str | dt.date | None = None,
        end: str | dt.date | None = None,
        *,
        freq: str = "B",
        last_n: int | None = None,
        wide: bool = False,
        tidy: bool = False,
    ) -> pd.DataFrame:
        """Fetch Norges Bank's exchange rates against the krone (dataflow ``EXR``).

        The rates are NOK per unit (or per 100 units, see ``unit_mult``) of
        the base currency, fixed around 14:15 CET.

        Args:
            currencies: Base currencies: ``"USD"``, ``"USD+EUR"`` or a list;
                ``None`` for all.
            start: First period (see :meth:`data`).
            end: Last period, inclusive.
            freq: ``B`` (business days, default), ``M``, ``Q`` or ``A``.
            last_n: Only the last ``n`` observations of each series.
            wide: One column per series key.
            tidy: The tidy shape; ``unit`` reads ``NOK per 100 JPY``.

        Returns:
            The observations (see :meth:`data`).
        """
        key = f"{freq}.{sdmx.codes_text(currencies)}.NOK.SP"
        return self.data("EXR", key, start, end, last_n=last_n, wide=wide, tidy=tidy)

    def policy_rate(
        self,
        start: str | dt.date | None = None,
        end: str | dt.date | None = None,
        *,
        freq: str = "B",
        last_n: int | None = None,
        tidy: bool = False,
    ) -> pd.DataFrame:
        """Fetch Norges Bank's policy rate, the sight deposit rate (``IR``, ``KPRA``).

        Args:
            start: First period (see :meth:`data`).
            end: Last period, inclusive.
            freq: ``B`` (business days, default), ``M`` or ``A``.
            last_n: Only the last ``n`` observations.
            tidy: The tidy shape.

        Returns:
            The observations (see :meth:`data`).
        """
        return self.data("IR", f"{freq}.KPRA", start, end, last_n=last_n, tidy=tidy)

    def nowa(
        self,
        start: str | dt.date | None = None,
        end: str | dt.date | None = None,
        *,
        freq: str = "B",
        last_n: int | None = None,
        tidy: bool = False,
    ) -> pd.DataFrame:
        """Fetch NOWA, the Norwegian overnight weighted average (``SHORT_RATES``).

        Every NOWA series of the frequency comes back (the rate and, where
        published, its volume and qualifiers); they differ in the later
        dimensions of the key.

        Args:
            start: First period (see :meth:`data`).
            end: Last period, inclusive.
            freq: ``B`` (business days, default), ``M`` or ``A``.
            last_n: Only the last ``n`` observations of each series.
            tidy: The tidy shape.

        Returns:
            The observations (see :meth:`data`).
        """
        return self.data(
            "SHORT_RATES", f"{freq}.NOWA", start, end, last_n=last_n, tidy=tidy
        )

    # -- files -----------------------------------------------------------------

    def to_csv(
        self,
        path: str | Path,
        flow: str,
        key: str | Mapping[str, object] | None = None,
        **kwargs: object,
    ) -> int:
        """Write observations to a CSV file.

        Args:
            path: The destination.
            flow: The dataflow.
            key: The key (see :meth:`data`).
            **kwargs: Further :meth:`data` arguments (``start``, ``tidy``, ...).

        Returns:
            The number of rows written.
        """
        return self._to_file(path, "csv", flow, key, kwargs)

    def to_excel(
        self,
        path: str | Path,
        flow: str,
        key: str | Mapping[str, object] | None = None,
        **kwargs: object,
    ) -> int:
        """Write observations to an Excel workbook (``.xlsx``).

        Args:
            path: The destination.
            flow: The dataflow.
            key: The key (see :meth:`data`).
            **kwargs: Further :meth:`data` arguments.

        Returns:
            The number of rows written.
        """
        return self._to_file(path, "excel", flow, key, kwargs)

    def to_parquet(
        self,
        path: str | Path,
        flow: str,
        key: str | Mapping[str, object] | None = None,
        **kwargs: object,
    ) -> int:
        """Write observations to a Parquet file.

        Args:
            path: The destination.
            flow: The dataflow.
            key: The key (see :meth:`data`).
            **kwargs: Further :meth:`data` arguments.

        Returns:
            The number of rows written.
        """
        return self._to_file(path, "parquet", flow, key, kwargs)

    def _to_file(
        self,
        path: str | Path,
        fmt: Literal["csv", "excel", "parquet"],
        flow: str,
        key: str | Mapping[str, object] | None,
        options: Mapping[str, object],
    ) -> int:
        """Fetch observations and write them in one format.

        Args:
            path: The destination.
            fmt: The format.
            flow: The dataflow.
            key: The key.
            options: Further :meth:`data` arguments.

        Returns:
            The number of rows written.

        Raises:
            ValueError: If ``as_polars`` is passed.
        """
        if "as_polars" in options:
            msg = "as_polars does not apply to file output."
            raise ValueError(msg)
        # The options are data()'s own keywords, checked there.
        frame = cast(
            "pd.DataFrame", self.data(flow, key, **cast("dict[str, Any]", options))
        )
        written = write_frame(frame, path, fmt)
        _log.info("Wrote %d rows to %s", len(frame), written)
        return len(frame)

    def update_csv(
        self,
        path: str | Path,
        flow: str,
        key: str | Mapping[str, object] | None = None,
        start: str | dt.date | None = None,
        end: str | dt.date | None = None,
        *,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    ) -> pd.DataFrame:
        """Keep a tidy CSV up to date with new and revised observations.

        The first run writes the full extract (from ``start``). Later runs
        re-fetch from ``lookback_days`` before the earliest of the series'
        last stored dates, append new rows, overwrite revised values and keep
        older history. An unchanged file is not touched. Use the same flow and
        key on every run.

        Args:
            path: The CSV to create or update.
            flow: The dataflow.
            key: The key (see :meth:`data`).
            start: First period of the first run; replaces the look-back when
                given.
            end: Last period, inclusive.
            lookback_days: Days re-fetched before the earliest of the series'
                last stored dates.

        Returns:
            The rows added or revised (empty when the file was up to date).
        """
        path = Path(path)
        stored = path.exists() and path.stat().st_size > 0
        if stored and start is None:
            start = _lookback_start(path, lookback_days)
        fresh = self.data(flow, key, start, end, tidy=True)
        if not stored:
            if not fresh.empty:
                write_frame(fresh, path, "csv")
                _log.info("Created %s with %d rows", path, len(fresh))
            return fresh
        dims = [c for c in fresh.columns if c not in {"date", "value", "unit"}]
        existing = read_existing(path, fresh, ["value"], text_cols=dims)
        changed = select_new(fresh, existing, ["date", *dims], ["value", "unit"])
        if changed.empty:
            _log.info("%s is up to date", path)
            return changed
        merged = upsert(existing, fresh, ["date", *dims], [*dims, "date"])
        write_frame(merged, path, "csv")
        _log.info("Added or revised %d rows in %s", len(changed), path)
        return changed.reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _flow(flow: str) -> sdmx.FlowRef:
    """Parse a dataflow reference; a bare id belongs to Norges Bank.

    Args:
        flow: ``EXR``, ``NB,EXR`` or ``NB,EXR,1.0``.

    Returns:
        The reference, with ``NB`` as the agency of a bare id.
    """
    return sdmx.parse_flow(flow, default_agency=AGENCY, example="NB,EXR")


def _data_ref(ref: sdmx.FlowRef) -> str:
    """Return the dataflow part of a data path.

    The bare id is the form Norges Bank documents (``data/EXR/...``); a
    pinned version or another agency needs the full reference.

    Args:
        ref: The dataflow.

    Returns:
        ``EXR``, or ``AGENCY,ID[,VERSION]``.
    """
    if ref.agency in {None, AGENCY} and ref.version is None:
        return ref.id
    return ref.text()


def _positive(count: object, name: str) -> int:
    """Check a ``firstNObservations``/``lastNObservations`` count.

    Args:
        count: The count.
        name: The parameter, for the message.

    Returns:
        The count.

    Raises:
        ValueError: If it is not a whole number of at least 1.
    """
    if (
        isinstance(count, numbers.Integral)
        and not isinstance(count, bool)
        and int(count) >= 1
    ):
        return int(count)
    msg = f"{name} must be a whole number of at least 1, got {count!r}."
    raise ValueError(msg)


def _is_json(text: str) -> bool:
    """Tell an SDMX-JSON message from an SDMX-ML one.

    Args:
        text: The body.

    Returns:
        Whether it starts like JSON.
    """
    return text.lstrip().startswith("{")


def _is_challenge(response: requests.Response) -> bool:
    """Tell whether the CDN answered with a bot challenge instead of data.

    Args:
        response: The answer.

    Returns:
        Whether it is a Cloudflare challenge.
    """
    if response.headers.get("cf-mitigated", "").lower() == "challenge":
        return True
    if "html" not in response.headers.get("Content-Type", "").lower():
        return False
    head = response.text[:4000]
    return "Just a moment" in head or "challenge-platform" in head


def _detail(text: str) -> str:
    """Make a one-line message from an error body.

    Args:
        text: The body (plain text, XML or HTML).

    Returns:
        Its text without markup, at most 300 characters.
    """
    plain = _SPACES.sub(" ", _TAGS.sub(" ", text)).strip()
    return plain[:_DETAIL_CHARS]


def _split(cell: str, pattern: re.Pattern[str]) -> tuple[str, str]:
    """Split a labelled cell into its code and label.

    Args:
        cell: ``CODE: Name``, or a plain value.
        pattern: The pattern with the code and label groups.

    Returns:
        The code and label (an empty label for a plain value).
    """
    if m := pattern.match(cell):
        return m[1], m[2]
    return cell, ""


def _paired_csv(text: str) -> str:
    """Rewrite ``labels=both`` SDMX-CSV 2.0 as one code and one label column each.

    Norges Bank's ``format=sdmx-csv`` heads each component ``ID:Name`` and
    writes a coded value as ``CODE: Name`` in one cell. :mod:`wrapkit.sdmx`
    reads labels in a column of their own, so each component becomes two
    columns (code, label) and the dataflow cell becomes ``STRUCTURE_ID`` and
    ``STRUCTURE_NAME``. A column is coded when every one of its filled cells
    reads ``CODE: Name``; the period, the value and free text are kept whole
    with an empty label.

    Args:
        text: The CSV body.

    Returns:
        SDMX-CSV 2.0 with a label column after every component (empty for an
        empty body).

    Raises:
        NorgesBankError: If the body is not SDMX-CSV 2.0.
    """
    rows = [row for row in csv.reader(io.StringIO(text)) if row]
    if not rows:
        return ""
    header = [cell.strip() for cell in rows[0]]
    if header[0] != _LEAD[0]:
        msg = f"Unexpected answer from {_SOURCE} (not SDMX-CSV): {','.join(header)[:200]!r}"
        raise NorgesBankError(msg)
    lead = 1
    while lead < len(header) and header[lead] in _LEAD[1:]:
        lead += 1
    action = header.index("ACTION") if "ACTION" in header[:lead] else None
    body = [row + [""] * (len(header) - len(row)) for row in rows[1:]]
    coded = [
        bool(filled := [row[i] for row in body if row[i]])
        and all(_CODED.match(c) for c in filled)
        for i in range(len(header))
    ]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    names: list[str] = []
    for cell in header[lead:]:
        cid, _, name = cell.partition(":")
        names += [cid.strip(), name.strip() or cid.strip()]
    writer.writerow([*_LEAD, *names])
    writer.writerows(_paired_row(row, lead, action, coded) for row in body)
    return out.getvalue()


def _paired_row(
    row: Sequence[str], lead: int, action: int | None, coded: Sequence[bool]
) -> list[str]:
    """Rewrite one row of a ``labels=both`` answer (see :func:`_paired_csv`).

    Args:
        row: The row, padded to the header's length.
        lead: The number of leading columns.
        action: The position of ``ACTION``, if there is one.
        coded: Whether each column holds ``CODE: Name`` cells.

    Returns:
        The leading cells (structure, id, name, action), then a code and a
        label per component.
    """
    structure_id, structure_name = _split(row[1] if lead > 1 else "", _STRUCTURE_ID)
    cells = [
        row[0],
        structure_id,
        structure_name,
        row[action] if action is not None else "",
    ]
    for i in range(lead, len(row)):
        cells += _split(row[i], _CODED) if coded[i] else [row[i], ""]
    return cells


def _long_frame(text: str, *, labels: bool) -> pd.DataFrame:
    """Build the typed long frame from a ``format=sdmx-csv`` answer.

    Args:
        text: The CSV body (empty for no data).
        labels: Keep the label columns.

    Returns:
        The long frame, sorted by key then date (empty for no data). Label
        columns that are empty throughout (free-text attributes) are dropped.
    """
    frame, _ = sdmx.typed_frame(
        _paired_csv(text), paired=True, source=_SOURCE, error=NorgesBankError
    )
    if frame.empty:
        return frame
    drop = [
        c
        for c in frame.columns
        if c.endswith(sdmx.LABEL) and (not labels or frame[c].isna().all())
    ]
    return frame.drop(columns=drop)


def _tidy(long: pd.DataFrame) -> pd.DataFrame:
    """Reshape a long frame to the tidy shape.

    ``unit`` is ``UNIT_MEASURE`` with ``UNIT_MULT`` folded in, where the
    dataflow has them. Exchange rates (``BASE_CUR`` and ``QUOTE_CUR``) read
    ``NOK per USD`` or, with a multiplier, ``NOK per 100 JPY``.

    Args:
        long: The typed long frame.

    Returns:
        The tidy frame.
    """
    if (
        not long.empty
        and {"base_cur", "quote_cur"} <= set(long.columns)
        and "unit_measure" not in long.columns
    ):
        long = long.copy()
        mult = (
            long["unit_mult"]
            if "unit_mult" in long.columns
            else pd.Series("0", index=long.index)
        )
        power = pd.to_numeric(mult, errors="coerce").fillna(0).astype(int)
        per = power.map(lambda p: "" if p == 0 else f"{10**p} ")
        long["unit_measure"] = long["quote_cur"] + " per " + per + long["base_cur"]
        long = long.drop(columns=["unit_mult"], errors="ignore")
    return sdmx.to_tidy(long)


def _lookback_start(path: Path, days: int) -> dt.date | None:
    """Return where a look-back re-fetch of a stored tidy extract starts.

    Args:
        path: The stored CSV (it exists and is not empty).
        days: The look-back in days.

    Returns:
        The earliest of the series' last stored dates less ``days``, or
        ``None`` when no dates are stored.

    Raises:
        ValueError: If ``days`` is not a whole number of zero or more, or the
            file is not a tidy extract.
    """
    if isinstance(days, bool) or not isinstance(days, numbers.Integral) or days < 0:
        msg = f"lookback_days must be a whole number of zero or more, got {days!r}."
        raise ValueError(msg)
    stored = pd.read_csv(path, dtype=str, keep_default_na=False)
    if not {"date", "value"} <= set(stored.columns):
        msg = f"{path} is not a tidy extract (it needs date and value columns)."
        raise ValueError(msg)
    dims = [c for c in stored.columns if c not in {"date", "value", "unit"}]
    dates = pd.to_datetime(stored["date"], format="ISO8601", errors="coerce")
    if dates.isna().all():
        return None
    last = dates.groupby([stored[d] for d in dims]).max() if dims else dates.max()
    earliest = last.min() if isinstance(last, pd.Series) else last
    return (earliest - pd.Timedelta(days=int(days))).date()
