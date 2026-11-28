"""A contributor submits a concert, an admin reviews it, the public sees it.

Replays client/contribute.js (parse-setlist -> submit-contribution) and the
"Contributions" tab of app/static/review.js (list drafts -> edit -> approve or
reject). The seeded catalog (support/seed.py) provides the existing ragas,
composers, talams, pieces and artists the contribution should link to or reuse.
"""

from __future__ import annotations

import copy

import pytest
import requests

from tests.backend.support.ui_flows import concert_detail

# test description from ingest/cleaned_data.txt
DESCRIPTION = """1. Eranapai - Thodi - Adi talam - 0:00
2. Siddhi Vinayakam - Shanmukhapriya - Rupaka talam - 4:20
3. Evarani - Devamrutavarshini - Adi talam - 9:27
11. Ini Oru Kanam - Sriranjani - Rupaka talam - 1:52:30
18. Krishna Nee Begane - Yamunakalyani - Misra Chapu talam - 3:55:35
20. Ni nama rupamulaku - 4:01:37
"""

NEW_YOUTUBE_ID = "zmXl23AhnjA"


def item(**changes):
    row = {
        "sequence_number": 1,
        "timestamp_seconds": 0,
        "piece_id": None,
        "piece_name": "Eranapai",
        "raga_id": None,
        "raga_name": None,
        "talam_id": None,
        "talam_name": None,
        "composer_id": None,
        "composer_name": None,
        "kind": None,
    }
    row.update(changes)
    return row


def artist(**changes):
    row = {
        "artist_id": None,
        "artist_name": "KV Narayanaswamy",
        "instrument": "Vocal",
        "role": "main artist",
    }
    row.update(changes)
    return row


def payload(**changes):
    """The body client/contribute.js posts (buildContributePayload)."""
    body = {
        "youtube_id": NEW_YOUTUBE_ID,
        "title": "KV Narayanaswamy - Live Concert, 1972",
        "year": 1972,
        "venue": None,
        "duration_seconds": None,
        "artists": [artist()],
        "setlist": [item()],
        "website": "",
        "cf-turnstile-response": "",
    }
    body.update(changes)
    return body


def submit_ok(api, body=None):
    resp = api.workflow("submit-contribution", body if body is not None else payload())
    assert resp.status == 201, resp
    return resp.body["id"]


def names(api, entity):
    return sorted(row["name"] for row in api.list_all(entity))


# ---- the main path --------------------------------------------------------

