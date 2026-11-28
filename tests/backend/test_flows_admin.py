"""The admin review page (app/static/review.js), beyond approving contributions.

Covers the "Drafts" tab (resolving auto-ingested lines), the "Setlists" tab
(editing a concert and replacing its lineup) and the "Pieces" tab (assigning
missing metadata). Contribution approval lives in test_flows_contribution.py.
"""

from __future__ import annotations

import pytest

from tests.backend.support.apiclient import Api


# ---- helpers copied from review.js ----------------------------------------

def resolve_named_id(admin: Api, entity: str, name: str):
    """review.js resolveNamedId: create by name, or reuse the row that blocks it."""
    if not name:
        return None
    created = admin.post(f"/{entity}/", json={"name": name})
    if created.status == 201:
        return created.body["id"]
    assert created.status == 409, created
    rows = admin.list_rows(entity, {"name": name}, limit=50)
    return next(row["id"] for row in rows if row["name"] == name)


def lineup_row(artist=None, *, name=None, instrument=None, role="main artist"):
    return {
        "artist_id": artist["id"] if artist else None,
        "artist_name": name or (artist["name"] if artist else ""),
        "instrument": instrument,
        "role": role,
    }


# ---- Drafts tab: resolve auto-ingested lines -------------------------------

@pytest.fixture
def ingest(seed, catalog):
    """Lines the ingest script could not settle, copied from ingest/cleaned_data.txt.

    - c1 (fTvhN0ddPF0, in the catalog): the 1980 source spells item 2 "tuLasI daLamulacE".
    - the 1972 video zmXl23AhnjA has a concert row but no setlist yet.
    """
    c1_youtube = catalog.concerts["c1"]["youtube_id"]
    concert_1972 = seed.add("concerts", youtube_id="zmXl23AhnjA", year=1972,
                            title="KV Narayanaswamy - Live Concert, 1972")
    base = {"status": "needs_review", "confidence": 0.5}
    drafts = seed.add_many("ingest-drafts", [
        {**base, "youtube_id": c1_youtube, "sequence_number": 2, "timestamp_seconds": 341,
         "raw_line": "00:05:41 02-tuLasI daLamulacE-mAyAmALavagauLa-rUpakam-tyAgarAja",
         "parsed_piece": "tuLasI daLamulacE", "parsed_raga": "Mayamalavagowla",
         "parsed_composer": "Tyagaraja", "parsed_talam": "Rupakam", "parsed_kind": "krithi"},
        {**base, "youtube_id": "zmXl23AhnjA", "sequence_number": 1, "timestamp_seconds": 0,
         "raw_line": "1. Eranapai - Thodi - Adi talam - 0:00",
         "parsed_piece": "Eranapai", "parsed_raga": "Todi", "parsed_talam": "Adi",
         "parsed_kind": "krithi"},
        {**base, "youtube_id": "zmXl23AhnjA", "sequence_number": 3, "timestamp_seconds": 567,
         "raw_line": "3. Evarani - Devamrutavarshini - Adi talam - 9:27",
         "parsed_piece": "Evarani", "parsed_raga": "Devamrutavarshini", "parsed_talam": "Adi",
         "parsed_kind": "krithi"},
        {**base, "youtube_id": "zmXl23AhnjA", "sequence_number": 20, "timestamp_seconds": 14497,
         "raw_line": "20. Ni nama rupamulaku - 4:01:37", "parsed_piece": "Ni nama rupamulaku"},
    ])
    return {
        "youtube_id": c1_youtube,
        "concert_1972": concert_1972,
        "misspelled": drafts[0],
        "new": drafts[1],
        "new_raga": drafts[2],
        "bare": drafts[3],
    }


def review_queue(admin):
    return admin.list_rows("ingest-drafts", {"status": "needs_review"},
                           order_by="youtube_id", limit=200)


def resolve_body(draft):
    """What the Drafts tab posts: the fields as the reviewer left them."""
    return {
        "piece_name": draft["parsed_piece"],
        "raga": draft["parsed_raga"],
        "composer": draft["parsed_composer"],
        "talam": draft["parsed_talam"],
        "kind": draft["parsed_kind"],
    }


