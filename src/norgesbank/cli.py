"""
This module is the command-line interface for the :mod:`norgesbank` package, powered by python-fire.

`Fire <https://github.com/google/python-fire>`_ turns the :class:`NorgesBankCLI`
class into a CLI: each public method becomes a subcommand and its parameters
become flags. ``--locale``, ``--log-level``, ``--log-file`` and
``--requests-per-second`` are constructor flags shared by every subcommand.

Tables print as CSV, or go to a file with ``--out`` (CSV, Excel, Parquet or
JSON, by extension). A bare file name such as ``rates.csv`` is written under
``outputs/``.

Examples:
    What is there::

        norgesbank dataflows
        norgesbank dimensions EXR
        norgesbank codes EXR base_cur --search dollar

    Data, long (default), wide or tidy::

        norgesbank data EXR B.USD+EUR.NOK.SP --start 2024-01-01
        norgesbank data EXR B.USD.NOK.SP --last-n 10 --wide

    Shortcuts::

        norgesbank exchange-rates USD+EUR --start 2024 --tidy
        norgesbank policy-rate --start 2020
        norgesbank nowa --last-n 5

    Keep a CSV up to date::

        norgesbank update-csv rates.csv EXR B.USD.NOK.SP
"""

from __future__ import annotations  # For postponed evaluation of annotations

import io  # For detecting text streams to rewrap
import sys  # For the standard output and error streams
from typing import Any  # For loosely typed flag values and frames

import requests  # For the network errors the CLI reports
from wrapkit.cli import (
    as_text,  # For passing text arguments on as text
    resolve_out,  # For placing bare file names under outputs/
    run,  # For running the Fire command line
    set_parse_fns,  # For keeping code-like arguments as text
)
from wrapkit.io import write_frame  # For writing frames by file extension
from wrapkit.log import (
    configure_logging,  # For the CLI log handlers
    package_logger,  # For the package logger
)

from norgesbank.client import (
    DEFAULT_LOOKBACK_DAYS,  # For the default update look-back
    NorgesBank,  # For the client the commands use
)
from norgesbank.exceptions import NorgesBankError  # For the errors the CLI reports

# The package logger (the client logs to it); the CLI attaches its handlers here.
_log = package_logger("norgesbank")

# Marks the handlers the CLI installs, so reconfiguring replaces them instead of
# stacking duplicates.
_CLI_HANDLER_FLAG = "_norgesbank_cli_handler"

# Boolean flags, pinned to ``True`` so a bare flag works in any position
# (``norgesbank data --wide EXR B.USD.NOK.SP``).
_BOOL_FLAGS = ("wide", "tidy", "no_labels", "with_data")

# Parameters taken as typed text, never parsed by Fire: ``2024`` would become
# an int, ``USD,EUR`` a tuple and a date-like key something else.
_TEXT_PARAMS = (
    "flow",
    "key",
    "start",
    "end",
    "currencies",
    "dimension",
    "search",
    "freq",
    "out",
    "path",
)


def _number(value: Any, flag: str) -> int | None:
    """
    This function validates an optional whole-number flag.

    Args:
        value: What Fire parsed (``None`` when not given).
        flag: The flag's name, for the message.

    Returns:
        The number, or ``None``.

    Raises:
        ValueError: If ``value`` is not a whole number.
    """
    if value is None or (isinstance(value, int) and not isinstance(value, bool)):
        return value
    msg = f"--{flag} must be a whole number, got {value!r}."
    raise ValueError(msg)


def _emit(frame: Any, out: str | None) -> str:
    """
    This function returns a frame as CSV text, or writes it to ``out``.

    Args:
        frame: The result frame.
        out: A destination path, or ``None`` for CSV text.

    Returns:
        The CSV text, or a status line naming the file written.
    """
    if out is None:
        # Printing turns "\n" into the system's line end and Fire adds the last
        # one: pandas' own would leave blank lines in redirected output on
        # Windows.
        text = frame.to_csv(index=False, date_format="%Y-%m-%d", lineterminator="\n")
        return str(text).removesuffix("\n")
    path = write_frame(frame, resolve_out(out))
    return f"Wrote {len(frame)} rows to {path}"