def test_contribute_review_and_publish(api, admin, catalog):
    # 1. the contributor pastes a YouTube description and the site parses it
    parsed = api.workflow("parse-setlist", {"description": DESCRIPTION})
    assert parsed.status == 200, parsed
    setlist = parsed.body["setlist"]
    assert [i["sequence_number"] for i in setlist] == [1, 2, 3, 4, 5, 6]
    assert [i["timestamp_seconds"] for i in setlist] == [0, 260, 567, 6750, 14135, 14497]

    eranapai, siddhi, evarani, ini_oru, krishna, nama = setlist
    todi, adi = catalog.ragas["Todi"]["id"], catalog.talams["Adi"]["id"]
    # ragas and talams already in the catalog come back linked ("Thodi" is Todi) ...
    assert (eranapai["piece_id"], eranapai["raga_id"], eranapai["talam_id"]) == (None, todi, adi)
    assert siddhi["raga_id"] == catalog.ragas["Shanmukhapriya"]["id"]
    assert siddhi["talam_id"] == catalog.talams["Rupakam"]["id"]
    assert krishna["raga_id"] == catalog.ragas["Yamunakalyani"]["id"]
    assert krishna["talam_id"] == catalog.talams["Misra Chapu"]["id"]
    # ... a raga the catalog lacks keeps only its typed name
    assert evarani["raga_id"] is None and evarani["raga_name"] == "devamrutavarshini"
    # known pieces are linked and fill in what the line left out
    assert ini_oru["piece_id"] == catalog.pieces["Ini Oru Kanam"]["id"]
    assert ini_oru["composer_id"] == catalog.composers["Papanasam Sivan"]["id"]
    assert nama["piece_id"] == catalog.pieces["Ni Nama Rupamulaku"]["id"]
    assert nama["raga_id"] == catalog.ragas["Saurashtra"]["id"]
    assert nama["composer_id"] == catalog.composers["Tyagaraja"]["id"]
    # the catalog has "Krishna Nee Begane Baro"; the name differs, so no automatic link
    assert krishna["piece_id"] is None

    # 2. they capitalise the new raga and add the lineup (artist 1 typed without an id)
    evarani["raga_name"] = "Devamrutavarshini"
    lineup = [
        artist(artist_name="kv narayanaswamy"),
        artist(artist_name="Lalgudi G Jayaraman", instrument="Violin", role="accompanist"),
        artist(artist_name="Trichy Sankaran", instrument="Mridangam", role="accompanist"),
    ]
    draft_id = submit_ok(api, payload(artists=lineup, setlist=setlist))

    # nothing is public yet, and the drafts themselves are admin-only
    assert api.list_rows("concerts", {"youtube_id": NEW_YOUTUBE_ID}) == []
    assert api.get("/concert-drafts/").status == 401

    # 3. the reviewer opens the queue and the draft's detail
    queue = admin.list_all("concert-drafts", {"status": "submitted"}, order_by="id")
    assert [d["id"] for d in queue] == [draft_id]
    artist_drafts = admin.list_all("concert-artist-drafts", {"concert_draft_id": draft_id})
    item_drafts = admin.list_all(
        "setlist-item-drafts", {"concert_draft_id": draft_id}, order_by="sequence_number"
    )
    assert len(artist_drafts) == 3
    assert [d["sequence_number"] for d in item_drafts] == [1, 2, 3, 4, 5, 6]

    # 4. they mark one new piece as a krithi, then approve
    edit = admin.put(f"/setlist-item-drafts/{item_drafts[4]['id']}", json={"kind": "krithi"})
    assert edit.status == 200

    approved = admin.workflow(f"approve-concert-draft/{draft_id}")
    assert approved.status == 201, approved
    assert approved.body["status"] == "approved"
    assert approved.body["draft_id"] == draft_id
    concert = approved.body["concert"]
    assert concert["url"] == f"https://www.youtube.com/watch?v={NEW_YOUTUBE_ID}"

    # 5. the public site now shows it
    detail = concert_detail(api, concert["id"])
    assert (detail.concert["title"], detail.concert["year"], detail.concert["venue"]) == (
        "KV Narayanaswamy - Live Concert, 1972", 1972, None,
    )
    assert [i["timestamp_seconds"] for i in detail.setlist] == [0, 260, 567, 6750, 14135, 14497]
    assert [detail.pieces[i["piece_id"]]["name"] for i in detail.setlist] == [
        "Eranapai", "Siddhi Vinayakam", "Evarani", "Ini Oru Kanam",
        "Krishna Nee Begane", "Ni Nama Rupamulaku",
    ]
    assert detail.setlist[3]["piece_id"] == catalog.pieces["Ini Oru Kanam"]["id"]  # linked, not copied
    assert detail.setlist[5]["piece_id"] == catalog.pieces["Ni Nama Rupamulaku"]["id"]
    assert [(a["name"], a["role"]) for a in detail.lineup] == [
        ("KV Narayanaswamy", "main artist"),  # matched the existing artist despite the casing
        ("Lalgudi G Jayaraman", "accompanist"),
        ("Trichy Sankaran", "accompanist"),
    ]

    # new pieces were created; known ragas and talams reused, the new raga made once
    created = {i: detail.pieces[detail.setlist[i]["piece_id"]] for i in (0, 1, 2, 4)}
    assert created[0]["raga_id"] == todi and created[0]["talam_id"] == adi
    assert created[4]["kind"] == "krithi"
    assert detail.lookups.piece_meta(created[2]) == {
        "raga": "Devamrutavarshini", "talam": "Adi", "composer": None,
    }
    assert names(api, "ragas") == sorted([*catalog.ragas, "Devamrutavarshini"])
    assert names(api, "talams") == sorted(catalog.talams)
    assert names(api, "composers") == sorted(catalog.composers)
    assert len(api.list_all("pieces")) == len(catalog.pieces) + 4
    assert len(api.list_all("artists")) == len(catalog.artists) + 2

    # 6. the draft is closed and its rows point at what was published
    (closed,) = admin.list_rows("concert-drafts", {"id": draft_id})
    assert closed["status"] == "approved"
    assert admin.list_all("concert-drafts", {"status": "submitted"}) == []
    assert all(
        row["artist_id"]
        for row in admin.list_all("concert-artist-drafts", {"concert_draft_id": draft_id})
    )


