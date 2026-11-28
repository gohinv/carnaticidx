"""What a visitor to the public site does, replayed call-for-call.

Each test drives a screen of client/*.js through support/ui_flows.py against a
seeded catalog and checks the result a user would see. The invariant under all
of them: every id one response hands out resolves in the next request.

Catalog (support/seed.py): two concerts from ingest/cleaned_data.txt, both
headlined by KV Narayanaswamy: c1 (1980, Krishna Gana Sabha, 16 items) and c2
(1971, Madras Music Academy, 15 items).
"""

from __future__ import annotations

import re

from tests.backend.support.seed import C1_SETLIST, C2_SETLIST
from tests.backend.support.ui_flows import (
    concert_detail,
    concerts_tab_search,
    pieces_tab_search,
)


def rendition_summary(result, catalog):
    key_by_id = {c["id"]: key for key, c in catalog.concerts.items()}
    name_by_id = {p["id"]: p["name"] for p in result.pieces}
    return sorted(
        (name_by_id[i["piece_id"]], key_by_id[i["concert_id"]], i["sequence_number"])
        for i in result.renditions
    )


# ---- Pieces tab -----------------------------------------------------------

def test_pieces_tab_by_raga(api, catalog):
    todi = api.autocomplete("ragas", "todi")[0]
    result = pieces_tab_search(api, raga_id=todi["id"])

    assert sorted(p["name"] for p in result.pieces) == ["Amba Nannu Brovave", "Taye Yashode"]
    assert rendition_summary(result, catalog) == [
        ("Amba Nannu Brovave", "c2", 4),
        ("Taye Yashode", "c1", 9),
    ]
    # every concert behind a rendition resolves, with its whole setlist and a lineup
    assert set(result.concerts) == {c["id"] for c in catalog.concerts.values()}
    assert {len(items) for items in result.concert_items.values()} == {16, 15}
    for concert_id in result.concerts:
        seqs = [i["sequence_number"] for i in result.concert_items[concert_id]]
        assert seqs == sorted(seqs)
        lineup = result.lineups[concert_id]
        assert lineup[0]["name"] == "KV Narayanaswamy" and lineup[0]["role"] == "main artist"
        assert len(lineup) == 3


def test_pieces_tab_by_composer(api, catalog):
    sivan = api.autocomplete("composers", "papanasam")[0]
    result = pieces_tab_search(api, composer_id=sivan["id"])

    assert rendition_summary(result, catalog) == [
        ("Ini Oru Kanam", "c1", 8),
        ("Kapali", "c2", 5),
        ("Karunanidhiye Taye", "c2", 6),
    ]


def test_pieces_tab_by_piece_name(api, catalog):
    (closing,) = api.autocomplete("pieces", "ni nama rupa")
    result = pieces_tab_search(api, piece=closing)

    assert rendition_summary(result, catalog) == [
        ("Ni Nama Rupamulaku", "c1", 16),
        ("Ni Nama Rupamulaku", "c2", 16),
    ]
    # piece metadata is resolved through the lookup tables, not stored on the piece
    meta = result.lookups.piece_meta(closing)
    assert meta == {"raga": "Saurashtra", "talam": "Adi", "composer": "Tyagaraja"}


def test_pieces_tab_narrowed_to_an_artist(api, catalog):
    khamas = catalog.ragas["Khamas"]["id"]  # Sujana Jivana in c1, Marubari Talalenura in c2

    raghu = catalog.artists["Palghat Raghu"]["id"]  # mridangam in c1 only
    narrowed = pieces_tab_search(api, raga_id=khamas, artist_id=raghu)
    assert rendition_summary(narrowed, catalog) == [("Sujana Jivana", "c1", 4)]

    kvn = catalog.artists["KV Narayanaswamy"]["id"]  # headlines both
    both = pieces_tab_search(api, raga_id=khamas, artist_id=kvn)
    assert len(both.renditions) == 2


def test_pieces_tab_reports_no_renditions(api, catalog, seed):
    # a raga with no pieces, a piece never performed, an artist with no concerts
    lonely_raga = seed.add("ragas", name="Lonely")
    assert pieces_tab_search(api, raga_id=lonely_raga["id"]) is None

    unperformed = seed.add("pieces", name="Never performed")
    assert pieces_tab_search(api, piece=unperformed) is None

    no_concerts = seed.add("artists", name="Unbooked")
    assert pieces_tab_search(api, raga_id=catalog.ragas["Todi"]["id"],
                             artist_id=no_concerts["id"]) is None