def test_resolve_matches_a_misspelled_piece_and_remembers_the_spelling(admin, catalog, ingest):
    draft = ingest["misspelled"]
    assert {d["id"] for d in review_queue(admin)} == {
        ingest[k]["id"] for k in ("misspelled", "new", "new_raga", "bare")
    }
    # the tab loads the concert and every draft for the same video
    assert len(admin.list_rows("concerts", {"youtube_id": ingest["youtube_id"]}, limit=1)) == 1
    assert len(admin.list_all("ingest-drafts", {"youtube_id": ingest["youtube_id"]},
                              order_by="sequence_number")) == 1

    before = len(admin.list_all("setlist-items"))
    resp = admin.workflow(f"resolve-ingest-draft/{draft['id']}", resolve_body(draft))
    assert resp.status == 200, resp

    tulasi = catalog.pieces["Tulasi Dalamulache"]
    assert resp.body["status"] == "resolved"
    assert resp.body["draft_id"] == draft["id"]
    assert resp.body["piece"]["id"] == tulasi["id"]  # fuzzy-matched, not duplicated
    assert len(admin.list_all("pieces")) == len(catalog.pieces)

    aliases = admin.list_all("piece-aliases", {"piece_id": tulasi["id"]})
    assert "tuLasI daLamulacE" in [a["alias"] for a in aliases]

    # the existing setlist item for that slot was updated, not duplicated
    assert len(admin.list_all("setlist-items")) == before
    (item,) = admin.list_rows("setlist-items", {"id": resp.body["setlist_item_id"]})
    assert (item["concert_id"], item["sequence_number"]) == (catalog.concerts["c1"]["id"], 2)
    assert item["timestamp_seconds"] == 341

    (closed,) = admin.list_rows("ingest-drafts", {"id": draft["id"]})
    assert closed["status"] == "resolved"
    assert closed["resolved_setlist_item_id"] == item["id"]
    assert draft["id"] not in [d["id"] for d in review_queue(admin)]


def test_resolve_creates_a_new_piece_and_a_new_setlist_slot(admin, catalog, ingest):
    draft = ingest["new"]
    resp = admin.workflow(f"resolve-ingest-draft/{draft['id']}", resolve_body(draft))
    assert resp.status == 200, resp

    piece = resp.body["piece"]
    assert piece["name"] == "Eranapai" and piece["kind"] == "krithi"
    # Todi and Adi already exist, so they were reused
    assert (piece["raga_id"], piece["talam_id"], piece["composer_id"]) == (
        catalog.ragas["Todi"]["id"], catalog.talams["Adi"]["id"], None,
    )
    assert sorted(r["name"] for r in admin.list_all("ragas")) == sorted(catalog.ragas)

    # the 1972 concert had no slot 1, so a new setlist item was added at the draft's timestamp
    (item,) = admin.list_rows("setlist-items", {"id": resp.body["setlist_item_id"]})
    assert (item["concert_id"], item["sequence_number"], item["piece_id"], item["timestamp_seconds"]) == (
        ingest["concert_1972"]["id"], 1, piece["id"], 0,
    )
    assert len(admin.list_all("setlist-items", {"concert_id": ingest["concert_1972"]["id"]})) == 1


def test_resolve_creates_the_raga_it_has_not_seen(admin, catalog, ingest):
    draft = ingest["new_raga"]
    resp = admin.workflow(f"resolve-ingest-draft/{draft['id']}", resolve_body(draft))
    assert resp.status == 200, resp
    assert sorted(r["name"] for r in admin.list_all("ragas")) == sorted(
        [*catalog.ragas, "Devamrutavarshini"]
    )
    (raga,) = admin.list_rows("ragas", {"name": "Devamrutavarshini"})
    assert resp.body["piece"]["raga_id"] == raga["id"]


def test_resolve_with_an_explicit_piece_links_it_without_a_new_alias(admin, catalog, ingest):
    draft = ingest["bare"]  # "20. Ni nama rupamulaku" carries no raga, talam or composer
    chosen = catalog.pieces["Ni Nama Rupamulaku"]
    aliases_before = admin.list_all("piece-aliases", {"piece_id": chosen["id"]})

    resp = admin.workflow(f"resolve-ingest-draft/{draft['id']}", {"piece_id": chosen["id"]})
    assert resp.status == 200, resp
    assert resp.body["piece"]["id"] == chosen["id"]
    (item,) = admin.list_rows("setlist-items", {"id": resp.body["setlist_item_id"]})
    assert item["piece_id"] == chosen["id"]
    assert item["sequence_number"] == 20 and item["timestamp_seconds"] == 14497
    assert admin.list_all("piece-aliases", {"piece_id": chosen["id"]}) == aliases_before