def test_reviewer_can_link_a_draft_item_to_an_existing_piece(api, admin, catalog):
    # the 1972 "Krishna Nee Begane" is the catalog's "Krishna Nee Begane Baro"
    draft_id = submit_ok(api, payload(setlist=[
        item(piece_name="Krishna Nee Begane", raga_name="Devamrutavarshini",
             talam_name="Misra Chapu"),
    ]))
    (draft_item,) = admin.list_all("setlist-item-drafts", {"concert_draft_id": draft_id})

    piece = catalog.pieces["Krishna Nee Begane Baro"]  # the "link" action in review.js
    linked = admin.put(f"/setlist-item-drafts/{draft_item['id']}", json={
        "piece_id": piece["id"], "piece_name": piece["name"],
        "raga_id": piece["raga_id"], "talam_id": piece["talam_id"],
        "composer_id": piece["composer_id"],
        "raga_name": "Yamunakalyani", "talam_name": "Rupakam", "composer_name": "Vyasaraya",
        "kind": piece["kind"],
    })
    assert linked.status == 200

    approved = admin.workflow(f"approve-concert-draft/{draft_id}")
    assert approved.status == 201, approved
    (published,) = api.list_rows("setlist-items", {"concert_id": approved.body["concert"]["id"]})
    assert published["piece_id"] == piece["id"]
    # nothing from the discarded free-text names was created
    assert len(api.list_all("pieces")) == len(catalog.pieces)
    assert names(api, "ragas") == sorted(catalog.ragas)
    assert names(api, "talams") == sorted(catalog.talams)


# ---- reject, resubmit, double-approve, conflicts --------------------------

def test_rejected_draft_cannot_be_approved_but_can_be_resubmitted(api, admin):
    first = submit_ok(api)
    assert admin.put(f"/concert-drafts/{first}", json={"status": "rejected"}).status == 200

    approve = admin.workflow(f"approve-concert-draft/{first}")
    assert approve.status == 409
    assert "Only submitted drafts can be approved" in approve.body["error"]
    assert api.list_rows("concerts") == []

    second = submit_ok(api)  # a rejected draft does not block a corrected resubmission
    assert second != first
    assert len(admin.list_rows("concert-drafts", {"youtube_id": NEW_YOUTUBE_ID})) == 2


def test_a_draft_cannot_be_approved_twice(api, admin):
    draft_id = submit_ok(api)
    assert admin.workflow(f"approve-concert-draft/{draft_id}").status == 201
    again = admin.workflow(f"approve-concert-draft/{draft_id}")
    assert again.status == 409
    assert len(api.list_rows("concerts")) == 1


def test_duplicate_submissions_are_409(api, catalog):
    existing = api.workflow("submit-contribution", payload(youtube_id=catalog.concerts["c1"]["youtube_id"]))
    assert existing.status == 409  # already a published concert

    submit_ok(api)
    pending = api.workflow("submit-contribution", payload())
    assert pending.status == 409  # already waiting for review


