"""
This module is the HTTP client for Norges Bank's open data API (SDMX REST).

The public entry point is :class:`NorgesBank`. It wraps the SDMX REST service
at ``https://data.norges-bank.no/api`` (a Fusion Registry): the dataflow list,
a dataflow's structure, the codes that have data, and the data themselves,
returned as the long, wide or tidy :class:`pandas.DataFrame` shared with the
author's other SDMX wrappers. Parsing is :mod:`wrapkit.sdmx`'s; this module
builds the requests and maps errors; :mod:`norgesbank.sdmx_csv` unpacks Norges
Bank's labelled SDMX-CSV.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import numbers  # For validating whole-number counts
import re  # For recognising "no data" answers
from pathlib import Path  # For the output file paths
from typing import (
    TYPE_CHECKING,  # For imports needed only by the type checker
    Any,  # For loosely typed data options
    Literal,  # For the as_polars overload flags
    cast,  # For narrowing the fetched frame
    overload,  # For the pandas or polars return overloads
    override,  # For marking the BaseClient hooks
)
from urllib.parse import urlsplit  # For the host and port of the base URL

import pandas as pd  # For the result frames
import requests  # For the session type
from wrapkit import sdmx  # For parsing structure messages
from wrapkit.client import BaseClient  # For the shared HTTP client base
from wrapkit.frames import as_polars as _to_polars  # For converting results to polars
from wrapkit.http import (
    RateLimit,  # For the request limit
    RetryPolicy,  # For the retry policy
)
from wrapkit.incremental import (
    read_existing,  # For reading the stored rows
    update_frame,  # For updating the CSV
)
from wrapkit.io import write_frame  # For writing frames to files
from wrapkit.log import package_logger  # For the package logger

from norgesbank.exceptions import (
    BotChallengeError,  # For refusing bot challenges
    NorgesBankError,  # For the base package error
    NorgesBankHTTPError,  # For refused requests
)
from norgesbank.sdmx_csv import (
    INDEX_UNIT,  # For the unit of the krone's index numbers
    KRONE_INDICES,  # For the codes of the krone's index numbers
    long_frame,  # For the long data frame
    tidy_frame,  # For the tidy data frame
)
from norgesbank.sdmx_csv import SOURCE as _SOURCE  # For naming the service in messages

if TYPE_CHECKING:
    import datetime as dt  # For the date bound type hints
    from collections.abc import (
        Mapping,  # For the query parameters type hint
        Sequence,  # For the currencies type hint
    )

    import polars as pl  # For the polars return type hints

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

_REPO = "https://github.com/hmorao95/norgesbank-client"

# A 404 body meaning "nothing matches the query" rather than "no such
# dataflow". Fusion Registry writes "No Results Found" or "No data for data
# query"; NSI services write "NoRecordsFound".
_NO_DATA = re.compile(
    r"no\s+(?:results|data|records)\s+(?:found|for)|norecordsfound", re.IGNORECASE
)

# Markup in an error body, removed for the one-line message.
_TAGS = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"\s+")
_DETAIL_CHARS = 300

# The policy rate's series below the frequency: the instrument (KPRA), the
# tenor and the unit (a rate). The overnight lending rate (tenor OL) and the
# reserve rate (RR) share the instrument.
_POLICY_INSTRUMENT = "KPRA"
_POLICY_RATE = f"{_POLICY_INSTRUMENT}.SD.R"

# The tidy unit that versions up to 0.2.0 gave the krone's index numbers
# ("NOK per I44").
_OLD_INDEX_UNIT = rf" per (?:\d+ )?(?:{'|'.join(KRONE_INDICES)})$"


class NorgesBank(BaseClient):
    """
    This class is a thin, typed wrapper over Norges Bank's open data API.

    The session, the User-Agent, the timeout, the throttle and the retries
    come from :class:`wrapkit.client.BaseClient`.

    Example:
        >>> nb = NorgesBank()
        >>> nb.exchange_rates("USD+EUR", start="2024", tidy=True).columns.tolist()
        ['date', 'freq', 'base_cur', 'quote_cur', 'tenor', 'value', 'unit']

    The client can be used as a context manager to ensure the underlying HTTP
    session is closed::

        with NorgesBank() as nb:
            nb.policy_rate(start="2020")
    """

    distribution = "norgesbank-client"
    project_url = _REPO
    default_base_url = DEFAULT_BASE_URL
    default_timeout = DEFAULT_TIMEOUT
    rate_limit = RATE_LIMIT
    retry_policy = RETRY_POLICY
    logger = _log
    error_class = NorgesBankError
    # The client's User-Agent is sent with every request, also on a session
    # the caller passed in.
    force_user_agent = True

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        locale: str = "en",
        timeout: float = DEFAULT_TIMEOUT,
        session: requests.Session | None = None,
        requests_per_second: float | None = None,
    ) -> None:
        """
        This method configures the client.

        There is no response cache: every call asks the service.

        Args:
            base_url: Root URL of the API.
            locale: Language of the labels in :meth:`data` and the
                shortcuts, ``"en"`` (default) or ``"no"``. The names in
                :meth:`dataflows`, :meth:`dimensions` and :meth:`codes` are
                English either way.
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
        # BaseClient owns the session (closed by close() and ``with`` when it
        # created it), the User-Agent and the throttle: one per host, shared
        # by every client in the process, gating every network request
        # (retries included).
        super().__init__(
            # Strip a trailing slash so path joins never produce a double slash.
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            session=session,
            requests_per_second=requests_per_second,
        )
        # In-memory memos, per client: never written to disk.
        self._flows: pd.DataFrame | None = None
        self._structures: dict[tuple[str, str, str | None], sdmx.Structure] = {}

    @override
    def _repr_fields(self) -> dict[str, object]:
        """
        This method shows the locale and the timeout in ``repr``.

        Returns:
            ``locale``, then BaseClient's fields (``timeout``).
        """
        return {"locale": self.locale, **super()._repr_fields()}

    @override
    def _throttle_key(self) -> str | None:
        """
        This method shares the throttle by the base URL's host and port.

        Returns:
            The base URL's ``host[:port]``, or the base URL itself when it
            has none.
        """
        return urlsplit(self.base_url).netloc or self.base_url

    # -- low-level ---------------------------------------------------------

    @override
    def _check(self, resp: requests.Response, label: str) -> None:
        """
        This method turns a bot challenge or a refused request into the package's error.

        A 404 that means "no data" passes: whether it is an error depends on
        the call (see :meth:`_request`).

        Args:
            resp: The answer, decoded as UTF-8.
            label: The path below the base URL.

        Raises:
            BotChallengeError: If the CDN answered with a bot challenge.
            NorgesBankHTTPError: If the status is not a success code.
        """
        del label
        if _is_challenge(resp):
            raise BotChallengeError(resp.url)
        if resp.ok or _no_data(resp):
            return
        raise NorgesBankHTTPError(resp.status_code, resp.url, _detail(_body(resp)))

    def _request(
        self,
        path: str,
        params: Mapping[str, str] | None = None,
        *,
        missing_ok: bool = False,
    ) -> str | None:
        """
        This method performs a GET request and returns the body as text.

        Every request goes through here and ``BaseClient._send``: the
        throttle, retries, UTF-8 decoding, bot-challenge detection and error
        mapping (:meth:`_check`).

        Args:
            path: The path below the base URL (``data/EXR/B.USD.NOK.SP``).
            params: The query parameters.
            missing_ok: Return ``None`` for a 404 that means "no data".

        Returns:
            The body (without a byte-order mark), or ``None`` for "no data".

        Raises:
            NorgesBankHTTPError: If the status is not a success code.
        """
        response = self._send("GET", path, params=dict(params or {}), label=path)
        text = _body(response)
        if not response.ok:
            # Only a "no data" 404 gets past _check.
            if missing_ok:
                _log.debug("No data for %s", path)
                return None
            raise NorgesBankHTTPError(response.status_code, response.url, _detail(text))
        return text

    def _text(self, path: str, params: Mapping[str, str] | None = None) -> str:
        """
        This method returns the body of a request that must succeed.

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
        """
        This method lists the dataflows (datasets) of the API.

        One request (``dataflow/all/all/latest``, stubs only), remembered by
        the client.

        Args:
            search: Keep only the dataflows whose id or English name
                contains this text (case-insensitive).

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
        """
        This method fetches a dataflow's structure: dimensions, attributes and code lists.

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
        """
        This method describes the dimensions of a dataflow's series key, in key order.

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
        """
        This method lists the codes of one dimension (or attribute) of a dataflow.

        Args:
            flow: The dataflow (see :meth:`structure`).
            dimension: The dimension id, in any case (``base_cur``).
            search: Keep only codes whose code or name contains this text
                (case-insensitive).
            with_data: Keep only the codes that have data (one more request,
                see :meth:`availability`). The service answers this for
                dimensions only, not for attributes.

        Returns:
            Columns ``code`` and ``name``, in the code list's order.

        Raises:
            ValueError: If the dataflow has no such dimension, or
                ``with_data`` is asked for an attribute.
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
        if with_data and found not in spec.dimensions:
            msg = (
                f"{dimension!r} is an attribute of {spec.flow.id}: {_SOURCE} lists "
                "the codes with data for dimensions only. Leave with_data out."
            )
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
        """
        This method builds a series key from dimension values, in the structure's order.

        Args:
            flow: The dataflow (see :meth:`structure`).
            values: Dimension id (any case) to a code, a ``+``-joined string
                of codes, a list of codes or ``None`` (any). A dimension left
                out is a wildcard.

        Returns:
            The key, such as ``B.USD+EUR.NOK.SP``.

        Raises:
            ValueError: If a list of codes is empty, or the dataflow has no
                such dimension.
        """
        codes = dict(values or {})
        for dim, value in codes.items():
            if value is None or isinstance(value, str):
                continue
            codes[dim] = sdmx.codes_text(value)
            if not codes[dim]:
                msg = f"{dim}={value!r} names no code; pass None for any."
                raise ValueError(msg)
        spec = self.structure(flow)
        return sdmx.build_key([d.id for d in spec.dimensions], codes)

    def availability(
        self, flow: str, key: str | Mapping[str, object] | None = None
    ) -> sdmx.Availability:
        """
        This method asks which codes (and periods) have data, for a dataflow or a key.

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
        """
        This method turns a key argument into the key's text.

        Args:
            flow: The dataflow (for a mapping key, its structure is needed).
            key: A key string, a mapping of dimension values, or ``None``.

        Returns:
            The key (``all`` for everything).
        """
        if key is None:
            return "all"
        text = key if isinstance(key, str) else self.build_key(flow, key)
        return sdmx.key_text(text, example="B.USD.NOK.SP")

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
        """
        This method fetches observations of a dataflow.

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
        long = long_frame(text or "", labels=labels)
        _log.info("Fetched %d observations of %s/%s", len(long), ref.id, key_text)
        if wide:
            result = sdmx.to_wide(long)
        elif tidy:
            result = tidy_frame(long)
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
        """
        This method fetches Norges Bank's exchange rates against the krone (dataflow ``EXR``).

        The rates are NOK per unit (or per 100 units, see ``unit_mult``) of
        the base currency, fixed around 14:15 CET. The dataflow also holds two
        index numbers of the krone under the same dimension, ``I44``
        (import-weighted) and ``TWI`` (trade-weighted): they come with
        ``currencies=None`` and are not prices of a currency.

        Args:
            currencies: Base currencies: ``"USD"``, ``"USD+EUR"`` or a list;
                ``None`` for all.
            start: First period (see :meth:`data`).
            end: Last period, inclusive.
            freq: ``B`` (business days, default), ``M``, ``Q`` or ``A``.
            last_n: Only the last ``n`` observations of each series.
            wide: One column per series key.
            tidy: The tidy shape; ``unit`` reads ``NOK per 100 JPY``, and
                ``index`` for ``I44`` and ``TWI``.

        Returns:
            The observations (see :meth:`data`).

        Raises:
            ValueError: If ``currencies`` is empty.
        """
        bases = sdmx.codes_text(currencies)
        if currencies is not None and not bases:
            msg = f"currencies={currencies!r} names no currency; pass None for all."
            raise ValueError(msg)
        key = f"{freq}.{bases}.NOK.SP"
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
        """
        This method fetches Norges Bank's policy rate, the sight deposit rate (``IR``, ``KPRA``).

        One series, tenor ``SD``. The overnight lending rate (``OL``) and the
        reserve rate (``RR``) are published beside it:
        ``data("IR", "B.KPRA")`` returns the three, told apart by ``tenor``,
        and ``data("IR", "B.KPRA.OL.R")`` one of them.

        Args:
            start: First period (see :meth:`data`).
            end: Last period, inclusive.
            freq: ``B`` (business days, default), ``M`` or ``A``.
            last_n: Only the last ``n`` observations.
            tidy: The tidy shape.

        Returns:
            The observations (see :meth:`data`).
        """
        return self.data(
            "IR", f"{freq}.{_POLICY_RATE}", start, end, last_n=last_n, tidy=tidy
        )

    def nowa(
        self,
        start: str | dt.date | None = None,
        end: str | dt.date | None = None,
        *,
        freq: str = "B",
        last_n: int | None = None,
        tidy: bool = False,
    ) -> pd.DataFrame:
        """
        This method fetches NOWA, the Norwegian overnight weighted average (``SHORT_RATES``).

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
        """
        This method writes observations to a CSV file.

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
        """
        This method writes observations to an Excel workbook (``.xlsx``).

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
        """
        This method writes observations to a Parquet file.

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
        """
        This method fetches observations and writes them in one format.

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
        """
        This method keeps a tidy CSV up to date with new and revised observations.

        The first run writes the full extract (from ``start``). Later runs
        re-fetch from ``lookback_days`` before the earliest of the series'
        last stored dates, append new rows, overwrite revised values and keep
        older history. A series the file does not hold yet, such as a currency
        Norges Bank added since, is fetched from the file's first date (one
        more request). An unchanged file is not touched. Use the same flow and
        key on every run. The update is wrapkit's ``update_frame``: the file
        is sorted by the dimensions and then the date, has the same bytes on
        every run, and a stored file with other columns (another flow's
        dimensions) raises ``wrapkit.incremental.SchemaChangeError``.

        A new series is noticed by its values in the look-back window. One
        that ended before the window is not, and nothing says so: after
        widening the key, run once with the file's first date as ``start``.

        Files of earlier versions: krone indices stored in kroner (``NOK per
        I44``) get the unit ``index`` in every row. A file that holds the
        overnight lending rate and the reserve rate beside the policy rate
        goes on with the key ``B.KPRA``; the key of one rate is refused, as
        the others would stop at an old date.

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
        lookback = (
            _lookback_start(path, lookback_days) if stored and start is None else None
        )
        fresh = self.data(
            flow, key, start if lookback is None else lookback, end, tidy=True
        )
        if fresh.empty:
            # Nothing fetched: no file on a first run, and a stored one is
            # left as it is.
            if stored:
                _log.info("%s is up to date", path)
            return fresh
        dims = _dimensions(fresh)
        held = read_existing(path, fresh, ["value"], text_cols=dims)
        # A file with other columns is left for update_frame to refuse.
        if stored and set(held.columns) == set(fresh.columns):
            _check_policy_rates(path, held, dims, self._key(flow, key))
            if lookback is not None:
                fresh = self._with_new_series(flow, fresh, held, lookback, end)
            fresh = _with_index_unit(fresh, held)
        result = update_frame(
            path,
            fresh,
            ["date", *dims],
            [*dims, "date"],
            value_cols=["value", "unit"],
            number_cols=["value"],
            text_cols=dims,
        )
        if result.created:
            _log.info("Created %s with %d rows", path, result.rows)
        elif not result.written:
            _log.info("%s is up to date", path)
        else:
            _log.info("Added or revised %d rows in %s", len(result.changes), path)
        return result.changes

    def _with_new_series(
        self,
        flow: str,
        fresh: pd.DataFrame,
        held: pd.DataFrame,
        lookback: dt.date,
        end: str | dt.date | None,
    ) -> pd.DataFrame:
        """
        This method adds the earlier rows of series that a stored file does not hold yet.

        The look-back window is meant for series already stored; a new one is
        fetched from the file's first date, with one request for all of them.

        Args:
            flow: The dataflow.
            fresh: The tidy rows of the look-back window.
            held: The stored tidy rows, with the same columns.
            lookback: The first day of the look-back window.
            end: Last period, inclusive.

        Returns:
            ``fresh``, with the whole period of each new series.
        """
        dims = _dimensions(fresh)
        new = set(_series(fresh, dims)) - set(_series(held, dims))
        first = _dates(held).min().date()
        if not new or lookback <= first:
            return fresh
        # The new codes of each dimension; the answer can hold other
        # combinations of them, which are left out below.
        codes = zip(*new, strict=True)
        key = ".".join("+".join(sorted(set(part))) for part in codes)
        _log.info("Series new to the file, fetched from %s: %s", first, key)
        whole = self.data(flow, key, first, end, tidy=True)
        if whole.empty:
            _log.warning(
                "Series new to the file have rows from %s only, as %s sent nothing "
                "for %s alone; run update_csv once with start='%s' to complete them",
                lookback,
                _SOURCE,
                key,
                first,
            )
            return fresh
        wanted = [series in new for series in _series(whole, dims)]
        return _merged(fresh, whole[wanted], dims)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _dimensions(tidy: pd.DataFrame) -> list[str]:
    """
    This function returns a tidy frame's dimension columns.

    Args:
        tidy: The tidy rows.

    Returns:
        Every column but ``date``, ``value`` and ``unit``.
    """
    return [c for c in tidy.columns if c not in {"date", "value", "unit"}]


def _dates(stored: pd.DataFrame) -> pd.Series:
    """
    This function reads the dates of a stored tidy extract.

    Args:
        stored: The stored rows, their dates as text.

    Returns:
        The dates (``NaT`` where there is none).
    """
    return pd.to_datetime(stored["date"], format="ISO8601", errors="coerce")


def _series(tidy: pd.DataFrame, dims: list[str]) -> list[tuple[str, ...]]:
    """
    This function names the series of each row of a tidy frame.

    Args:
        tidy: The tidy rows.
        dims: The dimension columns.

    Returns:
        The dimension codes of each row (empty text for a missing code).
    """
    codes = (tidy[d].astype("string").fillna("").tolist() for d in dims)
    return list(zip(*codes, strict=True))


def _merged(first: pd.DataFrame, then: pd.DataFrame, dims: list[str]) -> pd.DataFrame:
    """
    This function joins two sets of tidy rows, keeping the second where both hold a row.

    Args:
        first: Tidy rows.
        then: Tidy rows with the same columns.
        dims: The dimension columns.

    Returns:
        One row per series and date.
    """
    rows = pd.concat([first, then[first.columns]], ignore_index=True)
    return rows.drop_duplicates(["date", *dims], keep="last", ignore_index=True)


def _with_index_unit(fresh: pd.DataFrame, held: pd.DataFrame) -> pd.DataFrame:
    """
    This function adds the stored krone indices whose unit is in kroner, with the right unit.

    Without them, a file of an earlier version would hold two units for one
    series: the right one inside the look-back window and the old one before.

    Args:
        fresh: The fetched tidy rows.
        held: The stored tidy rows, with the same columns.

    Returns:
        ``fresh``, with the corrected rows of the file it does not hold.
    """
    unit = held["unit"].astype("string").fillna("")
    wrong = held[unit.str.contains(_OLD_INDEX_UNIT)]
    if wrong.empty:
        return fresh
    right = wrong.assign(date=_dates(wrong), unit=INDEX_UNIT)
    return _merged(right[fresh.columns], fresh, _dimensions(fresh))


def _check_policy_rates(
    path: Path, held: pd.DataFrame, dims: list[str], key: str
) -> None:
    """
    This function refuses to update only some of the central bank rates a file holds.

    ``policy_rate()`` returned the policy rate, the overnight lending rate and
    the reserve rate up to version 0.2.0. Updating such a file with the key of
    one of them would leave the others at an old date.

    Args:
        path: The stored CSV, for the message.
        held: The stored tidy rows.
        dims: The dimension columns in the key's order (the file's own order
            can differ).
        key: The key asked for.

    Raises:
        ValueError: If the file holds a rate of the policy-rate instrument
            that the key leaves out.
    """
    if not {"instrument_type", "tenor"} <= set(dims):
        return
    parts = key.split(".")
    place = dims.index("tenor")
    asked = parts[place] if place < len(parts) else ""
    if not asked:  # every tenor
        return
    stored = held.loc[held["instrument_type"].eq(_POLICY_INSTRUMENT), "tenor"]
    if left := sorted(set(stored.dropna()) - set(asked.split("+"))):
        msg = (
            f"{path} also holds the rates with tenor {', '.join(left)}, which the "
            f"key {key} leaves out (OL is the overnight lending rate, RR the reserve "
            "rate; policy_rate() returned them too up to version 0.2.0). Use a key "
            f"with every stored rate, such as {parts[0]}.{_POLICY_INSTRUMENT}, "
            "or delete the file and fetch it again."
        )
        raise ValueError(msg)


def _flow(flow: str) -> sdmx.FlowRef:
    """
    This function parses a dataflow reference; a bare id belongs to Norges Bank.

    Args:
        flow: ``EXR``, ``NB,EXR`` or ``NB,EXR,1.0``.

    Returns:
        The reference, with ``NB`` as the agency of a bare id.
    """
    return sdmx.parse_flow(flow, default_agency=AGENCY, example="NB,EXR")


def _data_ref(ref: sdmx.FlowRef) -> str:
    """
    This function returns the dataflow part of a data path.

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
    """
    This function checks a ``firstNObservations``/``lastNObservations`` count.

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
    """
    This function tells an SDMX-JSON message from an SDMX-ML one.

    Args:
        text: The body.

    Returns:
        Whether it starts like JSON.
    """
    return text.lstrip().startswith("{")


def _is_challenge(response: requests.Response) -> bool:
    """
    This function tells whether the CDN answered with a bot challenge instead of data.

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


