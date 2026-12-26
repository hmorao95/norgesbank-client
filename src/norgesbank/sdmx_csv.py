"""
This module unpacks Norges Bank's labelled SDMX-CSV into :mod:`wrapkit.sdmx`'s frames.

Pure helpers, no HTTP: Norges Bank's ``format=sdmx-csv`` answers write each
coded cell as ``CODE: Name``; :func:`paired_csv` splits them into a code and a
label column, :func:`long_frame` builds the typed long frame and :func:`tidy`
reshapes it, with the exchange-rate unit.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import csv  # For reading CSV rows
import io  # For reading and writing CSV text
import re  # For splitting labelled cells
from typing import TYPE_CHECKING  # For imports needed only by the type checker

import pandas as pd  # For the long and tidy frames
from wrapkit import sdmx  # For the shared SDMX frame helpers
from wrapkit.log import package_logger  # For the package logger

from norgesbank.exceptions import NorgesBankError  # For rejecting other formats

if TYPE_CHECKING:
    from collections.abc import Sequence  # For the row type hints


#: The source named in messages and frames.
SOURCE = "Norges Bank"

#: The base codes of the exchange-rate dataflow that are index numbers of the
#: krone, not currencies: import-weighted (I44) and trade-weighted (TWI).
KRONE_INDICES = ("I44", "TWI")
#: Their tidy ``unit``.
INDEX_UNIT = "index"

_log = package_logger("norgesbank")

# SDMX-CSV 2.0 with ``labels=both``, as ``format=sdmx-csv`` answers: a header
# cell is ``ID:Name``, a coded cell ``CODE: Name`` and the dataflow cell
# ``NB:EXR(1.0): Exchange rates``.
_CODED = re.compile(r"^([A-Za-z0-9_@$\-.]+): (.*)$", re.DOTALL)
_STRUCTURE_ID = re.compile(r"^(.+?\([^)]*\)): (.*)$", re.DOTALL)
_LEAD = ("STRUCTURE", "STRUCTURE_ID", "STRUCTURE_NAME", "ACTION")


def _split(cell: str, pattern: re.Pattern[str]) -> tuple[str, str]:
    """
    This function splits a labelled cell into its code and label.

    Args:
        cell: ``CODE: Name``, or a plain value.
        pattern: The pattern with the code and label groups.

    Returns:
        The code and label (an empty label for a plain value).
    """
    if m := pattern.match(cell):
        return m[1], m[2]
    return cell, ""


def paired_csv(text: str) -> str:
    """
    This function rewrites ``labels=both`` SDMX-CSV 2.0 as one code and one label column each.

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
        msg = f"Unexpected answer from {SOURCE} (not SDMX-CSV): {','.join(header)[:200]!r}"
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
    """
    This function rewrites one row of a ``labels=both`` answer (see :func:`paired_csv`).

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


def long_frame(text: str, *, labels: bool) -> pd.DataFrame:
    """
    This function builds the typed long frame from a ``format=sdmx-csv`` answer.

    Args:
        text: The CSV body (empty for no data).
        labels: Keep the label columns.

    Returns:
        The long frame, sorted by key then date (empty for no data). Label
        columns that are empty throughout (free-text attributes) are dropped.
        ``obs_value`` holds numbers: an observation that is text (a name, an
        ISIN, a date) is missing there, with a warning in the log.
    """
    paired = paired_csv(text)
    frame, _ = sdmx.typed_frame(
        paired, paired=True, source=SOURCE, error=NorgesBankError
    )
    if frame.empty:
        return frame
    if (
        sdmx.VALUE in frame.columns
        and frame[sdmx.VALUE].isna().any()
        and (words := _text_values(paired))
    ):
        _log.warning(
            "%d of %d observations %s text, such as %r, not a number: obs_value "
            "is missing there",
            len(words),
            len(frame),
            "is" if len(words) == 1 else "are",
            words[0],
        )
    drop = [
        c
        for c in frame.columns
        if c.endswith(sdmx.LABEL) and (not labels or frame[c].isna().all())
    ]
    return frame.drop(columns=drop)


def _text_values(paired: str) -> list[str]:
    """
    This function returns the observations that are text rather than numbers.

    Args:
        paired: The answer, as :func:`paired_csv` returns it.

    Returns:
        The filled ``OBS_VALUE`` cells that are not a number (``NaN`` is a
        missing number, not text).
    """
    raw = sdmx.read_csv(paired)
    values = raw.loc[1:, raw.iloc[0].eq("OBS_VALUE")].iloc[:, 0].dropna()
    unread = pd.to_numeric(values, errors="coerce").isna()
    return values[unread & values.str.lower().ne("nan")].tolist()


def tidy_frame(long: pd.DataFrame) -> pd.DataFrame:
    """
    This function reshapes a long frame to the tidy shape.

    ``unit`` is ``UNIT_MEASURE`` with ``UNIT_MULT`` folded in, where the
    dataflow has them. Exchange rates (``BASE_CUR`` and ``QUOTE_CUR``) read
    ``NOK per USD`` or, with a multiplier, ``NOK per 100 JPY``; the krone's
    index numbers in that dataflow (:data:`KRONE_INDICES`) read ``index``.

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
        rate = long["quote_cur"] + " per " + per + long["base_cur"]
        long["unit_measure"] = rate.mask(
            long["base_cur"].isin(KRONE_INDICES), INDEX_UNIT
        )
        long = long.drop(columns=["unit_mult"], errors="ignore")
    return sdmx.to_tidy(long)
