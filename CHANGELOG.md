# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- `policy_rate()` and the `policy-rate` command return the policy rate alone,
  one row per date. Since 0.1.0 they asked for `IR/{freq}.KPRA`, which also holds
  the overnight lending rate and the reserve rate: three rows per date, the
  overnight lending rate first, told apart only by `tenor`. They now ask for
  `IR/{freq}.KPRA.SD.R`. For all three rates use `data("IR", "B.KPRA")` or
  `norgesbank data IR B.KPRA`.

  **Check files saved from them.** The rows are right, but there are three per
  date: keep those with `tenor` `SD`, or delete the file and fetch it again, and
  update it with the key `B.KPRA.SD.R` from then on. A tidy file with the three
  rates still updates with `update_csv(path, "IR", "B.KPRA")`. With the key of one
  rate, `update_csv` now raises `ValueError` on such a file, instead of leaving
  the other two at an old date.
- In the tidy shape, the krone indices `I44` (import-weighted) and `TWI`
  (trade-weighted), which come with `exchange_rates()` without currencies and
  with keys such as `B..NOK.SP`, have the unit `index`. Since 0.1.0 it read
  `NOK per I44` and `NOK per TWI`, as if they were currencies. The values were
  right. The next `update_csv` corrects the unit in every stored row (and counts
  those rows as revised); fetch other saved files again, or replace the unit in
  them.
- `update_csv` fetches a series that is new to the file from the file's first
  date. Since 0.1.0 it got the look-back window only (30 days by default), without
  a warning, when every series in the file was still being published: a currency
  that Norges Bank adds with its history, or a key with more currencies. This
  takes one more request, on the run in which the series appears. A new series
  that ended before the look-back window is still not noticed.

  **Check files with an open key** (`B..NOK.SP`), or whose key has grown. Rows
  missed by an earlier version are not added on their own, as the file already
  holds the series: run `update_csv` once with the file's first date as `start`.
- `codes(flow, attribute, with_data=True)` raises `ValueError`. It returned an
  empty table, as if no code had data: the service answers this for dimensions
  only.
- A mapping key is checked as a text key is: `data(flow, {})` asks for every series
  (in a dataflow of three dimensions the address lost the dataflow and the request
  failed), and a code such as `"USD,EUR"` raises `ValueError` instead of returning
  an empty frame.
- An empty selection raises `ValueError`: `exchange_rates([])`, and an empty list
  in a mapping key, such as `{"base_cur": []}`. They returned every currency;
  pass `None` for that.
- Observations that are text (names, ISINs or dates, in a few dataflows) are
  reported with a warning in the log. `obs_value` holds numbers, so they are
  missing there, as before.
- Tables printed on the command line no longer have a blank line after every row
  when the output is redirected to a file on Windows, nor one at the end.
- The documentation says that `locale` sets the labels of the data only: the names
  in `dataflows()`, `dimensions()` and `codes()` are English.

### Changed

- The development lock file moves to wrapkit 0.11.8. The supported range is the
  same (`wrapkit>=0.11,<0.12`).
- `update_csv` runs on wrapkit's shared update, `wrapkit.incremental.update_frame`,
  instead of chaining `read_existing`, `select_new`, `upsert` and
  `write_frame` itself. What it adds, keeps and returns is unchanged (the
  look-back window, the key, `value` and `unit` compared for revisions), but:
  - the first run sorts the rows by the dimensions and then the date, as
    later runs already did (it used to keep the fetch order);
  - a stored file with other columns than the fetched rows (another flow's
    dimensions) raises `wrapkit.incremental.SchemaChangeError` instead of
    being merged into a mixed file.
- Require wrapkit 0.11 (`wrapkit>=0.11,<0.12`). Nothing changes for users of this package: 0.11 adds a shared update engine (`wrapkit.incremental.update_frame`) that a later release may use.
- Require wrapkit 0.10 (`wrapkit>=0.10,<0.11`). Every answer the client receives is now recorded with its time and hashes, the client can record and replay snapshots, and files written through `wrapkit.io.write_frame` are now the same bytes on every run and OS (CSV with `\n` line endings).

## [0.2.0] - 2026-12-18

### Changed