def test_approval_conflicts_if_the_concert_was_added_meanwhile(api, admin, seed):
    draft_id = submit_ok(api)
    taken = seed.add("concerts", youtube_id=NEW_YOUTUBE_ID, title="Added by ingest")

    resp = admin.workflow(f"approve-concert-draft/{draft_id}")
    assert resp.status == 409
    assert resp.body["concert_id"] == taken["id"]
    (still,) = admin.list_rows("concert-drafts", {"id": draft_id})
    assert still["status"] == "submitted"


def test_approving_a_missing_draft_is_404(admin):
    assert admin.workflow("approve-concert-draft/999999").status == 404


def test_approving_a_draft_without_children_is_422(admin):
    bare = admin.post("/concert-drafts/", json={
        "youtube_id": "BAREDRAFT01", "title": "No children", "status": "submitted",
    }).body["id"]
    no_artists = admin.workflow(f"approve-concert-draft/{bare}")
    assert no_artists.status == 422 and "no artists" in no_artists.body["error"]

    admin.post("/concert-artist-drafts/", json={
        "concert_draft_id": bare, "artist_name": "Someone", "role": "main artist",
    })
    no_setlist = admin.workflow(f"approve-concert-draft/{bare}")
    assert no_setlist.status == 422 and "no setlist" in no_setlist.body["error"]


def test_approval_is_all_or_nothing(api, admin):
    """Two identical lineup rows pass validation but collide on the unique
    constraint halfway through publishing. Nothing may be left behind."""
    twin = artist(artist_name="Trichy Sankaran", instrument="Mridangam", role="accompanist")
    draft_id = submit_ok(api, payload(artists=[artist(), twin, dict(twin)]))

    resp = admin.workflow(f"approve-concert-draft/{draft_id}")
    assert resp.status == 400, resp
    for entity in ("concerts", "artists", "concert-artists", "setlist-items", "pieces"):
        assert admin.list_all(entity) == [], entity
    (draft,) = admin.list_rows("concert-drafts", {"id": draft_id})
    assert draft["status"] == "submitted"
    assert all(
        row["artist_id"] is None
        for row in admin.list_all("concert-artist-drafts", {"concert_draft_id": draft_id})
    )


# ---- submit-contribution validation ---------------------------------------

INVALID_SUBMISSIONS = [
    ("youtube id too short", {"youtube_id": "abc"}, "youtube_id"),
    ("youtube id not a string", {"youtube_id": 12345678901}, "youtube_id"),
    ("youtube id missing", {"youtube_id": None}, "youtube_id"),
    ("title blank", {"title": "   "}, "title is required"),
    ("title too long", {"title": "x" * 256}, "title must be 255"),
    ("year too early", {"year": 1899}, "year must be"),
    ("year too late", {"year": 2101}, "year must be"),
    ("year as string", {"year": "1990"}, "year must be"),
    ("year as bool", {"year": True}, "year must be"),
    ("negative duration", {"duration_seconds": -1}, "duration_seconds"),
    ("fractional duration", {"duration_seconds": 1.5}, "duration_seconds"),
    ("no artists", {"artists": []}, "at least one artist"),
    ("too many artists", {"artists": [artist()] * 51}, "no more than 50"),
    ("artist not an object", {"artists": ["x"]}, "must be an object"),
    ("artist without a name", {"artists": [artist(artist_name=" ")]}, "name is required"),
    ("no setlist", {"setlist": []}, "at least one setlist item"),
    ("too many items", {"setlist": [item(sequence_number=n) for n in range(1, 202)]}, "no more than 200"),
    ("piece without a name", {"setlist": [item(piece_name="")]}, "piece name is required"),
    ("negative timestamp", {"setlist": [item(timestamp_seconds=-5)]}, "timestamp"),
    ("timestamp as bool", {"setlist": [item(timestamp_seconds=True)]}, "timestamp"),
    ("sequence zero", {"setlist": [item(sequence_number=0)]}, "sequence"),
    (
        "duplicate sequence",
        {"setlist": [item(sequence_number=1), item(sequence_number=1, piece_name="B")]},
        "duplicate sequence",
    ),
]


