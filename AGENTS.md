# Agent guide

Instructions for AI coding agents working in this repository. Human contributors
may find it useful too.

## What this is

`norgesbank-client` (import name `norgesbank`, command `norgesbank`) is a
small, typed Python wrapper around Norges Bank's open data API, an SDMX REST
service at `https://data.norges-bank.no/api`. One client class
(`NorgesBank`) lists the dataflows, describes their dimensions and codes,
and fetches data as the long SDMX frame, a wide pivot or the tidy shape
shared with the author's other wrappers, with shortcuts for exchange rates,
the policy rate and NOWA, file export, incremental CSV updates and a
python-fire CLI. There is no response cache.

Layout:

- `src/norgesbank/`: the package.
  - `client.py`: `NorgesBank` (a subclass of wrapkit's `BaseClient`), the
    whole HTTP and data layer (the only module that makes requests), plus
    the look-back of `update_csv`.
  - `sdmx_csv.py`: pure helpers, no HTTP: the SDMX-CSV unpacking
    (`paired_csv`), the typed long frame (`long_frame`) and the tidy shape
    with the exchange-rate unit (`tidy_frame`).
  - `exceptions.py`: `NorgesBankError` and its subclasses.
  - `cli.py`: the Fire CLI (`NorgesBankCLI`; `main`, which returns the
    command's value for callers and tests; `cli`, the console-script entry
    point, which returns `None` so a successful command exits 0 and switches
    piped output to UTF-8).
  - `__main__.py`: only calls `norgesbank.cli.cli`, so
    `python -m norgesbank` works.
  - `__init__.py`: re-exports the public API; `py.typed` marks it typed.
- `tests/`: network-mocked pytest suite, plus one test marked `live`.
  `tests/fixtures/` holds synthetic answers in the API's shape (see its
  `NOTICE.md`).
- `docs/`: the Sphinx site (built in CI, published to GitHub Pages).

