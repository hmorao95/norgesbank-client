# Test fixtures

Every file here is **synthetic**: written by hand for the tests, not
downloaded. The values are invented. Their layout copies the shape of
Norges Bank's open data API (`https://data.norges-bank.no/api`) as seen on
2026-12-11: `format=sdmx-csv` answers (SDMX-CSV 2.0 with `ID:Name` headers
and `CODE: Name` cells) and SDMX-ML 2.1 structure messages.

Why synthetic: Norges Bank's disclaimer allows copies only with Norges Bank
quoted as the source and with no change to the content, and the API's own
data licence is not stated on its pages (the national data catalogue lists
NLOD 2.0 for the API, but that entry is unpublished). Trimmed real answers
would be changed content, so none are committed.

| File | Imitates |
|---|---|
| `exr_daily.csv` | `data/EXR/B.USD+JPY.NOK.SP?format=sdmx-csv` (JPY quoted per 100) |
| `ir_policy.csv` | `data/IR/B.KPRA?format=sdmx-csv` (the policy rate, `SD`, with the overnight lending rate, `OL`, and the reserve rate, `RR`) |
| `nowa.csv` | `data/SHORT_RATES/B.NOWA?format=sdmx-csv` (rate and volume) |
| `dataflows.xml` | `dataflow/all/all/latest?detail=allstubs` |
| `structure_exr.xml` | `dataflow/NB/EXR/latest?references=descendants` |
| `available_exr.xml` | `availableconstraint/NB,EXR/all` |

Data source for the real service: Norges Bank
(<https://www.norges-bank.no/en/topics/statistics/open-data/>).
