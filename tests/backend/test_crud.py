"""POST / PUT / DELETE / list for every resource, driven by support/entities.py.

Writes always go through the admin API and reads through the same route the UI
would use (anonymous for public resources). Rows needed as foreign-key targets
are created through the API as well, so a broken route fails here and not in
the flow tests, which seed through the repo layer instead.
"""

from __future__ import annotations

import pytest

from api import _ENTITIES as APP_ENTITIES  # the app's own registry of resources
from tests.backend.support.entities import ENTITIES, NONEXISTENT_ID, Parents

by_entity = pytest.mark.parametrize("entity", ENTITIES, ids=lambda e: e.path)


@pytest.fixture
def parents(admin):
    return Parents(admin)


def create(entity, admin, parents):
    payload = entity.payload(parents)
    resp = admin.post(f"/{entity.path}/", json=payload)
    assert resp.status == 201, resp
    return payload, resp.body


def reader(entity, api, admin):
    return api if entity.public_read else admin


def test_every_resource_has_a_spec():
    """Adding a resource to api/__init__.py without extending entities.py fails here."""
    spec = {(e.path, e.public_read) for e in ENTITIES}
    registered = {(path, public) for path, _repo, public in APP_ENTITIES}
    assert spec == registered


# ---- happy path -----------------------------------------------------------

@by_entity
def test_create_returns_201_with_the_row(entity, admin, parents):
    payload, row = create(entity, admin, parents)
    assert isinstance(row["id"], int)
    for key, value in payload.items():
        assert row[key] == value, key


@by_entity
def test_created_row_is_listed(entity, api, admin, parents):
    _, row = create(entity, admin, parents)
    read = reader(entity, api, admin)
    assert read.list_rows(entity.path, {"id": row["id"]}) == [row]
    assert row in read.list_rows(entity.path)


@by_entity
def test_update_is_partial_and_ignores_id(entity, api, admin, parents):
    _, row = create(entity, admin, parents)
    resp = admin.put(
        f"/{entity.path}/{row['id']}",
        json={**entity.update, "id": NONEXISTENT_ID},
    )
    assert resp.status == 200, resp
    expected = {**row, **entity.update}
    assert resp.body == expected
    assert reader(entity, api, admin).list_rows(entity.path, {"id": row["id"]}) == [expected]


@by_entity
def test_delete_returns_the_row_then_404(entity, api, admin, parents):
    _, row = create(entity, admin, parents)
    resp = admin.delete(f"/{entity.path}/{row['id']}")
    assert resp.status == 200, resp
    assert resp.body == row
    assert reader(entity, api, admin).list_rows(entity.path, {"id": row["id"]}) == []

    again = admin.delete(f"/{entity.path}/{row['id']}")
    assert again.status == 404
    assert "error" in again.body


@by_entity
def test_update_missing_row_is_404(entity, admin):
    resp = admin.put(f"/{entity.path}/{NONEXISTENT_ID}", json=entity.update)
    assert resp.status == 404
    assert "error" in resp.body


# ---- bad requests ---------------------------------------------------------

@by_entity
def test_malformed_bodies_are_400(entity, admin, parents):
    collection = f"/{entity.path}/"
    assert admin.post(collection, json=[1, 2]).status == 400
    assert admin.post(collection, data="not json", content_type="application/json").status == 400
    assert admin.post(collection, data="{}", content_type="text/plain").status == 400

    unknown = admin.post(collection, json={"no_such_column": 1})
    assert unknown.status == 400
    assert "unknown column" in unknown.body["error"]

    _, row = create(entity, admin, parents)
    member = f"{collection}{row['id']}"
    unknown = admin.put(member, json={"no_such_column": 1})
    assert unknown.status == 400
    assert "unknown column" in unknown.body["error"]
    assert admin.put(member, json=[1, 2]).status == 400


# ---- constraint violations are 409, and the session recovers --------------
# The repo maps every IntegrityError (unique, foreign key and NOT NULL) to 409.

@pytest.mark.parametrize(
    "entity", [e for e in ENTITIES if e.duplicate_conflicts], ids=lambda e: e.path
)
def test_duplicate_create_is_409(entity, admin, parents):
    payload, _ = create(entity, admin, parents)
    dup = admin.post(f"/{entity.path}/", json=payload)
    assert dup.status == 409, dup
    assert "error" in dup.body
    # the failed insert was rolled back: still one row, and requests still work
    assert len(admin.list_rows(entity.path)) == 1


@pytest.mark.parametrize(
    "entity", [e for e in ENTITIES if e.required_field], ids=lambda e: e.path
)
def test_missing_required_column_is_409(entity, admin, parents):
    payload = entity.payload(parents)
    payload.pop(entity.required_field)
    resp = admin.post(f"/{entity.path}/", json=payload)
    assert resp.status == 409, resp
    assert admin.list_rows(entity.path) == []


