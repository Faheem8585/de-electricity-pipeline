# Manually downloaded SMARD CSV files go here

1. Open https://www.smard.de/home/downloadcenter/download-marktdaten/
2. Choose the categories (for example "Stromerzeugung: Realisierte Erzeugung",
   "Stromverbrauch: Realisierter Stromverbrauch", "Großhandelspreise"),
   region "Deutschland" (prices: "Deutschland/Luxemburg"), resolution
   "Viertelstunde" or "Stunde", and the date range.
3. Download as CSV and save the file in this folder.

`de-power ingest` reads every `*.csv` here. Files are parsed with the German
format rules described in `src/de_power/smard_csv.py`. Unknown columns are
skipped with a warning. If a CSV and the JSON download cover the same hour,
the JSON download wins (see `int_smard__hourly`). To use only CSV files, run
`de-power run --no-smard-api`.

CSV files in this folder are ignored by git.
