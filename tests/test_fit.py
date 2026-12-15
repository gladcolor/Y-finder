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
    assert f["overall_reason"] == fit.CHECK_DATES == ("Check the dates: the metadata do not say which years it covers; "
                                                      "the source page or a sample file usually does.")
    assert fit.ORDER["partial"] < fit.ORDER["likely"] < fit.ORDER["good"]


def test_dimension_not_asked_does_not_block_good():
    no_years = {"bbox": NEW_HAVEN, "spatial_resolution_m": 1}
    f = fit.assess({"region": "Connecticut", "res_m": 0.5}, no_years)
    assert f["overall"] == "good" and "overall_reason" not in f
    assert fit.asked(no_years) == ["extent", "resolution"]
    assert fit.asked({"bbox": NEW_HAVEN, "unit_of_analysis": " "}) == ["extent"]


def test_likely_names_every_open_dimension_and_unit_comparison():
    tracts = {"bbox": NEW_HAVEN, "time_start": "2020", "time_end": "2020", "unit_of_analysis": "census tract"}
    f = fit.assess({"region": "Connecticut", "res_m": 1000}, tracts)
    assert f["overall"] == "likely"
    assert f["overall_reason"] == (fit.CHECK_DATES + " Check the detail: the data come in 1 km cells; confirm they are "
                                   "fine enough to sum by census tract.")
    f = fit.assess({"region": "Connecticut"}, tracts)
    assert f["overall_reason"] == (fit.CHECK_DATES + " Check the detail: the metadata do not say how detailed it is; "
                                   "the source page or a sample file usually does.")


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
    assert s.startswith("likely (fits, needs a check: Check the dates:") and "time unknown" in s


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


# ---------------------------------------------------------------- "Fits, needs a check": what to check, and how
TRACTS = {"bbox": NEW_HAVEN, "time_start": "2020", "time_end": "2020", "unit_of_analysis": "census tract"}


def test_each_unstated_dimension_gets_its_own_check():
    f = fit.assess({"res_m": 1000, "t0": 2020, "t1": 2020}, TRACTS)  # no area listed
    assert f["overall"] == "likely" and f["overall_reason"] == (
        "Check the area: the metadata give no extent; confirm it covers your study area. Check the detail: the data come "
        "in 1 km cells; confirm they are fine enough to sum by census tract.")
    f = fit.assess({"region": "Connecticut", "t0": 2020, "t1": 2020, "type": "Raster / imagery"}, TRACTS)
    assert f["overall_reason"] == "Check the detail: the metadata do not give a cell size."
    f = fit.assess({"region": "Connecticut", "t0": 2020, "t1": 2020, "type": "Table"}, TRACTS)
    assert f["overall_reason"] == ("Check the detail: the metadata do not say which places this table reports by; "
                                   "confirm it can be joined by census tract.")
    f = fit.assess({"region": "Connecticut", "t0": 2020, "t1": 2020, "unit": "Map sheet"}, TRACTS)
    assert f["overall_reason"] == "Check the detail: the metadata give its detail as map sheet; confirm that suits analysis by census tract."


def test_mapped_features_get_the_vector_check():
    for meta in ({"type": "Feature Service"}, {"type": "Shapefile"}, {"type": "Polygon data"}, {"type": "KML"},
                 {"unit": "Polygon, line"}, {"title": "Hartford parcels"}, {"title": "Weather stations"}):
        f = fit.assess({"region": "Connecticut", "t0": 2020, "t1": 2020, **meta}, TRACTS)
        assert f["overall_reason"] == ("Check the detail: these are mapped features with no stated precision; they can be "
                                       "summed by census tract, but confirm how precisely they are placed."), meta
    grid = {"bbox": NEW_HAVEN, "time_start": "2020", "time_end": "2020", "spatial_resolution_m": 30}
    assert "summed to 30 m cells" in fit.assess({"region": "Connecticut", "t0": 2020, "type": "Vector"}, grid)["overall_reason"]
    assert "summed to 30 m cells" in fit.assess({"region": "Connecticut", "t0": 2020, "unit": "Parcel"}, grid)["overall_reason"]


def test_what_a_card_is_made_of():
    assert fit.geometry({"type": "Image Service"}) == fit.geometry({"type": "GeoTIFF"}) == "raster"
    assert fit.geometry({"type": "Scanned maps"}) == fit.geometry({"type": "Raster / imagery"}) == "raster"
    assert fit.geometry({"type": "Feature Service"}) == fit.geometry({"type": "Vector table"}) == "vector"
    assert fit.geometry({"type": "Table (country-year statistics)"}) == fit.geometry({"data_type": "table"}) == "table"
    assert fit.geometry({"type": "Vector and raster"}) == ""     # both: not clear
    assert fit.geometry({"type": "Dataset", "title": "Land cover of Kenya"}) == ""
    assert fit.geometry({"type": "Dataset", "title": "Kenya health facilities shapefile"}) == "vector"
    assert fit.geometry({"title": "Pakistan - Subnational Administrative Boundaries"}) == "vector"
    assert fit.geometry({"type": "Table", "unit": "Point"}) == "vector"  # occurrence records with coordinates


# ---------------------------------------------------------------- observation frequency: a hint, never a label
WEEK = {"bbox": NEW_HAVEN, "time_start": "2023-08-01", "time_end": "2023-08-06"}


