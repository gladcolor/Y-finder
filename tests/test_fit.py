"""Scope-fit rules: these labels are what users see, so each rule gets a known-answer test."""
from yfinder import fit
from yfinder.geo import coverage_fraction, parse_resolution_m

NEW_HAVEN = [-72.998, 41.246, -72.86, 41.351]
KENYA = [34.0, -0.5, 35.0, 0.8]
SCOPE = {"bbox": NEW_HAVEN, "time_start": "2025-06-01", "time_end": "2025-08-31", "spatial_resolution_m": 1,
         "unit_of_analysis": "water site"}


def test_resolution_too_coarse_for_habitats():
    s2 = {"bbox": [-180, -90, 180, 90], "t0": 2015, "t1": None, "res_m": 10}
    f = fit.assess(s2, SCOPE)
    assert f["resolution"]["label"] == "poor"
    assert f["overall"] == "poor"
    assert "10 m" in f["resolution"]["reason"]


def test_resolution_partial_and_good():
    assert fit.assess({"res_m": 3}, SCOPE)["resolution"]["label"] == "partial"     # 3 m vs 1 m need
    assert fit.assess({"res_m": 0.3}, SCOPE)["resolution"]["label"] == "good"


def test_us_dataset_does_not_cover_kenya():
    f = fit.assess({"region": "US", "res_m": 0.6}, {"bbox": KENYA})
    assert f["extent"]["label"] == "poor"


def test_connecticut_dataset_covers_new_haven():
    assert fit.assess({"region": "Connecticut"}, SCOPE)["extent"]["label"] == "good"


def test_partial_extent():
    half = [-72.93, 41.2, -72.0, 41.4]  # covers the eastern half of the study box
    assert fit.check_extent({"bbox": half}, SCOPE)["label"] == "partial"


def test_time_ends_before_window():
    f = fit.check_time({"t0": 2000, "t1": 2015}, {"time_start": "2020", "time_end": "2023"})
    assert f["label"] == "poor" and "before" in f["reason"]


def test_time_partial_overlap():
    f = fit.check_time({"t0": 2018, "t1": 2021}, {"time_start": "2015", "time_end": "2023"})
    assert f["label"] == "partial"


def test_ongoing_record_serves_near_future_window():
    f = fit.check_time({"t0": 1979, "t1": None}, {"time_start": "2027-06-01", "time_end": "2027-08-31"})
    assert f["label"] == "good" and "Ongoing" in f["reason"]


def test_same_month_window_is_covered_by_multiyear_record():
    f = fit.check_time({"t0": 2017, "t1": None}, {"time_start": "2023-06-01", "time_end": "2023-06-30"})
    assert f["label"] == "good", f
    f2 = fit.check_time({"t0": 2017, "t1": 2023}, {"time_start": "2023-06-01", "time_end": "2023-06-30"})
    assert f2["label"] == "good", f2


def test_exact_end_date_is_not_stretched_to_year_end():
    f = fit.check_time({"t0": "2020-01-01", "t1": "2023-01-31"}, {"time_start": "2023-07-01", "time_end": "2023-08-31"})
    assert f["label"] == "poor", f


def test_point_records_do_not_auto_pass_resolution():
    assert fit.check_resolution({"unit": "Monitor point"}, {"spatial_resolution_m": 1})["label"] == "unknown"


def test_unknown_when_metadata_missing():
    f = fit.assess({}, SCOPE)
    assert f["overall"] == "unknown"


def test_reporting_unit_hierarchy():
    tract_scope = {"unit_of_analysis": "census tract"}
    assert fit.check_resolution({"unit": "Block group, tract"}, tract_scope)["label"] == "good"
    assert fit.check_resolution({"unit": "County"}, tract_scope)["label"] == "poor"
    assert fit.check_resolution({"unit": "Town"}, tract_scope)["label"] == "partial"


