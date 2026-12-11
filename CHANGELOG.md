# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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

[Unreleased]: https://github.com/hmorao95/norgesbank-client/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/hmorao95/norgesbank-client/releases/tag/v0.1.0