def test_piece_autocomplete_row_matches_the_listing(api, catalog):
    (hit,) = api.autocomplete("pieces", "sujana jivana")
    assert api.list_rows("pieces", {"id": hit["id"]}) == [hit]


# ---- Concerts tab ---------------------------------------------------------

def test_concerts_tab_lists_the_concerts_an_artist_headlined(api, catalog):
    (artist,) = api.autocomplete("artists", "narayanaswamy")
    concerts = concerts_tab_search(api, artist)
    # oldest first
    assert [c["id"] for c in concerts] == [
        catalog.concerts["c2"]["id"], catalog.concerts["c1"]["id"],
    ]
    assert [c["year"] for c in concerts] == [1971, 1980]


def test_concerts_tab_ignores_accompanist_credits(api, catalog):
    (violinist,) = api.autocomplete("artists", "chandrasekaran")
    assert concerts_tab_search(api, violinist) == []  # accompanied, never headlined


# ---- Concert detail -------------------------------------------------------

def test_concert_detail_page(api, catalog):
    c1 = catalog.concerts["c1"]
    detail = concert_detail(api, c1["id"])

    assert detail.concert == c1
    assert [i["sequence_number"] for i in detail.setlist] == [r[0] for r in C1_SETLIST]
    assert [i["timestamp_seconds"] for i in detail.setlist] == [r[1] for r in C1_SETLIST]
    assert [detail.pieces[i["piece_id"]]["name"] for i in detail.setlist] == [
        r[2] for r in C1_SETLIST
    ]
    assert [(a["name"], a["role"]) for a in detail.lineup] == [
        ("KV Narayanaswamy", "main artist"),
        ("M Chandrasekaran", "accompanist"),
        ("Palghat Raghu", "accompanist"),
    ]

    # raga / talam / composer shown for each piece come from the lookup tables
    metas = {detail.pieces[i["piece_id"]]["name"]: detail.lookups.piece_meta(detail.pieces[i["piece_id"]])
             for i in detail.setlist}
    assert metas["Taye Yashode"] == {
        "raga": "Todi", "talam": "Adi", "composer": "Oothukadu Venkata Kavi",
    }
    assert metas["RTP (Shanmukhapriya)"]["composer"] is None


def test_the_other_concert_has_its_own_lineup_and_the_gap_in_numbering(api, catalog):
    detail = concert_detail(api, catalog.concerts["c2"]["id"])
    assert [i["sequence_number"] for i in detail.setlist] == [r[0] for r in C2_SETLIST]
    assert 8 not in [i["sequence_number"] for i in detail.setlist]  # absent in the source
    assert [a["name"] for a in detail.lineup] == [
        "KV Narayanaswamy", "Coimbatore B Dakshinamurthy", "Thanjavur Upendran",
    ]


def test_concert_detail_for_an_unknown_concert(api, catalog):
    assert concert_detail(api, 999_999) is None


def test_concert_without_a_setlist_still_renders(api, seed):
    bare = seed.add("concerts", youtube_id="BARECONCERT", title="Just a title")
    detail = concert_detail(api, bare["id"])
    assert detail.setlist == [] and detail.pieces == {} and detail.lineup == []


# ---- the page itself ------------------------------------------------------

def test_index_page_renders_with_turnstile_settings(api):
    resp = api.get("/")
    assert resp.status == 200
    assert resp.headers["Content-Type"].startswith("text/html")
    assert '<meta name="turnstile-site-key" content="test-site-key">' in resp.text
    assert 'name="turnstile-disabled"' in resp.text
    assert re.search(r'name="turnstile-disabled"\s+content="true"', resp.text)


def test_every_local_asset_the_index_page_references_is_served(api):
    html = api.get("/").text
    assets = set(re.findall(r'(?:src|href)="(/[^"/][^"]*)"', html))
    assert {"/common.js", "/pieces.js", "/concerts.js", "/contribute.js",
            "/concert-detail.js", "/app.js", "/styles.css"} <= assets
    for path in sorted(assets):
        assert api.get(path).status == 200, path