def test_unit_rank_prefers_finest():
    assert fit.unit_rank("Block group and custom areas") == 2
    assert fit.unit_rank("Block") == 1
    assert fit.unit_rank("Tract, county") == 3


def test_access_labels():
    assert fit.check_access({"access_class": "yale", "access": "Yale license"})["label"] == "yale"
    assert fit.check_access({"access_class": "open"})["label"] == "open"


def test_parse_resolution_text():
    assert parse_resolution_m("Sentinel-2 imagery at 10 m resolution") == 10
    assert parse_resolution_m("gridded at 1 km") == 1000
    assert abs(parse_resolution_m("0.25 degree grid") - 27830) < 1
    assert parse_resolution_m("rotated 30 degrees") is None
    assert parse_resolution_m(None) is None


def test_coverage_fraction_bounds():
    assert coverage_fraction([-180, -90, 180, 90], NEW_HAVEN) == 1.0
    assert coverage_fraction(KENYA, NEW_HAVEN) == 0.0


# ---------------------------------------------------------------- confirmed fit versus likely fit
def test_unknown_asked_dimension_makes_likely_not_good():
    f = fit.assess({"region": "Connecticut", "res_m": 0.5}, SCOPE)  # the study asks for summer 2025; no dates listed
    assert f["time"]["label"] == "unknown"
    assert f["overall"] == "likely"
    assert f["overall_reason"] == "Likely fit: time period not stated in the metadata"
    assert fit.ORDER["partial"] < fit.ORDER["likely"] < fit.ORDER["good"]


def test_dimension_not_asked_does_not_block_good():
    no_years = {"bbox": NEW_HAVEN, "spatial_resolution_m": 1}
    f = fit.assess({"region": "Connecticut", "res_m": 0.5}, no_years)
    assert f["overall"] == "good" and "overall_reason" not in f
    assert fit.asked(no_years) == ["extent", "resolution"]
    assert fit.asked({"bbox": NEW_HAVEN, "unit_of_analysis": " "}) == ["extent"]


def test_likely_names_every_open_dimension_and_unit_comparison():
    tracts = {"bbox": NEW_HAVEN, "time_start": "2020", "time_end": "2020", "unit_of_analysis": "census tract"}
    f = fit.assess({"region": "Connecticut", "res_m": 30}, tracts)
    assert f["overall"] == "likely"
    assert "time period not stated" in f["overall_reason"]
    assert "detail not comparable with your unit of analysis" in f["overall_reason"]
    f = fit.assess({"region": "Connecticut"}, tracts)
    assert f["overall_reason"] == "Likely fit: time period and spatial detail not stated in the metadata"


def test_partial_and_poor_stay_as_they_are():
    f = fit.assess({"region": "Connecticut", "res_m": 3}, SCOPE)  # time unknown, detail partial
    assert f["overall"] == "partial" and "overall_reason" not in f
    assert fit.assess({}, SCOPE)["overall"] == "unknown"


def test_values_from_the_model_or_a_web_page_say_so():
    meta = {"region": "Connecticut", "t0": "2020", "t1": "2021", "res_m": 0.5, "from_model": {"t0": "web", "t1": "web", "res_m": "model"}}
    f = fit.assess(meta, {"bbox": NEW_HAVEN, "time_start": "2020", "spatial_resolution_m": 1})
    assert f["time"]["reason"].endswith("(dates from a web page, not catalog metadata)")
    assert f["resolution"]["reason"].endswith("(detail from the AI model, not catalog metadata)")
    assert "not catalog" not in f["extent"]["reason"]


def test_short_summary_shows_likely_and_the_open_dimension():
    s = fit.short(fit.assess({"region": "Connecticut", "res_m": 0.5}, SCOPE))
    assert s.startswith("likely (") and "time unknown" in s


# ---------------------------------------------------------------- the study area's country
TORONTO = [-79.5, 43.6, -79.2, 43.8]