def test_a_draft_can_be_skipped_instead(admin, ingest):
    draft = ingest["bare"]
    assert admin.put(f"/ingest-drafts/{draft['id']}", json={"status": "skipped"}).status == 200
    assert draft["id"] not in [d["id"] for d in review_queue(admin)]

    again = admin.workflow(f"resolve-ingest-draft/{draft['id']}", {"piece_name": "Late"})
    assert again.status == 400
    assert "skipped" in again.body["error"]


def test_a_resolved_draft_cannot_be_resolved_again(admin, ingest):
    draft = ingest["new"]
    path = f"resolve-ingest-draft/{draft['id']}"
    assert admin.workflow(path, resolve_body(draft)).status == 200
    again = admin.workflow(path, resolve_body(draft))
    assert again.status == 400
    assert "resolved" in again.body["error"]


def test_resolve_error_cases(admin, seed, ingest):
    assert admin.workflow("resolve-ingest-draft/999999", {}).status == 404

    orphan = seed.add("ingest-drafts", youtube_id="NOCONCERT01", sequence_number=1,
                      raw_line="0:00 x", parsed_piece="x", status="needs_review")
    gone = admin.workflow(f"resolve-ingest-draft/{orphan['id']}", {})
    assert gone.status == 404 and "Concert not found" in gone.body["error"]

    # nothing to resolve to: no piece_id in the body and no parsed piece on the draft
    nameless = seed.add("ingest-drafts", youtube_id=ingest["youtube_id"], sequence_number=7,
                        raw_line="?", parsed_piece=None, status="needs_review")
    unnamed = admin.workflow(f"resolve-ingest-draft/{nameless['id']}", {})
    assert unnamed.status == 400 and "piece_id or piece_name" in unnamed.body["error"]

    bad_piece = admin.workflow(f"resolve-ingest-draft/{ingest['new']['id']}", {"piece_id": 999_999})
    assert bad_piece.status == 400 and "piece_id not found" in bad_piece.body["error"]

    assert admin.workflow(f"resolve-ingest-draft/{ingest['new']['id']}", [1]).status == 400
    # none of the failures above consumed the draft
    (still,) = admin.list_rows("ingest-drafts", {"id": ingest["new"]["id"]})
    assert still["status"] == "needs_review"


def test_a_failed_resolution_leaves_nothing_behind(admin, seed, catalog, ingest):
    draft = seed.add(
        "ingest-drafts", youtube_id="zmXl23AhnjA", sequence_number=None,  # no slot to fill
        raw_line="3. Evarani - Devamrutavarshini - Adi talam - 9:27",
        parsed_piece="Evarani", parsed_raga="Devamrutavarshini", status="needs_review",
    )
    resp = admin.workflow(f"resolve-ingest-draft/{draft['id']}", {})
    assert resp.status == 400 and "sequence_number" in resp.body["error"]

    # the raga and piece it started to create were rolled back
    assert "Devamrutavarshini" not in [r["name"] for r in admin.list_all("ragas")]
    assert "Evarani" not in [p["name"] for p in admin.list_all("pieces")]
    (still,) = admin.list_rows("ingest-drafts", {"id": draft["id"]})
    assert still["status"] == "needs_review"


# ---- Setlists tab: edit a concert and replace its lineup -------------------

def load_setlist_tab(admin, concert_id):
    """The two reads review.js makes when a concert is opened."""
    setlist = admin.list_all("setlist-items", {"concert_id": concert_id}, order_by="sequence_number")
    lineup = admin.list_all("concert-artists", {"concert_id": concert_id})
    return setlist, lineup


