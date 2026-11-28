"""``/<resource>/autocomplete/<prefix>``: trigram word-similarity plus substring.

These run against real Postgres with pg_trgm, which is the point: the matching
happens in SQL (``word_similarity``), not in Python.
"""

from __future__ import annotations

import pytest


def names(rows, column="name"):
    return [row[column] for row in rows]


def test_prefix_and_case_insensitive_matches(api, catalog):
    assert names(api.autocomplete("ragas", "shankara")) == ["Shankarabharanam"]
    assert names(api.autocomplete("ragas", "SHANKARABHARANAM")) == ["Shankarabharanam"]
    assert names(api.autocomplete("artists", "chandra")) == ["M Chandrasekaran"]


def test_mid_word_substring_matches(api, catalog):
    found = names(api.autocomplete("ragas", "kalyani"))
    assert {"Yamunakalyani", "Purvikalyani"} <= set(found)


def test_a_typo_still_finds_the_name(api, catalog):
    assert "Shankarabharanam" in names(api.autocomplete("ragas", "shankarabharnam"))


def test_diacritics_in_the_query_are_normalised(api, catalog):
    assert "Todi" in names(api.autocomplete("ragas", "tōḍi"))  # spelled so in the 1971 source


def test_words_inside_long_names_match(api, catalog):
    # concert titles are long; the query only has to match part of one
    assert [c["id"] for c in api.autocomplete("concerts", "madras")] == [
        catalog.concerts["c2"]["id"]
    ]
    assert names(api.autocomplete("pieces", "nera")) == ["Nera Nammiti Nayya"]


def test_the_closest_name_ranks_first(api, catalog):
    results = api.autocomplete("ragas", "khamas")
    assert names(results)[0] == "Khamas"
    assert "Kokiladhvani" not in names(results)


def test_no_match_is_an_empty_list(api, catalog):
    assert api.autocomplete("ragas", "zzzzqx") == []


@pytest.mark.parametrize("query", [" ", "%", "_"])
def test_blank_and_wildcard_queries_match_nothing(api, catalog, query):
    assert api.autocomplete("ragas", query) == []


def test_limit_applies_and_is_capped(api, seed):
    seed.add_many("artists", [{"name": f"Chorus Singer {i:03d}"} for i in range(120)])
    # fuzzy and substring passes each return up to `limit`, so up to twice that merged
    assert 3 <= len(api.autocomplete("artists", "chorus", limit=3)) <= 6
    assert api.autocomplete("artists", "chorus", limit=0) == []
    capped = api.autocomplete("artists", "chorus", limit=500)  # each pass capped at 50
    assert 50 <= len(capped) <= 100


@pytest.mark.parametrize("query", ["limit=abc", "limit=-1"])
def test_bad_limit_is_400(api, catalog, query):
    resp = api.get(f"/ragas/autocomplete/kal?{query}")
    assert resp.status == 400
    assert "error" in resp.body


def test_results_are_full_rows(api, catalog):
    (row,) = api.autocomplete("ragas", "hindolam")
    assert row == catalog.ragas["Hindolam"]
