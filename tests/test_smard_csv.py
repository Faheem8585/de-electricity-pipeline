"""Tests for the SMARD CSV parser. All inputs are hand-written fixtures."""

import datetime as dt
import io
import logging

import pandas as pd
import pytest

from de_power.smard_csv import (
    SmardCsvError,
    match_series,
    parse_german_datetime,
    parse_german_number,
    parse_smard_csv,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.234,5", 1234.5),
        ("1.234.567,89", 1234567.89),
        ("12.300", 12300.0),  # thousands separator only: twelve thousand three hundred
        ("0,5", 0.5),
        ("12", 12.0),
        ("1234,25", 1234.25),  # no thousands separator is also valid
        ("-5,23", -5.23),  # negative price, not a missing value
        ("-1.012,5", -1012.5),
        ("  3,0 ", 3.0),
    ],
)
def test_parse_german_number(text, expected):
    assert parse_german_number(text) == pytest.approx(expected)


@pytest.mark.parametrize("text", ["-", "", "  ", None])
def test_missing_markers_become_none(text):
    assert parse_german_number(text) is None


@pytest.mark.parametrize("text", ["1,234.5", "12.5", "1.23", "1.2345,0", "abc", "1,2,3", "--5"])
def test_malformed_numbers_raise_instead_of_guessing(text):
    with pytest.raises(SmardCsvError):
        parse_german_number(text)


def test_naive_pandas_parsing_is_silently_wrong():
    """Documents the trap this parser exists for. Default pandas settings
    read the German '1.234' as 1.234 (a 1000x error) and raise no error."""
    naive = pd.read_csv(io.StringIO("a;b\n1.234;5,5\n"), sep=";")
    assert naive.loc[0, "a"] == pytest.approx(1.234)
    assert naive.loc[0, "b"] == "5,5"  # and the decimal comma stays text
    assert parse_german_number("1.234") == 1234.0


def test_german_date_order_is_day_first():
    assert parse_german_datetime("03.04.2026 05:00") == dt.datetime(2026, 4, 3, 5, 0)
    assert parse_german_datetime("03.04.2026", "05:15") == dt.datetime(2026, 4, 3, 5, 15)


@pytest.mark.parametrize(
    "text", ["2026-04-03 05:00", "31.02.2026 00:00", "03.04.2026", "13.13.2026 00:00"]
)
def test_bad_dates_raise(text):
    with pytest.raises(SmardCsvError):
        parse_german_datetime(text)


def test_match_series_by_german_label():
    assert match_series("Wind Onshore [MWh] Berechnete Auflösungen").key == "wind_onshore"
    assert (
        match_series("Deutschland/Luxemburg [€/MWh] Originalauflösungen").key == "day_ahead_price"
    )
    with pytest.raises(KeyError):
        match_series("Unbekannte Spalte [MWh]")


class TestCurrentFormatFixture:
    @pytest.fixture
    def parsed(self, fixtures_dir):
        return parse_smard_csv(fixtures_dir / "fixture_smard_hourly_2025-10-24_to_26.csv")

    def test_series_and_shape(self, parsed):
        # 24 + 24 + 25 hours (26 Oct 2025 is the 25-hour day); three known series
        assert set(parsed["series_key"]) == {"wind_onshore", "solar", "day_ahead_price"}
        assert (parsed.groupby("series_key").size() == 73).all()
        assert set(parsed["resolution"]) == {"hour"}

    def test_unknown_column_is_skipped_with_a_warning(self, fixtures_dir, caplog):
        with caplog.at_level(logging.WARNING):
            parse_smard_csv(fixtures_dir / "fixture_smard_hourly_2025-10-24_to_26.csv")
        assert "Unbekannte Spalte" in caplog.text

    def test_thousands_separator_and_negative_prices(self, parsed):
        wind = parsed[parsed.series_key == "wind_onshore"].sort_values("file_row")
        assert wind["value"].iloc[1] == pytest.approx(10111.25)  # "10.111,25"
        price = parsed[parsed.series_key == "day_ahead_price"]
        assert (price["value"] < 0).sum() == 6  # 13:00 and 14:00 on three days
        # most negative: 26 Oct 14:00, row index 63 (that day has an extra 02:00 row)
        assert price["value"].min() == pytest.approx(-5.23 - 63)

    def test_missing_value_is_nan_not_zero(self, parsed):
        solar = parsed[parsed.series_key == "solar"]
        assert solar["value"].isna().sum() == 1

    def test_repeated_october_hour_is_kept_twice_in_file_order(self, parsed):
        wind = parsed[parsed.series_key == "wind_onshore"]
        two_am = wind[wind.interval_start_local == pd.Timestamp("2025-10-26 02:00")]
        assert len(two_am) == 2
        # file order is what lets dbt tell CEST (first) from CET (second)
        assert two_am["file_row"].tolist() == sorted(two_am["file_row"].tolist())
        assert two_am["value"].tolist() == pytest.approx([15562.5, 15673.75])

    def test_bom_is_stripped_from_first_header(self, fixtures_dir):
        raw = (fixtures_dir / "fixture_smard_hourly_2025-10-24_to_26.csv").read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf")  # fixture really has a BOM
        assert len(parse_smard_csv(fixtures_dir / "fixture_smard_hourly_2025-10-24_to_26.csv"))


def test_old_header_format_quarter_hourly(fixtures_dir):
    parsed = parse_smard_csv(fixtures_dir / "fixture_smard_quarterhour_old_header.csv")
    assert set(parsed["resolution"]) == {"quarterhour"}
    load = parsed[parsed.series_key == "grid_load"].sort_values("file_row")["value"].tolist()
    assert load[0] == pytest.approx(12345.5)
    assert pd.isna(load[1])
    assert load[2] == pytest.approx(12300.0)
    assert parsed["interval_start_local"].min() == pd.Timestamp("2026-04-03 00:00")


def test_unrecognised_header_raises(tmp_path):
    f = tmp_path / "bad.csv"
    f.write_text("Zeit;Wert\n01.01.2026 00:00;1\n")
    with pytest.raises(SmardCsvError):
        parse_smard_csv(f)