@pytest.mark.parametrize(
    "changes,fragment",
    [(c, f) for _, c, f in INVALID_SUBMISSIONS],
    ids=[label for label, _, _ in INVALID_SUBMISSIONS],
)
def test_invalid_submission_is_400_and_stores_nothing(api, admin, changes, fragment):
    resp = api.workflow("submit-contribution", payload(**changes))
    assert resp.status == 400, resp
    assert fragment in resp.body["error"]
    for entity in ("concert-drafts", "concert-artist-drafts", "setlist-item-drafts"):
        assert admin.list_all(entity) == [], entity


def test_submission_body_must_be_a_json_object(api):
    assert api.workflow("submit-contribution", [1, 2]).status == 400
    assert api.workflow("submit-contribution", data="nope", content_type="text/plain").status == 400


def test_dangling_piece_id_rolls_the_whole_submission_back(api, admin):
    resp = api.workflow("submit-contribution", payload(setlist=[item(piece_id=999_999)]))
    assert resp.status == 400
    for entity in ("concert-drafts", "concert-artist-drafts", "setlist-item-drafts"):
        assert admin.list_all(entity) == [], entity


def test_honeypot_submissions_look_accepted_but_store_nothing(api, admin):
    resp = api.workflow("submit-contribution", payload(website="http://spam.example"))
    assert resp.status == 201
    assert resp.body == {"id": 0, "status": "submitted"}
    assert admin.list_all("concert-drafts") == []


# ---- captcha --------------------------------------------------------------

class FakeTurnstile:
    """Stands in for requests.post to Cloudflare."""

    def __init__(self, *, success=True, error=None, status=200):
        self.success, self.error, self.status = success, error, status
        self.calls = []

    def __call__(self, url, data=None, timeout=None, **kwargs):
        self.calls.append({"url": url, "data": data, "timeout": timeout})
        if self.error:
            raise self.error
        outer = self

        class Response:
            def raise_for_status(self):
                if outer.status >= 400:
                    raise requests.HTTPError(f"{outer.status}")

            def json(self):
                return {"success": outer.success}

        return Response()


@pytest.fixture
def captcha_on(monkeypatch):
    monkeypatch.setenv("TURNSTILE_DISABLED", "0")
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "secret-for-tests")

    def install(fake):
        monkeypatch.setattr("api.workflows.requests.post", fake)
        return fake

    return install


def test_valid_captcha_token_is_checked_with_cloudflare(api, captcha_on):
    fake = captcha_on(FakeTurnstile(success=True))
    resp = api.workflow("submit-contribution", payload(**{"cf-turnstile-response": " good-token "}))
    assert resp.status == 201, resp
    (call,) = fake.calls
    assert call["url"] == "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    assert call["data"]["secret"] == "secret-for-tests"
    assert call["data"]["response"] == "good-token"  # whitespace trimmed
    assert call["timeout"] is not None


@pytest.mark.parametrize(
    "fake",
    [
        FakeTurnstile(success=False),
        FakeTurnstile(error=requests.ConnectionError("down")),
        FakeTurnstile(error=requests.Timeout("slow")),
        FakeTurnstile(status=500),
    ],
    ids=["rejected-by-cloudflare", "connection-error", "timeout", "http-500"],
)
def test_failed_captcha_is_403_and_stores_nothing(api, admin, captcha_on, fake):
    captcha_on(fake)
    resp = api.workflow("submit-contribution", payload(**{"cf-turnstile-response": "tok"}))
    assert resp.status == 403
    assert resp.body == {"error": "Captcha verification failed"}
    assert admin.list_all("concert-drafts") == []