def test_cadence_is_read_only_where_it_is_plain():
    assert fit.cadence({"title": "ERA5-Land Monthly Aggregated"}) == ("monthly", 30.4)
    assert fit.cadence({"title": "MOD13Q1.061 Terra Vegetation Indices 16-Day Global 250m"}) == ("16-day", 16.0)
    assert fit.cadence({"title": "SMAP L4 Global 3-hourly 9-km Surface and Root Zone Soil Moisture"})[0] == "3-hourly"
    assert fit.cadence({"title": "WAPOR Dekadal Interception"})[0] == "10-day"
    assert fit.cadence({"title": "Building permits", "time": "Monthly and annual files"})[0] == "monthly"  # the finest
    assert fit.cadence({"type": "Table (country-year statistics)"})[0] == "annual"
    assert fit.cadence({"description": "NDVI as monthly composites from Landsat."})[0] == "monthly"
    # a list names every frequency, and the finest counts: PRISM has daily grids as well as monthly ones
    assert fit.cadence({"description": "Daily and monthly temperature and precipitation at 4 km."})[0] == "daily"
    assert fit.cadence({"description": "Temporal resolution: seasonal or annual."})[0] == "seasonal"
    assert fit.cadence({"description": "Ambient (24-hour average) population at about 1 km."}) is None  # a span
    assert fit.cadence({"title": "Houston 30-Day Crime", "type": "Feature Service"}) is None  # a span of points
    assert fit.cadence({"description": "Temporal resolution: daily. Spatial resolution 4 km."})[0] == "daily"
    assert fit.cadence({"title": "Parcels as of 31 August 2022"}) == ("one-time", fit.ONCE)
    assert fit.cadence({"date_start": "2023-08-02", "date_end": "2023-08-02"}) == ("one-time", fit.ONCE)
    # not stated plainly: no cadence
    assert fit.cadence({"title": "City parcels", "description": "Parcels, updated daily from the assessor."}) is None
    assert fit.cadence({"title": "Land cover", "description": "Daily life in the city depends on land use."}) is None
    assert fit.cadence({"title": "OpenStreetMap extracts", "time": "Daily", "type": "Vector"}) is None  # released daily
    assert fit.cadence({"title": "Overture Maps", "description": "Places and buildings, released monthly."}) is None
    assert fit.cadence({"title": "Hansen Global Forest Change", "time": "2000 to 2023"}) is None


def test_hint_when_one_value_spans_the_window():
    f = fit.assess({"title": "Monthly precipitation", "region": "Connecticut", "t0": 2000, "t1": 2024}, WEEK)
    assert f["time"]["hint"] == "Monthly values: one value spans your 6-day window."
    assert f["time"]["label"] == "good" and f["overall"] == "good"   # a hint, never a label
    summer = dict(WEEK, time_start="2023-06-01", time_end="2023-08-31")
    f = fit.assess({"title": "Annual land cover", "region": "Connecticut", "t0": 2000, "t1": 2024}, summer)
    assert f["time"]["hint"] == "Annual values: one value spans your June to August 2023 window."
    # finer data, or data that suit the window: no hint
    assert "hint" not in fit.assess({"title": "Daily precipitation", "t0": 2000}, WEEK)["time"]
    assert "hint" not in fit.assess({"title": "Monthly precipitation", "t0": 2000}, summer)["time"]
    assert "hint" not in fit.assess({"title": "Precipitation", "t0": 2000}, WEEK)["time"]       # not stated
    assert "hint" not in fit.assess({"title": "Monthly precipitation", "t0": 2000}, {"bbox": NEW_HAVEN})["time"]


def test_hint_when_the_study_asks_for_finer_values():
    year = {"bbox": NEW_HAVEN, "time_start": "2023", "time_end": "2023", "temporal_frequency": "daily", "assumed": []}
    monthly = {"title": "Monthly mean PM2.5", "region": "Connecticut", "t0": 2000}
    assert fit.assess(monthly, year)["time"]["hint"] == "Monthly values: your study asks for daily values."
    assert "hint" not in fit.assess(monthly, dict(year, assumed=["frequency"]))["time"]   # only assumed: no hint
    q = "How did daily wildfire smoke affect PM2.5 by tract in 2023?"
    assert fit.assess(monthly, dict(year, assumed=["frequency"]), q)["time"]["hint"].endswith("asks for daily values.")
    hourly = "Does hourly NO2 follow weekday rush hours?"
    assert fit.frequency_hint({"title": "ERA5-Land Daily Aggregated"}, year, hourly) == "Daily values: your study asks for hourly values."
    assert fit.frequency_hint({"title": "ERA5-Land Hourly"}, year, hourly) == ""


def test_one_time_snapshot_for_a_study_of_change():
    years = {"bbox": NEW_HAVEN, "time_start": "2012", "time_end": "2022"}
    snap = {"title": "Tree canopy as of 2016", "region": "Connecticut"}
    assert fit.frequency_hint(snap, years, "How has tree canopy changed since 2012?") == \
        "One-time snapshot: it shows one moment, not change over your 2012 to 2022 window."
    assert fit.frequency_hint(snap, years, "Where is tree canopy lowest?") == ""
    assert fit.frequency_hint(snap, dict(years, time_start="2016", time_end="2016"), "How has canopy changed?") == ""


def test_hint_reaches_the_model_and_skips_poor_time():
    f = fit.assess({"title": "Monthly precipitation", "region": "Connecticut", "t0": 2000}, WEEK)
    assert "; time hint: Monthly values: one value spans your 6-day window.)" in fit.short(f)
    old = fit.assess({"title": "Monthly precipitation", "t0": 1990, "t1": 1995}, WEEK)
    assert old["time"]["label"] == "poor" and "hint" not in old["time"]