def test_us_card_is_poor_for_toronto():
    for region in ("US", "conus", "us coasts"):
        f = fit.check_extent({"region": region}, {"bbox": TORONTO})
        assert f["label"] == "poor" and "Canada" in f["reason"], region
    assert fit.assess({"region": "US", "unit": "tract"}, {"bbox": TORONTO})["overall"] == "poor"


def test_border_straddling_study_area_is_partial_not_poor():
    buffalo_and_fort_erie = [-79.2, 42.8, -78.7, 43.2]
    f = fit.check_extent({"region": "US"}, {"bbox": buffalo_and_fort_erie})
    assert f["label"] == "partial" and "Canada" in f["reason"]
    san_diego_and_tijuana = [-117.3, 32.4, -116.8, 32.7]
    assert fit.check_extent({"region": "US"}, {"bbox": san_diego_and_tijuana})["label"] == "partial"


def test_us_study_areas_keep_their_good_extent():
    for box in (NEW_HAVEN, [-125, 24, -66, 49.5], [-122.5, 47.4, -122.2, 47.8], [-74.3, 40.5, -73.7, 40.95]):
        assert fit.check_extent({"region": "US"}, {"bbox": box})["label"] == "good", box
    assert fit.check_extent({"region": "Connecticut"}, SCOPE)["label"] == "good"


def test_country_lookup_is_offline_and_knows_us_states():
    from yfinder import countries
    assert countries.country_at(-79.38, 43.65) == "CAN" and countries.country_at(-72.93, 41.31) == "USA"
    assert countries.country_at(-40.0, 30.0) is None  # open sea
    assert countries.region_countries("New York")[1] == ("USA",)
    assert countries.region_countries("Kenya")[1] == ("KEN",)
    assert countries.region_countries("global") is None


# ---------------------------------------------------------------- real calendar dates
def test_adjacent_days_do_not_overlap():
    f = fit.check_time({"t0": "2020-01-01", "t1": "2023-01-31"}, {"time_start": "2023-02-01", "time_end": "2023-02-28"})
    assert f["label"] == "poor" and f["reason"] == "Ends on 31 January 2023, before your February 2023 window"


def test_day_precise_partial_overlap():
    f = fit.check_time({"t0": "2020-01-01", "t1": "2023-02-15"}, {"time_start": "2023-02-01", "time_end": "2023-02-28"})
    assert f["label"] == "partial" and f["reason"] == "Covers 1 to 15 February 2023 of your February 2023 window"


def test_year_only_means_the_whole_year():
    assert fit.check_time({"t0": "2020", "t1": "2020-12-31"}, {"time_start": "2020", "time_end": "2020"})["label"] == "good"
    half = fit.check_time({"t0": "2020", "t1": "2020-06-30"}, {"time_start": "2020", "time_end": "2020"})
    assert half["label"] == "partial" and "January to June 2020" in half["reason"]
    assert fit.check_time({"t0": "2023-02", "t1": "2023-02"}, {"time_start": "2023-02-01", "time_end": "2023-02-28"})["label"] == "good"


def test_exact_card_dates_beat_years():
    # A harvested card keeps its years (t0/t1) and, when the source gives them, exact dates (date_start/date_end).
    card = {"t0": 2022, "t1": 2022, "date_start": "2022-07-26", "date_end": "2022-07-31"}
    assert fit.check_time({"t0": 2022, "t1": 2022}, {"time_start": "2022-07-01", "time_end": "2022-07-15"})["label"] == "good"
    assert fit.check_time(card, {"time_start": "2022-07-01", "time_end": "2022-07-15"})["label"] == "poor"
    assert fit.check_time(card, {"time_start": "2022-07-26", "time_end": "2022-07-31"})["label"] == "good"
    assert fit.check_time({"t0": 2010, "date_start": "2010-03-01"}, {"time_start": "2024", "time_end": "2024"})["label"] == "good"
