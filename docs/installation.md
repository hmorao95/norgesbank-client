# Installation

Requires Python 3.12 or newer.

```bash
uv add norgesbank-client
# or
pip install norgesbank-client
```

To work on the package itself, clone it and let uv create the environment:

```bash
git clone https://github.com/hmorao95/norgesbank-client.git
cd norgesbank-client
uv sync
uv run norgesbank --help
```

## Optional extras

`as_polars=True` needs [polars](https://pola.rs/), an optional extra:

```bash
pip install "norgesbank-client[polars]"
```

`pyarrow` (Parquet export) is a regular dependency; Excel export uses
`openpyxl`, which comes with `wrapkit`.

## No API key

Norges Bank's API is public: no key or other secret is needed.

## Building these docs

```bash
uv run --group docs sphinx-build docs docs/_build/html
```