class NorgesBankCLI:
    """This class queries Norges Bank's open data API from the command line."""

    def __init__(
        self,
        locale: str = "en",
        log_level: str = "WARNING",
        log_file: str | None = None,
        requests_per_second: float | None = None,
    ) -> None:
        """
        This method captures options shared by every subcommand and sets up logging.

        Args:
            locale: Language of the data's labels (``en`` or ``no``).
            log_level: Console log threshold: ``DEBUG``, ``INFO``, ``WARNING``
                (default, quiet) or ``ERROR``. Log lines go to stderr, so
                command output on stdout stays clean.
            log_file: Append a full DEBUG log with timestamps to this file.
            requests_per_second: Request rate; default one every two seconds,
                the most allowed. A slower rate is fine; a faster one is an
                error.
        """
        configure_logging(
            _log, log_level, str(log_file) if log_file else None, flag=_CLI_HANDLER_FLAG
        )
        # Stored privately so Fire does not expose them as their own subcommands.
        self._locale = str(locale)
        self._requests_per_second = requests_per_second

    def _client(self) -> NorgesBank:
        """
        This method builds a client configured with the shared options.

        Returns:
            A new :class:`NorgesBank`.
        """
        return NorgesBank(
            locale=self._locale, requests_per_second=self._requests_per_second
        )

    def dataflows(self, search: str | None = None, out: str | None = None) -> str:
        """
        This method lists the dataflows (datasets).

        Args:
            search: Keep the dataflows whose id or name contains this text.
            out: Write to this file instead of printing CSV.

        Returns:
            The dataflows as CSV text, or a status line.
        """
        with self._client() as nb:
            return _emit(nb.dataflows(as_text(search)), out)

    def dimensions(self, flow: str) -> str:
        """
        This method describes a dataflow's key dimensions, in key order.

        Args:
            flow: The dataflow (``EXR``).

        Returns:
            The dimensions as CSV text.
        """
        with self._client() as nb:
            return _emit(nb.dimensions(flow), None)

    def codes(
        self,
        flow: str,
        dimension: str,
        search: str | None = None,
        with_data: bool = False,
    ) -> str:
        """
        This method lists the codes of one dimension.

        Args:
            flow: The dataflow.
            dimension: The dimension id (any case).
            search: Keep codes whose code or name contains this text.
            with_data: Keep only the codes that have data (dimensions only,
                not attributes).

        Returns:
            The codes as CSV text.
        """
        with self._client() as nb:
            frame = nb.codes(
                flow, dimension, as_text(search), with_data=bool(with_data)
            )
        return _emit(frame, None)

    def data(  # ruff: ignore[too-many-parameters] - one flag per query option
        self,
        flow: str,
        key: str | None = None,
        start: str | None = None,
        end: str | None = None,
        *,
        first_n: int | None = None,
        last_n: int | None = None,
        wide: bool = False,
        tidy: bool = False,
        no_labels: bool = False,
        out: str | None = None,
    ) -> str:
        """
        This method fetches observations.

        Args:
            flow: The dataflow (``EXR``).
            key: The series key (``B.USD+EUR.NOK.SP``); all series when left
                out.
            start: First period (``2024``, ``2024-06``, ``2024-06-03``).
            end: Last period, inclusive.
            first_n: Only the first n observations of each series.
            last_n: Only the last n observations of each series.
            wide: One column per series key.
            tidy: The tidy shape.
            no_labels: Leave the label columns out of the long frame.
            out: Write to this file instead of printing CSV.

        Returns:
            The observations as CSV text, or a status line.
        """
        with self._client() as nb:
            frame = nb.data(
                flow,
                as_text(key),
                as_text(start),
                as_text(end),
                first_n=_number(first_n, "first-n"),
                last_n=_number(last_n, "last-n"),
                labels=not no_labels,
                wide=bool(wide),
                tidy=bool(tidy),
            )
        return _emit(frame, out)

    def exchange_rates(  # ruff: ignore[too-many-parameters] - one flag per query option
        self,
        currencies: str | None = None,
        start: str | None = None,
        end: str | None = None,
        *,
        freq: str = "B",
        last_n: int | None = None,
        wide: bool = False,
        tidy: bool = False,
        out: str | None = None,
    ) -> str:
        """
        This method fetches exchange rates against the krone (NOK per unit of currency).

        Args:
            currencies: Base currencies (``USD+EUR``); all when left out,
                with the krone's index numbers ``I44`` and ``TWI``.
            start: First period.
            end: Last period, inclusive.
            freq: ``B`` (business days), ``M``, ``Q`` or ``A``.
            last_n: Only the last n observations of each series.
            wide: One column per series key.
            tidy: The tidy shape.
            out: Write to this file instead of printing CSV.

        Returns:
            The rates as CSV text, or a status line.
        """
        with self._client() as nb:
            frame = nb.exchange_rates(
                as_text(currencies),
                as_text(start),
                as_text(end),
                freq=str(freq),
                last_n=_number(last_n, "last-n"),
                wide=bool(wide),
                tidy=bool(tidy),
            )
        return _emit(frame, out)

    def policy_rate(
        self,
        start: str | None = None,
        end: str | None = None,
        *,
        freq: str = "B",
        last_n: int | None = None,
        tidy: bool = False,
        out: str | None = None,
    ) -> str:
        """
        This method fetches the policy rate (the sight deposit rate) alone.

        ``data IR B.KPRA`` gives the overnight lending rate and the reserve
        rate as well.

        Args:
            start: First period.
            end: Last period, inclusive.
            freq: ``B`` (business days), ``M`` or ``A``.
            last_n: Only the last n observations.
            tidy: The tidy shape.
            out: Write to this file instead of printing CSV.

        Returns:
            The rate as CSV text, or a status line.
        """
        with self._client() as nb:
            frame = nb.policy_rate(
                as_text(start),
                as_text(end),
                freq=str(freq),
                last_n=_number(last_n, "last-n"),
                tidy=bool(tidy),
            )
        return _emit(frame, out)

    def nowa(
        self,
        start: str | None = None,
        end: str | None = None,
        *,
        freq: str = "B",
        last_n: int | None = None,
        tidy: bool = False,
        out: str | None = None,
    ) -> str:
        """
        This method fetches NOWA, the Norwegian overnight weighted average.

        Args:
            start: First period.
            end: Last period, inclusive.
            freq: ``B`` (business days), ``M`` or ``A``.
            last_n: Only the last n observations of each series.
            tidy: The tidy shape.
            out: Write to this file instead of printing CSV.

        Returns:
            The NOWA series as CSV text, or a status line.
        """
        with self._client() as nb:
            frame = nb.nowa(
                as_text(start),
                as_text(end),
                freq=str(freq),
                last_n=_number(last_n, "last-n"),
                tidy=bool(tidy),
            )
        return _emit(frame, out)

    def update_csv(
        self,
        path: str,
        flow: str,
        key: str | None = None,
        start: str | None = None,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    ) -> str:
        """
        This method creates or updates a tidy CSV in place.

        Args:
            path: The CSV.
            flow: The dataflow.
            key: The series key.
            start: First period of the first run.
            lookback_days: Days re-checked before each series' last stored
                date.

        Returns:
            A status line with the number of rows added or revised.
        """
        days = _number(lookback_days, "lookback-days")
        with self._client() as nb:
            changed = nb.update_csv(
                path,
                flow,
                as_text(key),
                as_text(start),
                lookback_days=DEFAULT_LOOKBACK_DAYS if days is None else days,
            )
        return f"Added or revised {len(changed)} rows in {path}"


