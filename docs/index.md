# norgesbank-client

A typed Python wrapper around Norges Bank's
[open data API](https://www.norges-bank.no/en/topics/statistics/open-data/),
the SDMX REST service at `https://data.norges-bank.no/api`.

It lists the dataflows, describes their dimensions and codes, and fetches
exchange rates, the policy rate, NOWA and every other series as long, wide or
tidy [pandas](https://pandas.pydata.org/) DataFrames, with CSV/Excel/Parquet
export, incremental updates and a
[python-fire](https://github.com/google/python-fire) command line. No API key
is required.

```python
from norgesbank import NorgesBank

with NorgesBank() as nb:
    nb.exchange_rates("USD+EUR", start="2024", tidy=True)
    nb.policy_rate(start="2020")
```

The import name is `norgesbank`; the distribution is `norgesbank-client`.

```{toctree}
:maxdepth: 2
:caption: Guide

installation
usage
```

```{toctree}
:maxdepth: 2
:caption: Reference

api
changelog
```
