"""Who may call what: public reads, admin-gated writes, and the review shell.

The "every other route is gated" test walks the live ``app.url_map``, so a new
route that forgets ``require_admin`` fails here without anyone editing this file.
"""

from __future__ import annotations

import pytest

from app import app as _app  # conftest has already pinned the test environment
from tests.backend.support.entities import ENTITIES, Parents

PUBLIC_ENTITIES = [e for e in ENTITIES if e.public_read]
ADMIN_ONLY_ENTITIES = [e for e in ENTITIES if not e.public_read]
# resources whose public autocomplete route exists (NamedRepo in repo.py)
AUTOCOMPLETE = ("concerts", "artists", "composers", "ragas", "talams", "pieces")


def slug(path: str) -> str:
    return path.replace("-", "_")


# Written out independently of api/__init__.py on purpose: anything not named
# here has to demand admin credentials.
PUBLIC_ENDPOINTS = (
    {"index", "static", "workflow_parse_setlist", "workflow_submit_contribution"}
    | {f"list_{slug(e.path)}" for e in PUBLIC_ENTITIES}
    | {f"autocomplete_{slug(path)}" for path in AUTOCOMPLETE}
)

# dummy values for URL arguments, so every rule can be built and called
URL_ARGS = {
    "row_id": 1,
    "draft_id": 1,
    "concert_id": 1,
    "prefix": "x",
    "filename": "review.js",
}


def guarded_routes():
    routes = []
    for rule in _app.url_map.iter_rules():
        if rule.endpoint in PUBLIC_ENDPOINTS:
            continue
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            routes.append((rule.endpoint, method))
    return sorted(routes)


def build_url(endpoint: str, method: str) -> str:
    rule = next(r for r in _app.url_map.iter_rules() if r.endpoint == endpoint)
    unknown = rule.arguments - URL_ARGS.keys()
    assert not unknown, f"{endpoint} has new URL arguments {unknown}; add them to URL_ARGS"
    values = {name: URL_ARGS[name] for name in rule.arguments}
    return _app.url_map.bind("localhost").build(endpoint, values, method=method)


GUARDED = guarded_routes()
GUARDED_IDS = [f"{method} {endpoint}" for endpoint, method in GUARDED]


@pytest.fixture
def parents(admin):
    return Parents(admin)


# ---- the guard over every route ------------------------------------------

def test_the_route_walk_covers_the_expected_surface():
    """Guards against the walk silently matching nothing."""
    endpoints = {endpoint for endpoint, _ in GUARDED}
    assert {"create_concerts", "update_pieces", "delete_artists", "list_ingest_drafts"} <= endpoints
    assert {
        "workflow_approve_concert_draft",
        "workflow_resolve_ingest_draft",
        "workflow_replace_concert_lineup",
        "review.review_index",
        "review.static",
    } <= endpoints
    assert len(GUARDED) >= 13 * 3  # create/update/delete for each resource


@pytest.mark.parametrize("endpoint,method", GUARDED, ids=GUARDED_IDS)
def test_every_non_public_route_rejects_anonymous_callers(api, endpoint, method):
    resp = api.request(method, build_url(endpoint, method), json={})
    assert resp.status == 401, resp
    assert resp.headers["WWW-Authenticate"] == 'Basic realm="Review"'


@pytest.mark.parametrize("endpoint,method", GUARDED, ids=GUARDED_IDS)
def test_every_non_public_route_accepts_admin_credentials(admin, endpoint, method):
    resp = admin.request(method, build_url(endpoint, method), json={})
    assert resp.status not in (401, 503), resp


# ---- reads ----------------------------------------------------------------

@pytest.mark.parametrize("entity", PUBLIC_ENTITIES, ids=lambda e: e.path)
def test_public_resources_are_readable_anonymously(api, entity):
    assert api.get(f"/{entity.path}/").status == 200


@pytest.mark.parametrize("path", AUTOCOMPLETE)
def test_autocomplete_is_anonymous(api, path):
    assert api.get(f"/{path}/autocomplete/ka").status == 200


@pytest.mark.parametrize("entity", ADMIN_ONLY_ENTITIES, ids=lambda e: e.path)
def test_draft_and_alias_lists_are_admin_only(api, admin, entity):
    collection = f"/{entity.path}/"
    assert api.get(collection).status == 401
    assert api.get(collection, auth=("test-admin", "wrong")).status == 401
    assert admin.get(collection).status == 200


# ---- writes ---------------------------------------------------------------

@pytest.mark.parametrize("entity", ENTITIES, ids=lambda e: e.path)
def test_anonymous_and_wrong_credentials_cannot_write(entity, api, admin, parents):
    collection = f"/{entity.path}/"
    payload = entity.payload(parents)
    bad_creds = [None, ("test-admin", "wrong"), ("someone-else", "test-admin-password")]

    for auth in bad_creds:
        assert api.post(collection, json=payload, auth=auth).status == 401
    assert admin.list_rows(entity.path) == []

    row = admin.post(collection, json=payload).body
    member = f"{collection}{row['id']}"
    for auth in bad_creds:
        assert api.put(member, json=entity.update, auth=auth).status == 401
        assert api.delete(member, auth=auth).status == 401
    assert admin.list_rows(entity.path, {"id": row["id"]}) == [row]


@pytest.mark.parametrize(
    "label,auth,headers",
    [
        ("wrong password", ("test-admin", "nope"), None),
        ("wrong user", ("nobody", "test-admin-password"), None),
        ("empty password", ("test-admin", ""), None),
        ("swapped", ("test-admin-password", "test-admin"), None),
        ("not basic auth", None, {"Authorization": "Bearer abc"}),
        ("garbled header", None, {"Authorization": "Basic !!!not-base64!!!"}),
    ],
)
def test_bad_credential_shapes_are_401(api, label, auth, headers):
    resp = api.get("/piece-aliases/", auth=auth, headers=headers)
    assert resp.status == 401, label


def test_admin_not_configured_is_503_but_public_reads_still_work(
    monkeypatch, api, admin, catalog
):
    monkeypatch.delenv("ADMIN_PASSWORD")
    assert admin.get("/piece-aliases/").status == 503
    assert admin.post("/concerts/", json={"youtube_id": "NOCONFIG001"}).status == 503
    assert admin.get("/review/").status == 503
    assert api.get("/concerts/").status == 200

    monkeypatch.setenv("ADMIN_PASSWORD", "")
    assert admin.get("/piece-aliases/").status == 503  # empty counts as unset


# ---- the pages ------------------------------------------------------------

@pytest.mark.parametrize(
    "path", ["/review/", "/review/static/review.js", "/review/static/review.css"]
)
def test_review_shell_needs_admin(api, admin, path):
    assert api.get(path).status == 401
    resp = admin.get(path)
    assert resp.status == 200, resp


def test_public_workflows_do_not_ask_for_credentials(api):
    # they reach input validation (400) instead of the auth wall (401)
    assert api.workflow("parse-setlist", {}).status == 400
    assert api.workflow("submit-contribution", {}).status == 400