FK_CASES = [(e, field) for e in ENTITIES for field in e.fk_fields]
FK_IDS = [f"{e.path}.{field}" for e, field in FK_CASES]


@pytest.mark.parametrize("entity,field", FK_CASES, ids=FK_IDS)
def test_dangling_foreign_key_on_create_is_409(entity, field, admin, parents):
    payload = entity.payload(parents)
    payload[field] = NONEXISTENT_ID
    resp = admin.post(f"/{entity.path}/", json=payload)
    assert resp.status == 409, resp
    assert admin.list_rows(entity.path) == []


@pytest.mark.parametrize("entity,field", FK_CASES, ids=FK_IDS)
def test_dangling_foreign_key_on_update_is_409(entity, field, admin, parents):
    _, row = create(entity, admin, parents)
    resp = admin.put(f"/{entity.path}/{row['id']}", json={field: NONEXISTENT_ID})
    assert resp.status == 409, resp
    assert admin.list_rows(entity.path, {"id": row["id"]}) == [row]


@pytest.mark.xfail(
    strict=True,
    reason="repo._persist only maps IntegrityError; a DataError (bad type) escapes as a 500",
)
def test_wrong_typed_value_is_a_client_error(admin):
    resp = admin.post("/concerts/", json={"youtube_id": "TYPEDERR001", "year": "not-a-year"})
    assert 400 <= resp.status < 500, resp


# ---- deleting rows that other rows point at (current behavior) ------------
# Pinned from the ORM relationship defaults: no passive_deletes, so deleting a
# parent first tries to NULL its children's foreign keys.

def test_delete_concert_with_children_is_409(admin, parents):
    concert_id = parents.id("concerts")
    link = admin.post(
        "/concert-artists/",
        json={
            "concert_id": concert_id,
            "artist_id": parents.id("artists"),
            "instrument": "Vocal",
            "role": "main artist",
        },
    )
    assert link.status == 201

    resp = admin.delete(f"/concerts/{concert_id}")
    assert resp.status == 409, resp
    assert len(admin.list_rows("concerts", {"id": concert_id})) == 1
    assert len(admin.list_rows("concert-artists", {"concert_id": concert_id})) == 1


def test_delete_artist_in_a_lineup_is_409(admin, parents):
    artist_id = parents.id("artists")
    link = admin.post(
        "/concert-artists/",
        json={
            "concert_id": parents.id("concerts"),
            "artist_id": artist_id,
            "instrument": "Vocal",
            "role": "main artist",
        },
    )
    assert link.status == 201

    resp = admin.delete(f"/artists/{artist_id}")
    assert resp.status == 409, resp
    assert len(admin.list_rows("artists", {"id": artist_id})) == 1


@pytest.mark.parametrize(
    "parent,column",
    [("ragas", "raga_id"), ("composers", "composer_id"), ("talams", "talam_id")],
)
def test_delete_catalog_row_detaches_its_pieces(parent, column, admin, parents):
    parent_id = parents.id(parent)
    piece = admin.post("/pieces/", json={"name": "Orphan-to-be", column: parent_id})
    assert piece.status == 201

    assert admin.delete(f"/{parent}/{parent_id}").status == 200
    (row,) = admin.list_rows("pieces", {"id": piece.body["id"]})
    assert row[column] is None


def test_delete_piece_detaches_setlist_items_and_removes_aliases(admin, parents):
    piece_id = parents.id("pieces")
    item = admin.post(
        "/setlist-items/",
        json={
            "concert_id": parents.id("concerts"),
            "piece_id": piece_id,
            "timestamp_seconds": 5,
            "sequence_number": 1,
        },
    )
    assert item.status == 201
    alias = admin.post("/piece-aliases/", json={"piece_id": piece_id, "alias": "Alt name"})
    assert alias.status == 201

    assert admin.delete(f"/pieces/{piece_id}").status == 200
    (row,) = admin.list_rows("setlist-items", {"id": item.body["id"]})
    assert row["piece_id"] is None
    assert admin.list_rows("piece-aliases", {"piece_id": piece_id}) == []


def test_delete_concert_draft_removes_its_children(admin, parents):
    draft_id = parents.id("concert-drafts")
    for path, body in (
        ("concert-artist-drafts", {"artist_name": "A", "role": "main artist"}),
        ("setlist-item-drafts", {"piece_name": "P", "timestamp_seconds": 0, "sequence_number": 1}),
    ):
        assert admin.post(f"/{path}/", json={"concert_draft_id": draft_id, **body}).status == 201

    assert admin.delete(f"/concert-drafts/{draft_id}").status == 200
    assert admin.list_rows("concert-artist-drafts", {"concert_draft_id": draft_id}) == []
    assert admin.list_rows("setlist-item-drafts", {"concert_draft_id": draft_id}) == []