def test_replace_lineup_swaps_the_whole_lineup(admin, catalog):
    c1, c2 = catalog.concerts["c1"]["id"], catalog.concerts["c2"]["id"]
    setlist, old = load_setlist_tab(admin, c1)
    assert len(old) == 3 and len(setlist) == 16

    resp = admin.workflow(f"replace-concert-lineup/{c1}", {"artists": [
        lineup_row(catalog.artists["KV Narayanaswamy"], instrument="Vocal"),
        lineup_row(name="Lalgudi G Jayaraman", instrument="Violin", role="accompanist"),
        lineup_row(catalog.artists["Palghat Raghu"], instrument="Mridangam", role="accompanist"),
    ]})
    assert resp.status == 200, resp
    assert [r["concert_id"] for r in resp.body] == [c1, c1, c1]

    _, new = load_setlist_tab(admin, c1)
    assert sorted(r["id"] for r in new) == sorted(r["id"] for r in resp.body)
    artists = {a["id"]: a["name"] for a in admin.get_many("artists", [r["artist_id"] for r in new])}
    assert sorted(artists.values()) == [
        "KV Narayanaswamy", "Lalgudi G Jayaraman", "Palghat Raghu",
    ]

    # M Chandrasekaran left this concert but still exists as an artist
    assert catalog.artists["M Chandrasekaran"]["id"] in [a["id"] for a in admin.list_all("artists")]
    # the other concert's lineup was not touched
    c2_lineup = admin.list_all("concert-artists", {"concert_id": c2})
    assert sorted(r["id"] for r in c2_lineup) == sorted(
        r["id"] for r in catalog.concert_artists if r["concert_id"] == c2
    )
    assert load_setlist_tab(admin, c1)[0] == setlist  # setlist untouched


def test_replace_lineup_defaults_to_main_artist_and_reuses_names(admin, catalog):
    c1 = catalog.concerts["c1"]["id"]
    resp = admin.workflow(f"replace-concert-lineup/{c1}", {"artists": [
        {"artist_name": "kv narayanaswamy"},  # no role, no id, different casing
    ]})
    assert resp.status == 200, resp
    (row,) = resp.body
    assert row["role"] == "main artist" and row["instrument"] is None
    assert row["artist_id"] == catalog.artists["KV Narayanaswamy"]["id"]
    assert len(admin.list_all("artists")) == len(catalog.artists)  # no duplicate was created


@pytest.mark.parametrize(
    "artists,fragment",
    [
        ([], "at least one artist"),
        ("not a list", "must be an array"),
        (None, "must be an array"),
        (["x"], "invalid object"),
        ([{"artist_name": "Palghat Raghu", "role": "accompanist"}], "at least one main artist"),
        ([{"artist_name": "Palghat Raghu", "role": "conductor"}], "role must be"),
        ([{"artist_id": "abc", "role": "main artist"}], "artist_id must be an integer"),
        ([{"artist_name": "", "role": "main artist"}], "name is required"),
        ([{"artist_id": 999_999, "role": "main artist"}], "does not exist"),
        (
            [
                {"artist_name": "Trichy Sankaran", "instrument": "Mridangam", "role": "main artist"},
                {"artist_name": "trichy sankaran", "instrument": "Mridangam", "role": "main artist"},
            ],
            "duplicate lineup entry",
        ),
    ],
    ids=["empty", "string", "missing", "not-objects", "no-main-artist", "bad-role",
         "bad-id", "no-name", "unknown-id", "duplicate"],
)
def test_invalid_lineups_are_400_and_change_nothing(admin, catalog, artists, fragment):
    c1 = catalog.concerts["c1"]["id"]
    _, before = load_setlist_tab(admin, c1)
    artist_names = sorted(a["name"] for a in admin.list_all("artists"))

    resp = admin.workflow(f"replace-concert-lineup/{c1}", {"artists": artists})
    assert resp.status == 400, resp
    assert fragment in resp.body["error"]

    assert load_setlist_tab(admin, c1)[1] == before
    assert sorted(a["name"] for a in admin.list_all("artists")) == artist_names


def test_replace_lineup_error_responses(admin, catalog):
    assert admin.workflow("replace-concert-lineup/999999", {"artists": []}).status == 404
    c1 = catalog.concerts["c1"]["id"]
    assert admin.workflow(f"replace-concert-lineup/{c1}", [1]).status == 400
    assert admin.workflow(f"replace-concert-lineup/{c1}", data="x", content_type="text/plain").status == 400


