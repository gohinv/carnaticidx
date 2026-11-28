"""HTTP helper over Flask test client.

``list_rows`` / ``get_many`` / ``list_all`` / ``autocomplete`` / ``workflow``
mirror JS helpers in ``client/common.js``
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode

LIST_MAX = 2000  # client/common.js LIST_MAX
IDS_PER_REQUEST = 200  # client/common.js IDS_PER_REQUEST

_DEFAULT = object()
_MISSING = object()


@dataclass
class Resp:
    status: int
    body: Any  # parsed JSON, or None when the response is not JSON
    text: str
    headers: Any

    def __repr__(self) -> str:
        snippet = self.text if len(self.text) <= 300 else self.text[:300] + "..."
        return f"<Resp {self.status} {snippet!r}>"


def encode_params(params: dict) -> list[tuple[str, str]]:
    """List values become repeated params; ``None`` becomes the string ``null``."""
    pairs: list[tuple[str, str]] = []
    for key, value in (params or {}).items():
        values = value if isinstance(value, (list, tuple)) else [value]
        for item in values:
            pairs.append((key, "null" if item is None else str(item)))
    return pairs


def basic_auth_header(user: str, password: str) -> str:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return f"Basic {token}"


class Api:
    """HTTP calls against the app. ``auth`` is a default ``(user, password)``."""

    def __init__(self, client, auth: tuple[str, str] | None = None):
        self.client = client
        self.auth = auth

    # -- raw requests (return Resp, never assert) ---------------------------

    def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = _MISSING,
        data: str | None = None,
        content_type: str | None = None,
        params: dict | None = None,
        auth: Any = _DEFAULT,
        headers: dict | None = None,
    ) -> Resp:
        """``auth`` overrides the default: a tuple, or ``None`` for no credentials."""
        creds = self.auth if auth is _DEFAULT else auth
        headers = dict(headers or {})
        if creds:
            headers["Authorization"] = basic_auth_header(*creds)

        url = path
        if params:
            sep = "&" if "?" in path else "?"
            url = f"{path}{sep}{urlencode(encode_params(params))}"

        kwargs: dict[str, Any] = {"method": method, "headers": headers}
        if json is not _MISSING:
            kwargs["json"] = json
        if data is not None:
            kwargs["data"] = data
            if content_type:
                kwargs["content_type"] = content_type

        res = self.client.open(url, **kwargs)
        return Resp(
            status=res.status_code,
            body=res.get_json(silent=True) if res.is_json else None,
            text=res.get_data(as_text=True),
            headers=res.headers,
        )

    def get(self, path: str, **kwargs) -> Resp:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs) -> Resp:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs) -> Resp:
        return self.request("PUT", path, **kwargs)

    def delete(self, path: str, **kwargs) -> Resp:
        return self.request("DELETE", path, **kwargs)

    # -- UI-shaped helpers (assert 200 and return the parsed body) ----------

    def list_rows(
        self,
        entity: str,
        filters: dict | None = None,
        *,
        limit: int | None = None,
        offset: int | None = None,
        order_by: str | None = None,
    ) -> list[dict]:
        """``apiList``: one request, ``/<entity>/?<filters>&limit&offset&order_by``."""
        params = dict(filters or {})
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset
        if order_by:
            params["order_by"] = order_by
        resp = self.get(f"/{entity}/", params=params)
        expect_ok(resp, f"GET /{entity}/ {params}")
        assert isinstance(resp.body, list), resp
        return resp.body

    def get_many(self, entity: str, ids) -> list[dict]:
        """``apiGet``: rows by id, de-duplicated and fetched in chunks."""
        unique = dedupe_ids(ids)
        rows: list[dict] = []
        for i in range(0, len(unique), IDS_PER_REQUEST):
            chunk = unique[i:i + IDS_PER_REQUEST]
            rows.extend(self.list_rows(entity, {"id": chunk}, limit=len(chunk)))
        return rows

    def list_all(
        self,
        entity: str,
        filters: dict | None = None,
        *,
        limit: int = LIST_MAX,
        order_by: str | None = None,
    ) -> list[dict]:
        """``apiListAll``: page through a filter, splitting long id lists."""
        filters = dict(filters or {})
        if any(isinstance(v, (list, tuple)) and len(v) == 0 for v in filters.values()):
            return []
        long_key = next(
            (
                k for k, v in filters.items()
                if isinstance(v, (list, tuple)) and len(v) > IDS_PER_REQUEST
            ),
            None,
        )
        if long_key:
            ids = filters[long_key]
            rows: list[dict] = []
            for i in range(0, len(ids), IDS_PER_REQUEST):
                part = {**filters, long_key: ids[i:i + IDS_PER_REQUEST]}
                rows.extend(self.list_all(entity, part, limit=limit, order_by=order_by))
            return rows

        rows = []
        offset = 0
        while True:
            page = self.list_rows(
                entity, filters, limit=limit, offset=offset, order_by=order_by
            )
            rows.extend(page)
            if len(page) < limit:
                return rows
            offset += len(page)
            if offset > 20000:
                return rows

    def autocomplete(self, entity: str, prefix: str, limit: int | None = None) -> list[dict]:
        """``apiAutocomplete``: ``/<entity>/autocomplete/<prefix>``."""
        resp = self.get(
            f"/{entity}/autocomplete/{quote(prefix, safe='')}",
            params={"limit": limit} if limit is not None else None,
        )
        expect_ok(resp, f"autocomplete {entity} {prefix!r}")
        assert isinstance(resp.body, list), resp
        return resp.body

    def workflow(self, name: str, body: Any = _MISSING, **kwargs) -> Resp:
        """``apiWorkflow``: POST ``/workflows/<name>``. Returns the raw ``Resp``."""
        if body is not _MISSING:
            kwargs["json"] = body
        return self.post(f"/workflows/{name}", **kwargs)


def expect_ok(resp: Resp, what: str, status: int = 200) -> Resp:
    assert resp.status == status, f"{what}: expected {status}, got {resp!r}"
    return resp


def dedupe_ids(ids) -> list:
    seen = set()
    unique = []
    for value in ids or []:
        if value is None or value == "":
            continue
        key = str(value)
        if key in seen:
            continue
        seen.add(key)
        unique.append(value)
    return unique