def _body(response: requests.Response) -> str:
    """
    This function returns an answer's text without a byte-order mark.

    Args:
        response: The answer, decoded as UTF-8.

    Returns:
        The body.
    """
    return response.text.removeprefix("\ufeff")


def _no_data(response: requests.Response) -> bool:
    """
    This function tells whether an answer is a 404 that means "nothing matches the query".

    Args:
        response: The answer.

    Returns:
        Whether it is such a 404, rather than "no such dataflow".
    """
    return response.status_code == requests.codes.not_found and bool(
        _NO_DATA.search(_body(response))
    )


def _detail(text: str) -> str:
    """
    This function makes a one-line message from an error body.

    Args:
        text: The body (plain text, XML or HTML).

    Returns:
        Its text without markup, at most 300 characters.
    """
    plain = _SPACES.sub(" ", _TAGS.sub(" ", text)).strip()
    return plain[:_DETAIL_CHARS]


def _lookback_start(path: Path, days: int) -> dt.date | None:
    """
    This function returns where a look-back re-fetch of a stored tidy extract starts.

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
    dims = _dimensions(stored)
    dates = _dates(stored)
    if dates.isna().all():
        return None
    last = dates.groupby([stored[d] for d in dims]).max() if dims else dates.max()
    earliest = last.min() if isinstance(last, pd.Series) else last
    return (earliest - pd.Timedelta(days=int(days))).date()
