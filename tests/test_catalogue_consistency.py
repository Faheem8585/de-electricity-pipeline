"""The Python catalogue and the dbt seeds describe the same series and places.
If one changes without the other, these tests fail."""

import csv

from de_power.config import PROJECT_ROOT, SMARD_SERIES, WEATHER_LOCATIONS

SEEDS = PROJECT_ROOT / "dbt" / "seeds"


def read_seed(name):
    with open(SEEDS / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_smard_series_seed_matches_config():
    seed = {r["series_key"]: r for r in read_seed("smard_series.csv")}
    assert set(seed) == {s.key for s in SMARD_SERIES}
    for s in SMARD_SERIES:
        row = seed[s.key]
        assert int(row["filter_id"]) == s.filter_id
        assert row["region_key"] == s.region
        assert row["feed"] == s.feed
        assert row["unit"] == s.unit


def test_every_series_has_an_energy_source_or_is_price():
    sources = {r["energy_source_key"] for r in read_seed("energy_sources.csv")}
    for row in read_seed("smard_series.csv"):
        if row["flow_type"] == "price":
            assert row["energy_source_key"] == ""
        else:
            assert row["energy_source_key"] in sources


def test_weather_seed_matches_config():
    seed = {r["location_key"]: r for r in read_seed("weather_locations.csv")}
    assert set(seed) == {loc.key for loc in WEATHER_LOCATIONS}
    for loc in WEATHER_LOCATIONS:
        assert float(seed[loc.key]["latitude"]) == loc.latitude
        assert float(seed[loc.key]["longitude"]) == loc.longitude


def test_known_gaps_have_reason_and_review_date():
    for row in read_seed("known_source_gaps.csv"):
        assert row["reason"].strip()
        assert row["reviewed_on"].strip()
        assert row["first_local_date"] <= row["last_local_date"]
