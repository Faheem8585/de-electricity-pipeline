# Test fixtures

Every file in this folder is a **hand-written test fixture**. None of them is
real SMARD or Open-Meteo data. The values are made up so the tests can check
exact results.

The CSV fixtures copy the layout of SMARD's CSV export: semicolon separator,
German number format, `DD.MM.YYYY HH:MM` timestamps in German local time,
`-` for missing values, and the repeated 02:00 hour on the October DST day.
I could not download a real SMARD CSV from the environment where this project
was built (see the README's Limitations section), so the header layout is
based on SMARD's published format, not on a file I checked byte for byte.

| File | What it covers |
|---|---|
| `fixture_smard_hourly_2025-10-24_to_26.csv` | Current header layout (`Datum von;Datum bis`), hourly, three local days including the 25-hour day, UTF-8 BOM, thousands separators, a missing value, negative prices, one unknown column |
| `fixture_smard_quarterhour_old_header.csv` | Older header layout (`Datum;Anfang;Ende`), quarter-hourly |
| `fixture_open_meteo_two_locations.json` | Shape of an Open-Meteo response for two locations |
