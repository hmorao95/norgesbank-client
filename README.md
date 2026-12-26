# norgesbank-client
*This project is independent and not affiliated with or endorsed by Norges Bank.*
*It was built to make research data extraction from Norges Bank less burdensome and more reproducible: every request is rate-limited, logged and recorded with its provenance.*

[![Tests](https://github.com/hmorao95/norgesbank-client/actions/workflows/ci.yml/badge.svg)](https://github.com/hmorao95/norgesbank-client/actions/workflows/ci.yml)
[![Docs](https://github.com/hmorao95/norgesbank-client/actions/workflows/docs.yml/badge.svg)](https://github.com/hmorao95/norgesbank-client/actions/workflows/docs.yml)
[![PyPI](https://img.shields.io/pypi/v/norgesbank-client.svg)](https://pypi.org/project/norgesbank-client/)
[![Downloads](https://static.pepy.tech/badge/norgesbank-client/month)](https://pepy.tech/projects/norgesbank-client)
[![GitHub release](https://img.shields.io/github/v/release/hmorao95/norgesbank-client)](https://github.com/hmorao95/norgesbank-client/releases)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Checked with mypy](https://img.shields.io/badge/mypy-checked-2a6db2.svg)](https://mypy-lang.org/)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit)](https://github.com/pre-commit/pre-commit)
[![zizmor](https://img.shields.io/badge/%F0%9F%8C%88-zizmor-white?labelColor=white)](https://zizmor.sh/)
![Keep a Changelog](https://img.shields.io/badge/changelog-Keep%20a%20Changelog-orange.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)

A typed Python wrapper around Norges Bank's
[open data API](https://www.norges-bank.no/en/topics/statistics/open-data/).

Norges Bank, Norway's central bank, publishes its exchange rates, the policy
rate, NOWA, Norwegian government securities and other series through an SDMX
REST service at `https://data.norges-bank.no/api`. This wrapper:

- Lists the dataflows (`dataflows`), describes their dimensions and codes
  (`dimensions`, `codes`, `availability`) and builds series keys
  (`build_key`).
- Fetches any series (`data`) as the long SDMX frame (codes, English or
  Norwegian labels, period, date, value, attributes), a wide pivot or the
  tidy shape shared with the author's other wrappers.
- Has shortcuts for the common series: `exchange_rates`, `policy_rate` and
  `nowa`.
- Exports to CSV, Excel or Parquet and keeps a CSV up to date
  incrementally.
- Keeps to a polite request rate, retries transient failures, has no
  response cache and stops at a bot challenge.
- Is fully typed (strict `mypy` and `ty`, PEP 561 `py.typed`).

No API key required; the data is public.

## Installation

Python 3.12 or newer is required.

```bash
uv add norgesbank-client
# or
pip install norgesbank-client
```

Try it: the last ten USD and EUR rates against the krone.

```bash
norgesbank exchange-rates USD+EUR --last-n 10 --wide
```

## Usage

```python
from norgesbank import NorgesBank

with NorgesBank() as nb:  # NorgesBank(locale="no") for Norwegian data labels
    # What is there
    nb.dataflows()  # agency, flow, version, name, structure
    nb.dimensions("EXR")  # FREQ, BASE_CUR, QUOTE_CUR, TENOR
    nb.codes("EXR", "base_cur", search="dollar")
    nb.codes("EXR", "base_cur", with_data=True)  # only codes with data
    nb.build_key("EXR", {"freq": "B", "base_cur": ["USD", "EUR"]})  # 'B.USD+EUR..'

    # Any series: the long frame, one row per series and observation
    nb.data("EXR", "B.USD+EUR.NOK.SP", start="2024-01-01", end="2024-06-30")

    # Side by side, or tidy
    nb.data("EXR", "B.USD+EUR.NOK.SP", start="2024", wide=True)
    nb.data("EXR", "B.USD+EUR.NOK.SP", last_n=20, tidy=True)

    # Shortcuts
    nb.exchange_rates("USD+EUR+JPY", start="2024", tidy=True)
    nb.policy_rate(start="2020")  # the sight deposit rate, one row per date
    nb.data("IR", "B.KPRA", start="2020")  # plus overnight lending and reserve rates
    nb.nowa(last_n=5)

    # Files
    nb.to_csv("usd.csv", "EXR", "B.USD.NOK.SP", tidy=True)
    nb.to_parquet("rates.parquet", "EXR", "B..NOK.SP", start="2020")
    nb.update_csv("usd_tidy.csv", "EXR", "B.USD.NOK.SP")
```

What the arguments mean:

- `flow` is a dataflow id (`EXR`, `IR`, `SHORT_RATES`, ...); `NB,EXR` and
  `NB,EXR,1.0` work too. Every dataflow belongs to agency `NB`.
- `key` holds one code per dimension, joined by dots: `B.USD.NOK.SP` is the
  business-day spot rate of the US dollar in kroner. `+` joins alternatives
  (`B.USD+EUR.NOK.SP`) and an empty part is any (`B..NOK.SP`); `None` or
  `"all"` asks for everything. A mapping of dimension values works too (one
  structure request, the first time). Codes are case-sensitive.
- `start` and `end` take `2024`, `2024-Q2`, `2024-06`, `2024-06-03` or a
  `datetime.date`; both are inclusive.
- `first_n` / `last_n` keep the first or last observations of each series.
- `with_data=True` in `codes` works for dimensions, not for attributes: the
  service does not say which attribute codes have data.
- `locale` sets the language of the labels in `data` and the shortcuts. The
  names in `dataflows`, `dimensions` and `codes` are English either way, and
  `search` looks through those.

### Shortcuts

| Method | Request | Notes |
|---|---|---|
| `exchange_rates(currencies, start, end, freq="B")` | `EXR/{freq}.{currencies}.NOK.SP` | NOK per unit of the base currency; some (JPY, SEK, DKK, ...) per 100 units (`unit_mult` 2). Without `currencies` the two index numbers of the krone come along: `I44` (import-weighted) and `TWI` (trade-weighted) |
| `policy_rate(start, end, freq="B")` | `IR/{freq}.KPRA.SD.R` | the key policy rate (sight deposit rate), alone |
| `nowa(start, end, freq="B")` | `SHORT_RATES/{freq}.NOWA` | every NOWA series of the frequency |

The dataflow `IR` holds two more rates beside the policy rate (`tenor` `SD`):
the overnight lending rate (`OL`) and the reserve rate (`RR`).
`data("IR", "B.KPRA")` returns the three, told apart by `tenor`, and
`data("IR", "B.KPRA.OL.R")` one of them.

Government bond and bill yields and the other dataflows are reached through
`data()`: list them with `dataflows()` and their codes with `dimensions()`
and `codes()`.

## Output shapes

### Long (the default)

| Column | Holds |
|---|---|
| `key` | the dimension codes joined by dots, `B.USD.NOK.SP` |
| `freq`, `freq_label`, `base_cur`, `base_cur_label`, ... | each dimension's code and label, as text |
| `time_period` | the period as published |
| `date` | the period's first day (`datetime64[ns]`) |
| `obs_value` | float; an observation that is text (a name, an ISIN or a date, in a few dataflows) is missing here, with a warning in the log |
| `decimals`, `calculated`, `unit_mult`, `unit_mult_label`, `collection`, ... | the attributes, as text |

Rows are sorted by key, then date. `labels=False` leaves the label columns
out.

### Wide

`wide=True` gives `date` plus one float column per series key.

### Tidy

`tidy=True` returns `date`, the key's dimensions (string codes), `value`
(float) and `unit`. `unit` is `UNIT_MEASURE` with `UNIT_MULT` folded in where
the dataflow has them (`R`, `V millions`); for exchange rates it reads
`NOK per USD` or `NOK per 100 JPY`, and `index` for the krone indices `I44`
and `TWI`. Rows are sorted by the dimensions, then date.

### Polars

With the extra installed (`pip install "norgesbank-client[polars]"`),
`as_polars=True` on `data` returns a `polars.DataFrame`.

### Incremental updates

`update_csv(path, flow, key)` keeps a tidy CSV. The first run writes the
whole extract (from `start`, if given). Later runs re-fetch from
`lookback_days` (30 by default) before the earliest of the series' last
stored dates, append new rows, overwrite revised values and keep the rest.
A series the file does not hold yet, such as a currency Norges Bank added
since, is fetched from the file's first date, with one more request; with a
`start` of your own every series is fetched from there. An unchanged file is
not touched. It returns the rows added or revised.

A new series is noticed by its values in the window fetched: one that ended before
that window (a currency withdrawn years ago, added by a wider key) is not, and
nothing says so. After widening the key, run `update_csv` once with the file's
first date as `start`.

The update is wrapkit's `update_frame`: the file is sorted by the dimensions
and then the date, and the same data gives the same bytes on every run. A
stored file with other columns than the fetched rows (another flow) raises
`wrapkit.incremental.SchemaChangeError` instead of mixing rows.

For the policy rate alone, use the key `B.KPRA.SD.R` of the dataflow `IR`. A
file that also holds the overnight lending rate and the reserve rate (as
`policy_rate(tidy=True)` returned them up to version 0.2.0) goes on with the key
`B.KPRA`; the key of one rate raises `ValueError`, as the other two would stop
at an old date.

## Cache

There is no cache: every call asks the service, so you always get Norges
Bank's current data. The only memos are in memory, per client: the dataflow
list and the structures.

## Request limits

Norges Bank publishes no request limit for the API: its open-data pages
(read 11 December 2026) name none, and `data.norges-bank.no/robots.txt` sets
no `Crawl-delay` (`www.norges-bank.no/robots.txt` asks crawlers for five
seconds). This client therefore sends at most **one request every two
seconds** (`norgesbank.client.RATE_LIMIT`). Every request waits its turn,
retries included. All clients in one Python process share the budget;
separate processes are not coordinated.

Failed requests (HTTP 429 and 5xx, dropped connections) are retried up to
three times with a growing pause; a numeric `Retry-After` is waited out in
full, up to two minutes. The site sits behind Cloudflare: a bot challenge
raises `norgesbank.BotChallengeError` and is never worked around.

To go slower, pass a lower rate; asking for more raises
`wrapkit.http.RateLimitError` (a `ValueError`):

```python
NorgesBank(requests_per_second=0.2)  # one request every 5 s
```

## Command line

The CLI is generated from the library with
[python-fire](https://github.com/google/python-fire). Run `norgesbank --help`
to see every subcommand (`python -m norgesbank` works too). Tables print as
CSV; `--out FILE` writes CSV, Excel, Parquet or JSON by extension (a bare
file name goes under `outputs/`).

```bash
# What is there
norgesbank dataflows --search rates
norgesbank dimensions EXR
norgesbank codes EXR base_cur --with-data

# Data
norgesbank data EXR B.USD+EUR.NOK.SP --start 2024-01-01 --end 2024-06-30
norgesbank data EXR B.USD.NOK.SP --last-n 10 --wide
norgesbank data EXR B..NOK.SP --start 2024 --tidy --out rates.parquet

# Shortcuts
norgesbank exchange-rates USD+EUR --start 2024 --tidy
norgesbank policy-rate --start 2020
norgesbank data IR B.KPRA --start 2020  # plus overnight lending and reserve rates
norgesbank nowa --last-n 5

# Keep a tidy CSV current
norgesbank update-csv usd.csv EXR B.USD.NOK.SP

# Norwegian labels, progress on stderr and a full debug log
norgesbank --locale no data EXR B.USD.NOK.SP --last-n 2 --log-level info --log-file nb.log
```

A service error or an invalid argument prints a one-line `Error: ...`
message and exits with status 1; the traceback goes to the log. Output piped
or redirected on Windows is UTF-8.

## Logging

The library logs to the `norgesbank` logger and stays silent until you
attach a handler: each request and its HTTP status at `DEBUG`, one summary
per fetch, export or update at `INFO`, and a `WARNING` for observations that are
text or a new series that could not be completed.

```python
import logging

logging.basicConfig(format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("norgesbank").setLevel(logging.INFO)
```

## Errors

Every package error derives from `norgesbank.NorgesBankError` (a
`RuntimeError`), which is also raised for an answer that is not the SDMX
message expected. A refused request raises `norgesbank.NorgesBankHTTPError`
(with `status_code`, `url` and the service's message in `detail`); a bot
challenge raises `norgesbank.BotChallengeError`. A query that matches no
data returns an empty frame. Invalid arguments raise `ValueError`.

## Documentation

A Sphinx site (installation, usage guide, API reference and changelog) lives in
`docs/`. Build it with
`uv run --group docs sphinx-build docs docs/_build/html`, then open
`docs/_build/html/index.html`. CI builds it with warnings as errors and
publishes it to <https://hmorao95.github.io/norgesbank-client/> from `main`.

## Development

See AGENTS.md for the conventions and the full quality gate, which CI runs on
every push and pull request:

```bash
uv sync                                                 # .venv with the dev + typing groups
uv run ruff check .                                     # lint
uv run ruff format --check .                            # formatting
uv run codespell src tests docs README.md CHANGELOG.md  # spelling
uv run deptry src                                       # dependency hygiene
uv run interrogate -c pyproject.toml src tests          # docstring coverage >= 95%
uv run mypy                                             # strict type checking
uv run ty check                                         # second type checker
uv run pytest                                           # tests + coverage >= 95%
uv run --group docs sphinx-build -W -b html docs docs/_build/html  # docs site
uv lock --check                                         # lock file current
```

The tests never touch the network: they stub HTTP with
[`responses`](https://github.com/getsentry/responses) and serve small
synthetic answers in the API's shape (`tests/fixtures`). `uv run pytest -m
live` runs one smoke test against the real API (two requests).

In a clone, `uv sync` uses Python 3.12, set in `.python-version`.

## Citation

If you use this package, please cite it (see CITATION.cff):

> Morão, H. (2026). *norgesbank-client* (version 0.2.0). https://github.com/hmorao95/norgesbank-client

Please also credit the underlying data source, Norges Bank.

## Data and terms

The MIT License covers this code only, not the data. The data come from
Norges Bank. Norges Bank's disclaimer (<https://www.norges-bank.no/en/disclaimer/>,
read 11 December 2026) allows copies of its material provided that Norges
Bank is quoted as the source, with no changes to the content, and disclaims
liability for errors in the interest rate, statistics and exchange rate
information. Norway's national data catalogue lists the API as open data
under the [Norwegian Licence for Open Government Data (NLOD 2.0)](https://data.norge.no/nlod/en/2.0)
(<https://data.norge.no/en/datasets/23076ce8-b442-407c-817f-0d4ec3cbe744>,
read 11 December 2026; the entry is marked as unpublished by the publisher).
NLOD 2.0 allows copying, distribution and adaptation, including commercial
use, provided the source is credited.

For example: "Source: Norges Bank". The package ships no data, and the test
fixtures are synthetic (see `tests/fixtures/NOTICE.md`). Not affiliated with
or endorsed by Norges Bank.
