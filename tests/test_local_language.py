"""Searching in the language of the study's own agencies: which country, which language, what the assistant is told."""
import pytest

from yfinder import agent, agent_tools, countries, refine
from yfinder.session import Session


@pytest.mark.parametrize("name, box, code", [
    ("Sao Paulo, Brazil", [-46.8, -23.8, -46.3, -23.4], "BRA"),
    ("Dakar, Senegal", [-17.55, 14.65, -17.4, 14.8], "SEN"),  # mostly sea
    ("Barcelona", [2.05, 41.3, 2.23, 41.47], "ESP"),          # no country in the name
    ("Chile", [-75.7, -56, -66.4, -17.5], "CHL"),             # most of the box is Argentina
    ("Georgia", [-85.6, 30.3, -80.8, 35], "USA"),             # the state, not the country
    ("Paris, Texas", [-95.7, 33.5, -95.4, 33.8], "USA"),
    ("Africa", [-18, -35, 52, 38], None),
    ("World", [-180, -60, 180, 80], None),
])
def test_the_country_of_a_study(name, box, code):
    assert countries.study_country(box, name) == code


def test_every_language_names_known_countries():
    known = {f["iso"] for f in countries.load()["features"]}
    for web, isos in countries.LANGUAGES.values():
        assert len(web) == 2 and set(isos.split()) <= known
    assert countries.languages_of("BRA") == [("Portuguese", "pt")]
    assert countries.languages_of("USA") == countries.languages_of("KEN") == countries.languages_of(None) == []


def scope(name, box):
    return agent.h_set_scope(Session("lang"), dict(extent_name=name, bbox=box, time_start="2020", time_end="2024",
                                             spatial_resolution_m=30, unit_of_analysis="district",
                                             temporal_frequency="annual", assumed=[], rationale=""))[0]


def test_setting_the_scope_tells_the_assistant_which_language_to_search_in():
    hint = scope("Sao Paulo, Brazil", [-46.8, -23.8, -46.3, -23.4])["local_search"]
    assert hint["country"] == "Brazil" and hint["languages"] == ["Portuguese"]
    assert "lang:pt" in hint["note"] and "statistics office" in hint["note"]
    two = scope("Zurich, Switzerland", [8.45, 47.32, 8.63, 47.43])["local_search"]["note"]
    assert "lang:fr or lang:de" in two and "whichever is used" in two


def test_no_extra_text_where_agencies_publish_in_english():
    assert "local_search" not in scope("New Haven, Connecticut", [-72.99, 41.24, -72.86, 41.35])
    assert "local_search" not in scope("World", [-180, -60, 180, 80])
    assert agent_tools.local_search_hint({}) is None


def test_the_instructions_use_the_hint():
    assert "local_search" in agent.SYSTEM
    v = {"scope": {"place": "Brazil", "time_start": "2020", "time_end": "2021"}, "needs": [{"measure": "land use"}]}
    assert "search in that language too" in refine.web_prompt([v])