def test_missing_captcha_token_is_403_without_calling_cloudflare(api, captcha_on):
    fake = captcha_on(FakeTurnstile())
    resp = api.workflow("submit-contribution", payload())  # empty token
    assert resp.status == 403
    assert fake.calls == []


def test_the_captcha_bypass_is_ignored_in_production(api, captcha_on, monkeypatch):
    fake = captcha_on(FakeTurnstile(success=False))
    monkeypatch.setenv("TURNSTILE_DISABLED", "1")
    monkeypatch.setenv("FLASK_ENV", "production")
    resp = api.workflow("submit-contribution", payload(**{"cf-turnstile-response": "tok"}))
    assert resp.status == 403
    assert len(fake.calls) == 1  # it really went to Cloudflare


# ---- parse-setlist --------------------------------------------------------

def test_parse_setlist_ignores_lines_without_a_timestamp_and_numbers_the_rest(api):
    resp = api.workflow("parse-setlist", {"description": (
        "Great concert!\n1. Eranapai - Thodi - Adi talam - 0:00\nsome chatter\n2. Siddhi Vinayakam - Shanmukhapriya - Rupaka talam - 4:20\n"
    )})
    assert resp.status == 200, resp
    assert [(i["sequence_number"], i["timestamp_seconds"]) for i in resp.body["setlist"]] == [
        (1, 0), (2, 260),
    ]


def test_parse_setlist_does_not_link_a_piece_from_a_different_raga(api, catalog):
    resp = api.workflow("parse-setlist", {"description": (
        "1. Ini Oru Kanam - Thodi - Rupaka talam - 0:00\n"
    )})
    (row,) = resp.body["setlist"]
    assert row["raga_id"] == catalog.ragas["Todi"]["id"]
    assert row["piece_id"] is None  # "Ini Oru Kanam" exists, but only in Sriranjani


@pytest.mark.parametrize(
    "body,status,fragment",
    [
        ({}, 400, "must be JSON"),
        ({"description": None}, 400, "description is required"),
        ({"description": "   "}, 400, "description is required"),
        ({"description": 123}, 400, "description is required"),
        ({"description": "0:00 x\n" * 20_000}, 400, "too long"),
        ({"description": "no timestamps anywhere"}, 422, "No setlist entries"),
    ],
    ids=["empty-object", "null", "blank", "not-a-string", "too-long", "nothing-parseable"],
)
def test_parse_setlist_rejects_unusable_input(api, body, status, fragment):
    resp = api.workflow("parse-setlist", body)
    assert resp.status == status, resp
    assert fragment in resp.body["error"]


@pytest.mark.xfail(
    strict=True,
    reason="parse_setlist guards `if not data` but calls data.get() on any truthy body; "
    "a JSON array or string raises AttributeError -> 500",
)
@pytest.mark.parametrize("body", [[1], "text"], ids=["array", "string"])
def test_parse_setlist_rejects_non_object_json(api, body):
    resp = api.workflow("parse-setlist", body)
    assert resp.status == 400, resp


# ---- rate limits ----------------------------------------------------------

def test_submit_contribution_is_limited_to_five_per_hour(api):
    for _ in range(5):
        assert api.workflow("submit-contribution", {}).status == 400  # counted, though invalid
    sixth = api.workflow("submit-contribution", {})
    assert sixth.status == 429
    assert sixth.body == {"error": "Too many requests. Please try again later."}


def test_parse_setlist_is_limited_to_twenty_per_hour(api):
    for _ in range(20):
        assert api.workflow("parse-setlist", {}).status == 400
    assert api.workflow("parse-setlist", {}).status == 429


def test_the_limiter_is_reset_between_tests(api):
    # would 429 immediately if the two tests above leaked their counters
    assert api.workflow("submit-contribution", {}).status == 400
    assert api.workflow("parse-setlist", {}).status == 400