- Require wrapkit 0.9 (`wrapkit>=0.9,<0.10`).
- Require wrapkit 0.8 (`wrapkit>=0.8,<0.9`).
- `NorgesBank` is built on wrapkit's `BaseClient` (`wrapkit.client`), which
  now provides the session handling, `close()` and `with`, the User-Agent,
  the timeout, the throttle and the retries; this needs wrapkit 0.7
  (`wrapkit>=0.7,<0.8`). The constructor, methods, return values,
  exceptions and their messages, the rate limit, the User-Agent and the CLI
  are unchanged. Small differences:
  - `repr(client)` shows the settings (`NorgesBank(locale='en',
    timeout=60.0)`);
  - the client gains `session`, `user_agent` and `retries` attributes;
  - `base_url=""` now means the default base URL;
  - each request is also logged at `DEBUG` before it is sent (`GET` with
    the path and the query), ahead of the `HTTP` status line;
  - a connection error is re-raised as the same `requests` exception type,
    without the original chained to it.
- Require wrapkit 0.7 (`wrapkit>=0.7,<0.8`).
- Require wrapkit 0.6 (`wrapkit>=0.6,<0.7`), whose `write_frame`
  refuses Excel output to a `.xls` name instead of writing an `.xlsx`
  workbook under it.
- The documentation is published to GitHub Pages, at
  <https://hmorao95.github.io/norgesbank-client/>: the Docs workflow deploys
  the site on pushes to `main` instead of keeping it as a run artifact.
- Code moved to the standard wrapper layout (`cli.py`, `client.py`,
  `exceptions.py`, `sdmx_csv.py`): the Fire CLI (`NorgesBankCLI`, `main`,
  `cli`) moved from `norgesbank/__main__.py` to `norgesbank/cli.py`, and the
  SDMX-CSV helpers moved from `client.py` to `norgesbank/sdmx_csv.py`
  (`_paired_csv`, `_long_frame` and `_tidy` are now `paired_csv`,
  `long_frame` and `tidy_frame`); `python -m norgesbank` still works. The
  console script now targets `norgesbank.cli:cli`. Public imports from
  `norgesbank` are unchanged.
- Repository practices for contributors: pre-commit hooks are pinned to
  commit SHAs and now also check `pyproject.toml` (validate-pyproject),
  `uv.lock` (uv-lock) and the workflows (zizmor, actionlint,
  check-github-workflows); `.gitattributes` stores text with LF endings;
  `.editorconfig` and a pull request template were added; `CLAUDE.md` now
  only points to `AGENTS.md`, which gains "Writing for human readers" and
  "Code review" sections.
- Every import carries a comment on what the module uses it for, and every
  docstring summary starts with "This module", "This class", "This method" or
  "This function".

### Security

- The workflows' `actions/checkout` steps set `persist-credentials: false`,
  so the job token is not left in the checkout, and Dependabot waits until a
  release is 7 days old before proposing it (`cooldown`).

## [0.1.0] - 2026-12-11

### Added

- `NorgesBank`, a typed client of Norges Bank's open data API
  (`https://data.norges-bank.no/api`, SDMX REST), with English or Norwegian
  labels (`locale="en"` or `"no"`), usable as a context manager.
- `dataflows()`, `structure()`, `dimensions()`, `codes()` (optionally only
  the codes with data), `build_key()` and `availability()`.
- `data(flow, key, start, end)`: the long frame (codes, labels, period,
  date, value and attributes), `wide=True`, `tidy=True` and
  `as_polars=True`, with `first_n` / `last_n`. Parsing is `wrapkit.sdmx`'s;
  the client unpacks Norges Bank's `ID: Name` SDMX-CSV cells first.
- Shortcuts: `exchange_rates()` (tidy unit such as `NOK per 100 JPY`),
  `policy_rate()` and `nowa()`.
- `to_csv()`, `to_excel()`, `to_parquet()` and `update_csv()` (tidy CSV,
  look-back for revisions).
- One request every two seconds (`RATE_LIMIT`; no published limit), retries
  with backoff, bot-challenge detection (`BotChallengeError`), no response
  cache.
- The `norgesbank` command line (python-fire): `dataflows`, `dimensions`,
  `codes`, `data`, `exchange-rates`, `policy-rate`, `nowa`, `update-csv`.
- Network-free test suite on synthetic fixtures, Sphinx docs, CI, docs and
  release-triggered publish workflows.

[Unreleased]: https://github.com/hmorao95/norgesbank-client/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/hmorao95/norgesbank-client/compare/ec34eb4badd0...v0.2.0
[0.1.0]: https://github.com/hmorao95/norgesbank-client/tree/ec34eb4badd0