# Fire reads these parameters as typed text (see _TEXT_PARAMS).
set_parse_fns(NorgesBankCLI, dict.fromkeys(_TEXT_PARAMS, str))


def main(argv: list[str] | None = None) -> Any:
    """
    This function is the entry point for the ``norgesbank`` console script.

    Args:
        argv: Optional argument list; defaults to ``sys.argv`` when ``None``.
            Passing a list lets tests drive the CLI without touching argv.

    Returns:
        Whatever the invoked subcommand returns (also printed by Fire).

    Raises:
        SystemExit: With code 1 after printing a concise message for an expected
            error (service failure, network failure, bot challenge, invalid
            arguments, an output path that cannot be written).
    """  # ruff: ignore[extraneous-docstring-exception] - raised by wrapkit's run
    return run(
        NorgesBankCLI,
        name="norgesbank",
        logger=_log,
        expected=(NorgesBankError, ValueError, requests.RequestException, OSError),
        argv=argv,
        bool_flags=_BOOL_FLAGS,
    )


def _utf8_pipes() -> None:
    """
    This function writes UTF-8 to stdout and stderr when they are pipes or files.

    On Windows, Python writes to a pipe or a file in the ANSI code page
    (cp1252), so Norwegian labels (``Løpetid``) piped to another program or
    redirected to a file arrive garbled. An interactive console is left
    alone: Python already writes Unicode to it. The original streams are
    changed, as colorama (imported with colorlog) wraps ``sys.stdout`` on
    Windows and writes through to them.
    """
    for stream in (sys.__stdout__, sys.__stderr__):
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
            stream.reconfigure(encoding="utf-8")


def cli() -> None:
    """
    This function runs the ``norgesbank`` console script (and ``python -m norgesbank``).

    The console-script wrapper passes the entry point's return value to
    ``sys.exit``, which would print a command's output a second time, to
    stderr, and exit with status 1. Fire has already printed it, so it is
    dropped here and a successful command exits 0. Piped output is UTF-8.
    """
    _utf8_pipes()
    main()