def test_save_concert_edits_then_lineup_like_the_setlists_tab(admin, api, catalog):
    c1 = catalog.concerts["c1"]
    saved = admin.put(f"/concerts/{c1['id']}", json={
        "title": "KV Narayanaswamy - August 1980 concert at Krishna Gana Sabha",
        "year": 1980,
        "venue": None,
        "duration_seconds": 10_000,
        "youtube_id": c1["youtube_id"],  # sent unchanged, as the UI does
    })
    assert saved.status == 200, saved
    assert saved.body["venue"] is None and saved.body["duration_seconds"] == 10_000
    assert api.list_rows("concerts", {"id": c1["id"]}) == [saved.body]  # visible publicly

    clash = admin.put(f"/concerts/{c1['id']}", json={"youtube_id": catalog.concerts["c2"]["youtube_id"]})
    assert clash.status == 409
    assert api.list_rows("concerts", {"id": c1["id"]}) == [saved.body]


def test_edit_a_setlist_item(admin, catalog):
    c1 = catalog.concerts["c1"]["id"]
    items = admin.list_all("setlist-items", {"concert_id": c1}, order_by="sequence_number")
    first, second = items[0], items[1]
    kolu = catalog.pieces["Sujana Jivana"]

    edited = admin.put(f"/setlist-items/{first['id']}", json={
        "piece_id": kolu["id"], "sequence_number": 1, "timestamp_seconds": 15,
    })
    assert edited.status == 200
    assert (edited.body["piece_id"], edited.body["timestamp_seconds"]) == (kolu["id"], 15)

    unlinked = admin.put(f"/setlist-items/{second['id']}", json={
        "piece_id": None, "sequence_number": 2, "timestamp_seconds": 600,
    })
    assert unlinked.status == 200 and unlinked.body["piece_id"] is None

    collision = admin.put(f"/setlist-items/{second['id']}", json={"sequence_number": 1})
    assert collision.status == 409  # slot 1 is taken
    reread = admin.list_all("setlist-items", {"concert_id": c1}, order_by="sequence_number")
    assert [i["sequence_number"] for i in reread] == list(range(1, 17))


# ---- Pieces tab: fill in missing metadata ----------------------------------

def test_assign_missing_metadata_to_a_piece(admin, api, seed, catalog):
    # real incomplete line from the 1972 source: "17. Meypporul Kandu - Misra Chapu talam"
    bare = seed.add("pieces", name="Meypporul Kandu", talam_id=catalog.talams["Misra Chapu"]["id"])
    for column in ("raga_id", "composer_id"):
        assert bare["id"] in [p["id"] for p in admin.list_all("pieces", {column: None})]
    assert bare["id"] not in [p["id"] for p in admin.list_all("pieces", {"talam_id": None})]

    # the reviewer picks a raga the catalog lacks and a composer it has
    raga_id = resolve_named_id(admin, "ragas", "Poornachandrika")
    composer_id = resolve_named_id(admin, "composers", "Papanasam Sivan")
    assert composer_id == catalog.composers["Papanasam Sivan"]["id"]  # the 409 path found the existing row

    saved = admin.put(f"/pieces/{bare['id']}", json={
        "name": "Meypporul Kandu",
        "raga_id": raga_id, "composer_id": composer_id, "talam_id": bare["talam_id"],
    })
    assert saved.status == 200, saved
    for column in ("raga_id", "composer_id"):
        assert bare["id"] not in [p["id"] for p in admin.list_all("pieces", {column: None})]

    # asking again for the same name reuses the row instead of piling up duplicates
    assert resolve_named_id(admin, "ragas", "Poornachandrika") == raga_id
    assert len([r for r in api.list_all("ragas") if r["name"] == "Poornachandrika"]) == 1

    # the piece detail pane's two reads
    closing = catalog.pieces["Ni Nama Rupamulaku"]["id"]
    assert len(admin.list_all("piece-aliases", {"piece_id": closing})) == 1
    assert len(admin.list_all("setlist-items", {"piece_id": closing})) == 2  # closes both concerts


# ---- the page itself -------------------------------------------------------

def test_review_page_and_its_assets_load(admin):
    page = admin.get("/review/")
    assert page.status == 200
    assert "/review/static/review.js" in page.text
    assert "/review/static/review.css" in page.text

    script = admin.get("/review/static/review.js")
    assert script.status == 200 and "javascript" in script.headers["Content-Type"]
    style = admin.get("/review/static/review.css")
    assert style.status == 200 and "css" in style.headers["Content-Type"]