Shared plumbing comes from [`wrapkit`](https://github.com/hmorao95/wrapkit),
from PyPI (`wrapkit>=0.11,<0.12`): SDMX parsing (`wrapkit.sdmx`: dataflow
references and keys, period labels and bounds, SDMX-ML and SDMX-JSON
structure and availability messages, SDMX-CSV to the typed long frame,
`to_wide` / `to_tidy`), the client base class (`wrapkit.client.BaseClient`:
the session, `close` and `with`, the User-Agent, the base URL, the timeout,
the throttle and the retries), the package logger and CLI logging, the CLI
runner, polars conversion, the
incremental helpers and every file write (`wrapkit.io.write_frame`). Fix
shared bugs there, release it to PyPI, then raise the bound here. What stays
here: request building, error mapping and bot-challenge detection, the
rewrite of Norges Bank's `ID: Name` SDMX-CSV cells into separate code and
label columns, the exchange-rate unit and the CLI.

`NorgesBank` declares its settings as `BaseClient` class attributes
(`RATE_LIMIT`, `RETRY_POLICY`, the logger, `NorgesBankError`, and
`force_user_agent = True`, so the client's User-Agent is sent even through a
caller's session) and overrides documented hooks only: `_check` (bot
challenges and `NorgesBankHTTPError`, letting a "no data" 404 through to
`_request`), `_throttle_key` (the base URL's `host[:port]`) and
`_repr_fields` (the locale). It exposes no `cache_dir`, so wrapkit's cache
stays off.

## Setup

```bash
uv sync
uv run norgesbank --help
```

On Windows, deep checkout paths break mypy and deptry ("filename too long"):
run `git config core.longpaths true`, and if needed point uv at a short
environment path with `UV_PROJECT_ENVIRONMENT`.

No API key is needed, and the test suite needs no network.

## Quality gate (must pass before every commit)

CI runs exactly these; run them locally first:

```bash
uv run ruff check .
uv run ruff format --check .
uv run codespell src tests docs README.md CHANGELOG.md
uv run deptry src
uv run interrogate -c pyproject.toml src tests         # docstring coverage >= 95%
uv run mypy                                             # strict
uv run ty check
uv run pytest                                           # also checks pyproject == CITATION == README
uv run --group docs sphinx-build -W --keep-going -b html docs docs/_build/html
uv lock --check
```

`uv run pytest` also enforces test coverage >= 95% (`fail_under` in
`[tool.coverage.report]`). `docs/usage.md` mirrors the README from "Usage"
to "Errors": keep them in step when a feature changes.

`uvx pre-commit run --all-files` runs the same tools as hooks (install them
once with `uvx pre-commit install`), plus checks of `pyproject.toml`
(`validate-pyproject`), of `uv.lock` (`uv-lock`) and of the workflows
(`zizmor`, `actionlint`, `check-github-workflows`). Every hook is pinned to a
commit SHA; keep the ruff and codespell hooks at the versions in `uv.lock`.

Do not weaken the gate to make it pass. Fix the code, or if a rule is genuinely
wrong for a case, add a narrowly-scoped ignore with a comment explaining why.

`.python-version` pins the local environment to Python 3.12, the supported
floor. CI sets `UV_PYTHON` for each job. Keep that variable.

## The API, as found

Checked on 11 December 2026. **Read this first:**
`https://data.norges-bank.no/robots.txt` (a Cloudflare-managed file)
disallows AI crawlers and AI agents by name, `Claude-User`, `ClaudeBot`,
`ChatGPT-User` and others, while allowing `*` with
`Content-Signal: search=yes,ai-train=no,use=reference`. The building agent
therefore stopped after three small data requests (made before it read the
file) and did **not** probe the structure, availability or error endpoints.
Do not probe the API as an agent; ask the owner to run `uv run pytest -m
live` or the CLI. Items below are marked **verified** (seen live) or
**assumed** (documented by Norges Bank, or standard Fusion Registry / SDMX
2.1 behaviour, not seen live here).

### Limits and terms

- **No published request limit** (open-data pages, read 2026-12-11).
  `data.norges-bank.no/robots.txt` has no `Crawl-delay`;
  `www.norges-bank.no/robots.txt` has `Crawl-delay: 5` for `*`.
  `RATE_LIMIT = RateLimit(requests_per_second=0.5)` (one request every 2 s),
  throttle key `data.norges-bank.no`. Keep every request behind it.
- The site is behind Cloudflare (`Server: cloudflare`, `cf-cache-status:
  DYNAMIC`, a `__cf_bm` bot-management cookie) (**verified**). A challenge
  (`cf-mitigated: challenge` or a "Just a moment..." page) raises
  `BotChallengeError`. Never add code that tries to pass it.
- No API key (**verified**).
- Terms: the disclaimer (`https://www.norges-bank.no/en/disclaimer/`, edited
  2020-08-22) allows copies with Norges Bank quoted as the source and no
  changes to the content. data.norge.no lists the API under NLOD 2.0, but
  that entry is marked unpublished. Fixtures are synthetic for that reason.

### Endpoints

- **Data:** `data/{flow}/{key}` (**verified**) with
  `data/EXR/B.USD.NOK.SP`. Norges Bank documents short keys too
  (`data/SHORT_RATES/.NOWA`, news item of 2023-10-18), so a key may have
  fewer parts than dimensions (**assumed**), used by `nowa()`
  (`SHORT_RATES/B.NOWA`). It is a wildcard for the rest: name every
  dimension where a shortcut promises one series, as `policy_rate()` does.
  - `format=csv` (**verified**): `;`-separated, no leading `STRUCTURE` or
    `DATAFLOW` column; each coded component is followed by a label column
    headed by the concept name (`FREQ;Frequency;BASE_CUR;Base Currency;...`),
    uncoded attributes (`DECIMALS`, `CALCULATED`) and `TIME_PERIOD`,
    `OBS_VALUE` are not. `locale=no` gives Norwegian labels and a decimal
    comma (`9,8093`). `wrapkit.sdmx.csv_columns` rejects it (no
    `STRUCTURE`/`DATAFLOW` lead, `;`), with or without `paired`.
  - `format=sdmx-csv` (**verified**, the client's choice): SDMX-CSV 2.0 with
    `labels=both`: `STRUCTURE,STRUCTURE_ID,ACTION`, then every component,
    headed `ID:Name` (`FREQ:Frequency`, `TIME_PERIOD:Time Period`); coded
    cells read `CODE: Name` (`B: Business`, `0: Units`), others plain
    (`2026-12-10`, `9.8093`, `4`, `false`); `STRUCTURE_ID` reads
    `NB:EXR(1.0): Exchange rates`; `ACTION` is `I`. Decimal point.
    `wrapkit.sdmx` does not read this form (it expects separate label
    columns), so `sdmx_csv.paired_csv` rewrites it to one code and one label column
    per component and `typed_frame(paired=True)` parses it.
  - `format=excel-both`, `excel-ts`, `csv-ts` exist (Norges Bank's guide).
  - `startPeriod`, `endPeriod` (documented, `2023-05-15`),
    `lastNObservations` (**verified**), `firstNObservations` (**assumed**).
  - `locale=en|no` (**verified** for `format=csv`; sent with `sdmx-csv`,
    whose labels it is assumed to set).
  - Content-Type `text/csv;charset=UTF-8`.
- **Dataflow list:** `dataflow/all/all/latest?detail=allstubs`
  (**assumed**) (SDMX 2.1). The answer is sniffed: JSON or SDMX-ML.
- **Structure:** `dataflow/NB/{id}/latest?references=descendants`
  (**assumed**). The agency `NB` is **verified** (`NB:EXR(1.0)`).
- **Availability:** `availableconstraint/NB,{id}/{key|all}` (**assumed**)
  (Fusion Registry; BIS's Fusion Registry answers it).
- EXR dimensions `FREQ.BASE_CUR.QUOTE_CUR.TENOR` and attributes `DECIMALS`,
  `CALCULATED`, `UNIT_MULT`, `COLLECTION` (`C`: "ECB concertation time
  14:15 CET") (**verified**). That some currencies are quoted per 100 units
  (`UNIT_MULT` 2) is **assumed** (Norges Bank's published tables).
  `BASE_CUR` also holds two index numbers of the krone, `I44` and `TWI`
  (`UNIT_MULT` 0, `CALCULATED` true): `tidy_frame` gives them the unit
  `index` (**assumed**, from an answer kept by another public client).
- `IR` has the dimensions `FREQ.INSTRUMENT_TYPE.TENOR.UNIT_MEASURE`. Under
  `KPRA` it holds three rates told apart by `TENOR`: `SD` (the policy rate,
  the sight deposit rate), `OL` (overnight lending) and `RR` (reserve rate),
  all with the label "Key policy rate" (**assumed**: three public clients of
  the API agree). `FREQ` is `B`, `M` or `A` and the unit is `R`. That the
  monthly and annual series have the same codes is **assumed**: one of those
  clients quotes the list of tenors with data, for all frequencies together.
  NOWA moved from `IR` to `SHORT_RATES` in 2023 (news item). Other dimensions
  of `SHORT_RATES`, and government securities flows (`GOVT_*`), are
  **unverified**.
- `OBS_VALUE` is text in a few flows (certificate names, ISINs, settlement
  dates in `CBC_*`; **assumed**): `long_frame` logs a warning, as `obs_value`
  holds numbers only.

### Errors

None seen live. The client treats a 404 whose body says "No Results Found",
"No data for" or "NoRecordsFound" as an empty result (Fusion Registry
wording, **assumed**) and any other non-2xx as `NorgesBankHTTPError` with
the body's text, markup removed, as `detail`.

## Conventions

- **Docstrings**: Google style: a summary line, an explanatory paragraph where
  useful, then `Args:` / `Returns:` / `Raises:`. `interrogate` and the ruff
  `D`/`DOC` rules enforce this.
- **Typing**: `mypy --strict` and `ty check` must pass; annotate everything.
- **Exceptions**: assign the message to a `msg` variable, then `raise` (ruff
  `EM`). Package errors derive from `NorgesBankError`.
- **HTTP**: every request goes through `NorgesBank._request`, which sends it
  with `BaseClient._send` (the shared throttle at `RATE_LIMIT`, the retries,
  the User-Agent, UTF-8 and `_check`: bot challenges and error mapping) and
  handles "no data" (`missing_ok`).
- **No caching**: never store API answers on disk. The only memos are in
  memory, per client: the dataflow list and the structures.
- **Imports**: fire is imported lazily (inside wrapkit's `run`).

## Writing for human readers

- Comments, docstrings, docs, changelog entries, commit messages and PR
  descriptions are read later by people who were not in the session that
  wrote them. Write for them.
- Base public text on the final code and on facts you checked. Start with the
  behaviour a user sees or the problem being fixed, then the implementation,
  and use the real names of functions, files and parameters.
- Leave out rejected approaches, intermediate edits, tool use, commands run
  locally, branch or draft status and session history, unless the reader
  needs them to understand the change.
- In a PR description, say what changed and why, plus what a reviewer must
  know that CI cannot show (a live API run, a decision about the data terms).
  Do not list the checks CI already runs.
- Keep existing comments that are still useful; change them only when the
  code change makes them wrong.
- Before finishing, reread every text you changed as a reader without the
  session's context would.

## Code review

- Be thorough: report bugs, regressions, weak or missing tests, unclear code,
  needless complexity and departures from this guide.
- Number the findings, order them by severity, cite the file and line, and
  mark each one blocking or non-blocking.
- Review the change, not the repository: do not report unrelated issues that
  were already there. Rules meant for agents' workflow do not apply to human
  authors.

## Tests

- Never hit the network. Register answers with `tests/conftest.py`'s
  `add_route` (the `mocked` fixture activates `responses`; unregistered URLs
  fail the test). The `nb` fixture is a client.
- `tests/conftest.py` loads `wrapkit.testing` (`pytest_plugins`); the
  autouse fixtures record wrapkit's sleeps (`wrapkit_sleeps`), reset the
  shared throttle (`wrapkit_fresh_throttles`) and undo the CLI's logging
  setup (`cli_logger_fixture`), so the 2 s spacing costs nothing.
- New fixtures: synthetic, small, listed in `tests/fixtures/NOTICE.md`.
- CLI tests drive `norgesbank.cli.main([...])` with an argv list.
- `uv run pytest -m live` runs one smoke test against the real API (two
  requests); CI does not. Only the owner runs it (see robots.txt above).

## Dependencies

- Add runtime deps with `uv add <pkg>`; dev/typing deps go in the `dev`/`typing`
  groups in `pyproject.toml`.
- A dependency used only at runtime by pandas (e.g. `pyarrow`) must be added to
  `[tool.deptry.per_rule_ignores] DEP002`, since it is not imported directly.

## Citation and data terms

Keep `CITATION.cff` and the README citation in step with each release (the
author e-mail is the GitHub no-reply address), and keep the README "Data and
terms" section true: the MIT License covers the code only, Norges Bank's
conditions (credit Norges Bank, no changes to the content) are stated, and no
real answers are committed or shipped.

## Git and releases

- Work on a branch (`feature/…`, `fix/…`, `chore/…`), open a PR, and squash-merge
  once CI is green.
- **Commit as the repo owner.** Do not skip hooks or bypass signing.
- **Releasing** (SemVer): after merging to `main`,
  1. move the `[Unreleased]` changelog items under a new `## [X.Y.Z] - <date>`
     section and update the compare links at the bottom;
  2. bump the version in **`pyproject.toml`**, **`CITATION.cff`** (`version` and
     `date-released`), **`src/norgesbank/__init__.py`** (`__version__`), the
     README citation line, and **`uv.lock`** (`uv lock`);
  3. commit, push, wait for CI;
  4. `git tag -a vX.Y.Z` and `gh release create vX.Y.Z`.
- Releases publish to PyPI as `norgesbank-client`: publishing a GitHub release
  runs `.github/workflows/publish.yml` (no manual trigger), which checks that
  the tag, `pyproject`, `CITATION` and `__version__` agree, then runs
  `uv build` and `uv publish` through PyPI Trusted Publishing (the `pypi`
  environment). Actions are pinned to commit SHAs; Dependabot keeps them
  current.
