"""The list-endpoint query semantics the two UIs rely on.

Filters are ANDed, repeated params mean IN, the string ``null`` means IS NULL,
and ``limit`` / ``offset`` / ``order_by`` are reserved.
"""

from __future__ import annotations

import pytest

from tests.backend.support.entities import NONEXISTENT_ID


def ids(rows):
    return [row["id"] for row in rows]


def test_repeated_params_mean_in_and_unknown_ids_are_ignored(api, catalog):
    wanted = [
        catalog.pieces["Kapali"]["id"],
        catalog.pieces["Sujana Jivana"]["id"],
    ]
    rows = api.list_rows("pieces", {"id": wanted + [NONEXISTENT_ID]})
    assert ids(rows) == sorted(wanted)


def test_text_and_integer_filters_are_coerced(api, catalog):
    (row,) = api.list_rows("concerts", {"year": 1980})
    assert row["id"] == catalog.concerts["c1"]["id"]

    both = api.list_rows("concerts", {"year": [1980, 1971]})
    assert ids(both) == ids(catalog.concerts.values())

    (by_title,) = api.list_rows("concerts", {"title": "K V Narayanaswamy at The Music Academy, Madras, 27.12.1971"})
    assert by_title["id"] == catalog.concerts["c2"]["id"]


def test_filters_are_anded(api, catalog):
    kvn = catalog.artists["KV Narayanaswamy"]["id"]
    headlining = api.list_rows("concert-artists", {"artist_id": kvn, "role": "main artist"})
    assert len(headlining) == 2  # both concerts
    raghu = catalog.artists["Palghat Raghu"]["id"]
    assert len(api.list_rows("concert-artists", {"artist_id": raghu, "role": "main artist"})) == 0
    assert len(api.list_rows("concert-artists", {"artist_id": raghu, "role": "accompanist"})) == 1

    c1 = catalog.concerts["c1"]["id"]
    (lead,) = api.list_rows("concert-artists", {"concert_id": c1, "role": "main artist"})
    assert lead["artist_id"] == kvn


def test_a_filter_value_with_a_space_survives_url_encoding(api, catalog):
    resp = api.get("/concert-artists/?role=main%20artist")
    assert resp.status == 200
    assert len(resp.body) == 2  # one main artist per concert


def test_null_filters_match_missing_values(api, catalog):
    """The review UI's 'pieces missing a composer/raga/talam' tabs."""
    rows = api.list_rows("pieces", {"composer_id": None})
    assert sorted(r["name"] for r in rows) == [
        "Nand Ke Lala", "RTP (Purvikalyani)", "RTP (Shanmukhapriya)",
    ]

    sivan = catalog.composers["Papanasam Sivan"]["id"]
    mixed = api.list_rows("pieces", {"composer_id": [None, sivan]})
    assert sorted(r["name"] for r in mixed) == [
        "Ini Oru Kanam", "Kapali", "Karunanidhiye Taye", "Nand Ke Lala",
        "RTP (Purvikalyani)", "RTP (Shanmukhapriya)",
    ]

    no_talam = api.list_rows("pieces", {"talam_id": None})
    assert sorted(r["name"] for r in no_talam) == ["Ambhodheshviha", "Nand Ke Lala"]

    assert api.list_rows("pieces", {"raga_id": None}) == []


def test_order_by_ascending_and_descending(api, catalog):
    c1 = catalog.concerts["c1"]["id"]
    asc = api.list_rows("setlist-items", {"concert_id": c1}, order_by="sequence_number")
    assert [r["sequence_number"] for r in asc] == list(range(1, 17))

    desc = api.list_rows("setlist-items", {"concert_id": c1}, order_by="-timestamp_seconds")
    assert [r["sequence_number"] for r in desc] == list(range(16, 0, -1))

    newest_first = api.list_rows("concerts", order_by="-id")
    assert ids(newest_first) == sorted(ids(newest_first), reverse=True)


def test_limit_and_offset_page_through_everything(api, catalog):
    everything = api.list_rows("setlist-items")
    assert len(everything) == 31  # 16 + 15 items

    pages = [api.list_rows("setlist-items", limit=10, offset=o) for o in (0, 10, 20, 30)]
    assert [len(p) for p in pages] == [10, 10, 10, 1]
    assert ids([row for page in pages for row in page]) == ids(everything)

    assert api.list_rows("setlist-items", limit=0) == []
    assert api.list_rows("setlist-items", offset=100) == []


def test_list_all_follows_pages_like_the_ui(api, catalog):
    rows = api.list_all("setlist-items", limit=3)
    assert ids(rows) == ids(catalog.setlist_items)


def test_default_page_size_and_hard_limit(api, seed):
    seed.add_many("artists", [{"name": f"Artist {i}"} for i in range(2001)])
    assert len(api.list_rows("artists")) == 200  # DEFAULT_LIMIT
    assert len(api.list_rows("artists", limit=5000)) == 2000  # clamped to MAX_LIMIT
    assert len(api.list_rows("artists", limit=5000, offset=2000)) == 1


def test_get_many_chunks_long_id_lists(api, seed):
    rows = seed.add_many("artists", [{"name": f"Artist {i}"} for i in range(450)])
    wanted = ids(rows)
    fetched = api.get_many("artists", wanted + wanted[:10])  # duplicates are dropped
    assert sorted(ids(fetched)) == sorted(wanted)


@pytest.mark.parametrize(
    "query",
    [
        "limit=abc",
        "limit=-1",
        "offset=abc",
        "offset=-5",
        "id=abc",
        "no_such_column=1",
        "order_by=no_such_column",
        "order_by=-no_such_column",
    ],
)
def test_bad_query_parameters_are_400(api, catalog, query):
    resp = api.get(f"/pieces/?{query}")
    assert resp.status == 400, resp
    assert "error" in resp.body


def test_trailing_slash_is_optional(api, catalog):
    with_slash = api.get("/pieces/")
    without = api.get("/pieces")
    assert with_slash.status == without.status == 200
    assert with_slash.body == without.body
