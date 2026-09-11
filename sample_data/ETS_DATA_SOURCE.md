# Where the ETS index comes from

`ets_sector_index.csv` in this folder is generated, not hand written. It is a
compact summary of the EEA's EU ETS data viewer dataset, which is published from
the EU Union Registry and updated roughly annually.

The raw export is about 3 MB and is deliberately not committed here: only the
8 KB index the module actually reads.

## Rebuilding it

1. Download the current "EU Emissions Trading System (EU ETS) data from the
   Union Registry" dataset from the EEA (search the EEA data catalogue for
   "EU ETS data viewer"). The file used to build the current index was
   `ETS_Database_July_2026.xlsx`.
2. Run:

   ```bash
   python3 scripts/build_ets_index.py \
       --input ETS_Database_July_2026.xlsx \
       --out sample_data/ets_sector_index.csv
   ```

3. Re-run the test suite. `tests/test_ets.py` checks the index loads, that the
   arithmetic in each row is self consistent, and that the power sector still
   carries more allowance pressure than steel, which is a sanity check on the
   data rather than on the code.

## What the source data contains

Verified emissions, allocated allowances and surrendered units, aggregated by
country, main activity code and year, 2005 onwards, for around 15,000 stationary
installations plus aviation and maritime operators.

It carries no operator or installation names. Nothing built from it can confirm
that a specific company holds an ETS permit, which is why the module scores
sector level pressure and labels it as such.
