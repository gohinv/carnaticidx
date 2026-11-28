"""The API call sequences the public site (client/*.js) performs, in the same order.

Each function replays the requests behind one screen and returns what the UI
would render from them. Keeping them here means the tests state *what the user
sees* and the call choreography lives in one place, next to the JS it copies.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tests.backend.support.apiclient import LIST_MAX, Api, dedupe_ids


@dataclass
class Lookups:
    """id -> name for ragas, talams and composers (client/common.js loadLookups)."""

    ragas: dict[int, str]
    talams: dict[int, str]
    composers: dict[int, str]

    def piece_meta(self, piece: dict) -> dict:
        return {
            "raga": self.ragas.get(piece["raga_id"]),
            "talam": self.talams.get(piece["talam_id"]),
            "composer": self.composers.get(piece["composer_id"]),
        }


def load_lookups(api: Api) -> Lookups:
    return Lookups(
        ragas={r["id"]: r["name"] for r in api.list_rows("ragas", limit=LIST_MAX)},
        talams={t["id"]: t["name"] for t in api.list_rows("talams", limit=LIST_MAX)},
        composers={c["id"]: c["name"] for c in api.list_rows("composers", limit=LIST_MAX)},
    )


def fetch_artists_by_concert(api: Api, concert_ids) -> dict[int, list[dict]]:
    """concert-artists then artists by id; main artists first, then by name."""
    concert_ids = dedupe_ids(concert_ids)
    cache: dict[int, list[dict]] = {cid: [] for cid in concert_ids}
    if not concert_ids:
        return cache

    links = api.list_all("concert-artists", {"concert_id": concert_ids})
    artists = {a["id"]: a for a in api.get_many("artists", [l["artist_id"] for l in links])}
    for link in links:
        artist = artists.get(link["artist_id"])
        if artist:
            cache.setdefault(link["concert_id"], []).append({
                "id": artist["id"],
                "name": artist["name"],
                "instrument": link["instrument"],
                "role": link["role"],
            })
    for group in cache.values():
        group.sort(key=lambda a: (0 if a["role"] == "main artist" else 1, a["name"] or ""))
    return cache


@dataclass
class PiecesTabResult:
    pieces: list[dict]
    renditions: list[dict]  # setlist items that perform one of the pieces
    concerts: dict[int, dict]
    concert_items: dict[int, list[dict]]  # full setlist of each concert, in order
    lineups: dict[int, list[dict]]
    lookups: Lookups = field(repr=False, default=None)


def pieces_tab_search(
    api: Api, *, raga_id=None, composer_id=None, piece=None, artist_id=None
) -> PiecesTabResult | None:
    """client/pieces.js: search by raga, composer or piece name, optionally by artist.

    Returns ``None`` where the UI shows "No renditions found".
    """
    lookups = load_lookups(api)

    if piece is not None:
        pieces = [piece]
    elif raga_id is not None:
        pieces = api.list_all("pieces", {"raga_id": raga_id})
    else:
        pieces = api.list_all("pieces", {"composer_id": composer_id})
    if not pieces:
        return None

    filters = {"piece_id": [p["id"] for p in pieces]}
    if artist_id is not None:
        lineup = api.list_all("concert-artists", {"artist_id": artist_id})
        artist_concerts = dedupe_ids([row["concert_id"] for row in lineup])
        if not artist_concerts:
            return None
        filters["concert_id"] = artist_concerts

    renditions = api.list_all("setlist-items", filters)
    if not renditions:
        return None

    concert_ids = dedupe_ids([item["concert_id"] for item in renditions])
    concerts = api.get_many("concerts", concert_ids)
    all_items = api.list_all("setlist-items", {"concert_id": concert_ids})
    lineups = fetch_artists_by_concert(api, concert_ids)

    items_by_concert: dict[int, list[dict]] = {}
    for item in all_items:
        items_by_concert.setdefault(item["concert_id"], []).append(item)
    for items in items_by_concert.values():
        items.sort(key=lambda i: (i["sequence_number"], i["id"]))

    return PiecesTabResult(
        pieces=pieces,
        renditions=renditions,
        concerts={c["id"]: c for c in concerts},
        concert_items=items_by_concert,
        lineups=lineups,
        lookups=lookups,
    )


def concerts_tab_search(api: Api, artist: dict) -> list[dict]:
    """client/concerts.js: concerts the artist headlined, oldest year first."""
    links = api.list_all("concert-artists", {"artist_id": artist["id"], "role": "main artist"})
    ids = dedupe_ids([link["concert_id"] for link in links])
    concerts = api.get_many("concerts", ids)
    return sorted(concerts, key=lambda c: (c["year"] is None, c["year"] or 0, c["id"]))


@dataclass
class ConcertDetail:
    concert: dict
    setlist: list[dict]
    pieces: dict[int, dict]
    lineup: list[dict]
    lookups: Lookups


def concert_detail(api: Api, concert_id: int) -> ConcertDetail | None:
    """client/concert-detail.js: one concert's header, lineup and setlist."""
    setlist = api.list_all("setlist-items", {"concert_id": concert_id}, order_by="sequence_number")
    lineup = fetch_artists_by_concert(api, [concert_id])
    rows = api.get_many("concerts", [concert_id])
    lookups = load_lookups(api)
    pieces = api.get_many("pieces", [item["piece_id"] for item in setlist])
    if not rows:
        return None
    return ConcertDetail(
        concert=rows[0],
        setlist=setlist,
        pieces={p["id"]: p for p in pieces},
        lineup=lineup[concert_id],
        lookups=lookups,
    )
