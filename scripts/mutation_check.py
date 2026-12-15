"""Test the tests: break one safeguard at a time and confirm the suite fails.

Usage: python scripts/mutation_check.py
Exit code 0 only when the clean run passes and every mutant is killed.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MUTANTS = ["studies_model_links_trusted", "studies_run_without_click", "paid_mode_always_on", "paid_focus_keeps_unsourced_urls", "luna_keeps_unsourced_urls", "read_page_follows_private_redirect", 'refine_web_dead_links_kept', 'refine_web_makes_ready', 'refine_missing_is_found', 'refine_browser_hint_trusted', "resolution_always_good", "extent_ignored", "time_ignored", "overall_best_not_worst", "everything_verified",
           "no_url_safety", "tokenizer_drops_sensor_names", "no_synonyms", "graph_keeps_bad_edges",
           "downloads_kept_after_session", "download_follows_redirects", "geolibre_any_url",
           "previews_not_session_only",
           "browser_cookies_to_any_site", "browser_opens_licensed_pages", "dead_links_trusted",
           "explore_ignores_pause", "explore_hides_uneven_sample", "explore_no_stand_in_note",
           "acs_always_income", "socrata_first_rows", "dataverse_no_join",
           "geocode_takes_first_answer", "us_box_spans_globe", "tables_without_years",
           "already_card_without_layer", "acs_ignores_age", "feedback_keeps_everything", "rate_limit_trusts_any_header",
           "gl_style_any_color", "harvest_unsafe_urls", "search_ignores_meaning", "services_accept_http",
           "model_switch_untested", "deepseek_no_credit_no_fallback", "found_keeps_question",
           "cog_follows_redirects", "cog_accepts_browser_url", "agol_public_means_open"]


MUTANTS += ['share_ignores_delete_token', 'import_trusts_layer_urls', 'time_limit_fails_nightly', 'health_always_ok']
# Answer correctness: confirmed versus likely fit, countries, dates, readiness, versions, joins and similar studies.
MUTANTS += ['likely_counts_as_good', 'country_check_ignored', 'dates_rounded_to_month', 'model_values_unlabelled',
            'refine_trusts_unverified_picks', 'refine_unit_not_required', 'preview_sig_ignores_measure',
            'preview_late_job_overwrites', 'stale_findings_fed_to_chat', 'stale_findings_exported', 'grid_drops_rows',
            'join_ignores_duplicate_ids', 'join_trusts_any_shared_id', 'join_ignores_study_area',
            'studies_authors_truncated', 'studies_keep_weak_matches', 'studies_instruments_as_datasets', 'openalex_no_cooldown']
MUTANTS += ['refresh_restarts_from_scratch', 'sweep_drops_recent_updates', 'sweep_drops_failed_parts',
            'adopted_refresh_drops_cards', 'stop_reasons_merged', 'stall_never_warns', 'failed_embeddings_ok',
            'vectors_mixed_sets_served', 'spend_skips_background', 'method_search_scans_vectors', 'dates_cut_to_years']
# Sharing integrity, the Catalog search while typing and the privacy-safe visit counts.
MUTANTS += ['share_updates_without_asking', 'delete_keeps_shares', 'typing_runs_vector_search',
            'events_accept_any_name', 'events_store_ip', 'events_count_robots']
# Search lists: one place per product, its newest version first and the others listed under it (a listed original
# stands for a mirror that waits); the study place's own strong layers pass the harvested cap, and only they do; a
# question without Latin letters is searched by meaning.
MUTANTS += ['series_key_merges_products', 'versions_dropped', 'oldest_version_stands', 'place_cards_capped',
            'any_card_passes_the_cap', 'non_latin_finds_nothing', 'start_outranks_version',
            'waiting_copy_keeps_the_place']
# "Fits, needs a check" says what to check (mapped features get their own words), the observation-frequency hint, and
# accents folded wherever words are compared.
MUTANTS += ['frequency_hint_ignored', 'vector_check_text_missing', 'accents_not_folded']
# Licensed cards: at most two among open results, no request to a domain that forbids automated reading, no price figure.
MUTANTS += ['local_language_hint_lost']
# Facts from a title or a map service: a title never makes a poor fit, and a private address is never read.
MUTANTS += ['title_year_makes_poor', 'service_facts_private_host']
MUTANTS += ['licensed_cap_ignored', 'licensed_floor_ignored', 'blocked_domain_fetched', 'price_figure_passes']

# Try each guard's owning tests first. A survivor still runs the complete suite.
# The clean baseline always runs the complete suite too.
FOCUS = {}
for names, files in [
    ('studies_model_links_trusted studies_run_without_click', 'test_studies'),
    ('paid_mode_always_on paid_focus_keeps_unsourced_urls', 'test_paid_search test_luna_web'),
    ('luna_keeps_unsourced_urls read_page_follows_private_redirect', 'test_luna_web'),
    ('refine_web_dead_links_kept refine_web_makes_ready refine_missing_is_found refine_browser_hint_trusted', 'test_refine'),
    ('resolution_always_good extent_ignored time_ignored overall_best_not_worst', 'test_fit'),
    ('everything_verified tokenizer_drops_sensor_names no_synonyms graph_keeps_bad_edges', 'test_catalog_agent'),
    ('no_url_safety', 'test_sources_safety'),
    ('downloads_kept_after_session download_follows_redirects', 'test_downloads'),
    ('geolibre_any_url', 'test_geolibre'),
    ('previews_not_session_only', 'test_previews'),
    ('browser_cookies_to_any_site browser_opens_licensed_pages', 'test_browser'),
    ('dead_links_trusted', 'test_app'),
    ('explore_ignores_pause explore_hides_uneven_sample explore_no_stand_in_note', 'test_explore test_audit_fixes'),
    ('acs_always_income acs_ignores_age socrata_first_rows geocode_takes_first_answer us_box_spans_globe already_card_without_layer tables_without_years', 'test_audit_fixes test_nonspatial'),
    ('dataverse_no_join', 'test_nonspatial'),
    ('feedback_keeps_everything rate_limit_trusts_any_header', 'test_guide_cost_feedback test_app'),
    ('gl_style_any_color', 'test_gl_style'),
    ('harvest_unsafe_urls search_ignores_meaning', 'test_harvest test_harvest_services'),
    ('services_accept_http', 'test_services'),
    ('model_switch_untested', 'test_models'),
    ('deepseek_no_credit_no_fallback', 'test_websearch'),
    ('found_keeps_question', 'test_discovery test_discovery_round2'),
    ('cog_follows_redirects cog_accepts_browser_url', 'test_catalog_previews'),
    ('agol_public_means_open', 'test_arcgis_access'),
    ('share_ignores_delete_token', 'test_projects'),
    ('import_trusts_layer_urls', 'test_project_browser'),
    ('time_limit_fails_nightly health_always_ok', 'test_health'),
    ('likely_counts_as_good country_check_ignored dates_rounded_to_month model_values_unlabelled', 'test_fit test_catalog_agent'),
    ('refine_trusts_unverified_picks refine_unit_not_required', 'test_refine'),
    ('preview_sig_ignores_measure preview_late_job_overwrites', 'test_previews test_browser'),
    ('stale_findings_fed_to_chat grid_drops_rows join_ignores_duplicate_ids join_trusts_any_shared_id join_ignores_study_area', 'test_explore'),
    ('stale_findings_exported', 'test_project_browser'),
    ('studies_authors_truncated studies_keep_weak_matches studies_instruments_as_datasets openalex_no_cooldown', 'test_studies'),
    ('refresh_restarts_from_scratch sweep_drops_recent_updates sweep_drops_failed_parts adopted_refresh_drops_cards '
     'stop_reasons_merged stall_never_warns', 'test_harvest_sweeps'),
    ('failed_embeddings_ok vectors_mixed_sets_served method_search_scans_vectors', 'test_vectors'),
    ('spend_skips_background', 'test_health test_vectors'),
    ('dates_cut_to_years', 'test_harvest'),
    ('share_updates_without_asking delete_keeps_shares typing_runs_vector_search events_accept_any_name events_store_ip '
     'events_count_robots', 'test_share_and_counts'),
    ('series_key_merges_products versions_dropped oldest_version_stands place_cards_capped any_card_passes_the_cap '
     'non_latin_finds_nothing start_outranks_version waiting_copy_keeps_the_place',
     'test_search_lists test_harvest test_vectors'),
    ('frequency_hint_ignored vector_check_text_missing', 'test_fit'),
    ('accents_not_folded', 'test_search_lists'),
    ('local_language_hint_lost', 'test_local_language'),
    ('title_year_makes_poor service_facts_private_host', 'test_clues'),
    ('licensed_cap_ignored licensed_floor_ignored blocked_domain_fetched price_figure_passes', 'test_licensed'),
]:
    for name in names.split():
        FOCUS[name] = ['tests/' + f + '.py' for f in files.split()]


def run(mutant=None):
    env = dict(os.environ)
    env.pop("YF_MUTANT", None)
    if mutant:
        env["YF_MUTANT"] = mutant
    def execute(paths):
        return subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', *paths, '-p', 'no:cacheprovider'],
                              cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')
    r = execute(FOCUS.get(mutant, ['tests']))
    if mutant and r.returncode == 0 and mutant in FOCUS:
        r = execute(['tests'])
    logs = Path(ROOT) / 'runtime' / 'mutation_results'
    logs.mkdir(parents=True, exist_ok=True)
    (logs / ((mutant or 'clean') + '.log')).write_text(r.stdout + r.stderr, encoding='utf-8')
    last = (r.stdout.strip().splitlines() or [""])[-1]
    return r.returncode, last


code, last = run()
print(f"clean run: {'PASS' if code == 0 else 'FAIL'}  ({last})")
ok = code == 0
for m in MUTANTS:
    code, last = run(m)
    killed = code != 0
    ok &= killed
    print(f"{'killed  ' if killed else 'SURVIVED'} {m:32s} {last}")
sys.exit(0 if ok else 1)
