"""Declarative description of the 13 CRUD resources, driving test_crud.py.

``payload`` builds a valid POST body (taking a ``Parents`` helper for foreign
keys). ``update`` is a partial PUT body. The remaining fields describe the
constraint violations the database should turn into 409s (see dbmodel.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

NONEXISTENT_ID = 999_999


class Parents:
    """Lazily creates prerequisite rows through the admin API, once per test."""

    _MINIMAL = {
        "concerts": {"youtube_id": "PARENTCONC1", "title": "Parent concert"},
        "artists": {"name": "Parent artist"},
        "ragas": {"name": "Parent raga"},
        "composers": {"name": "Parent composer"},
        "talams": {"name": "Parent talam"},
        "pieces": {"name": "Parent piece"},
        "concert-drafts": {"youtube_id": "PARENTDRAFT", "title": "Parent draft"},
    }

    def __init__(self, admin):
        self._admin = admin
        self._ids: dict[str, int] = {}

    def id(self, entity: str) -> int:
        if entity not in self._ids:
            resp = self._admin.post(f"/{entity}/", json=self._MINIMAL[entity])
            assert resp.status == 201, f"parent {entity}: {resp!r}"
            self._ids[entity] = resp.body["id"]
        return self._ids[entity]


@dataclass(frozen=True)
class Entity:
    path: str
    public_read: bool
    payload: Callable[[Parents], dict]
    update: dict
    # posting the identical payload twice violates a unique constraint
    duplicate_conflicts: bool = False
    # omitting this column violates NOT NULL
    required_field: str | None = None
    # foreign-key columns, each pointed at a row that does not exist
    fk_fields: tuple[str, ...] = ()
    notes: str = field(default="", compare=False)


ENTITIES: tuple[Entity, ...] = (
    Entity(
        path="concerts",
        public_read=True,
        payload=lambda p: {
            "youtube_id": "d0jVVb_kyWA",
            "title": "K V Narayanaswamy at The Music Academy, Madras, 27.12.1971",
            "year": 1971,
            "venue": "Madras Music Academy",
            "duration_seconds": 9185,
        },
        update={"title": "K V Narayanaswamy at The Music Academy, Madras", "year": 1972},
        duplicate_conflicts=True,  # youtube_id is unique
        required_field="youtube_id",
    ),
    Entity(
        path="artists",
        public_read=True,
        payload=lambda p: {"name": "Coimbatore B Dakshinamurthy"},
        update={"name": "Coimbatore Dakshinamurthy"},
    ),
    Entity(
        path="composers",
        public_read=True,
        payload=lambda p: {"name": "Veena Kuppaiyar"},
        update={"name": "Veena Kuppayyar"},
        duplicate_conflicts=True,
    ),
    Entity(
        path="ragas",
        public_read=True,
        payload=lambda p: {"name": "Begada"},
        update={"name": "Begada Ragam"},
        duplicate_conflicts=True,
    ),
    Entity(
        path="talams",
        public_read=True,
        payload=lambda p: {"name": "Desadi"},
        update={"name": "Deshadi"},
        duplicate_conflicts=True,
    ),
    Entity(
        path="pieces",
        public_read=True,
        payload=lambda p: {
            "name": "Intachalamu",
            "kind": "varnam",
            "raga_id": p.id("ragas"),
            "composer_id": p.id("composers"),
            "talam_id": p.id("talams"),
        },
        # also clears a foreign key, which the review UI does
        update={"kind": "krithi", "talam_id": None},
        duplicate_conflicts=True,  # unique on name+kind+raga+composer+talam
        fk_fields=("raga_id", "composer_id", "talam_id"),
    ),
    Entity(
        path="concert-artists",
        public_read=True,
        payload=lambda p: {
            "concert_id": p.id("concerts"),
            "artist_id": p.id("artists"),
            "instrument": "Vocal",
            "role": "main artist",
        },
        update={"instrument": "Violin", "role": "accompanist"},
        duplicate_conflicts=True,
        required_field="artist_id",
        fk_fields=("concert_id", "artist_id"),
    ),
    Entity(
        path="setlist-items",
        public_read=True,
        payload=lambda p: {
            "concert_id": p.id("concerts"),
            "piece_id": p.id("pieces"),
            "timestamp_seconds": 120,
            "sequence_number": 1,
        },
        update={"timestamp_seconds": 240},
        duplicate_conflicts=True,  # unique on concert_id+sequence_number
        required_field="timestamp_seconds",
        fk_fields=("concert_id", "piece_id"),
    ),
    Entity(
        path="piece-aliases",
        public_read=False,
        payload=lambda p: {"piece_id": p.id("pieces"), "alias": "Inta Chalamu"},
        update={"alias": "Intacalamu"},
        required_field="alias",
        fk_fields=("piece_id",),
    ),
    Entity(
        path="concert-drafts",
        public_read=False,
        payload=lambda p: {
            "youtube_id": "zmXl23AhnjA",
            "title": "KV Narayanaswamy - Live Concert, 1972",
            "year": 1972,
            "venue": "Unknown",
            "status": "submitted",
        },
        update={"status": "rejected"},
        required_field="youtube_id",
    ),
    Entity(
        path="setlist-item-drafts",
        public_read=False,
        payload=lambda p: {
            "concert_draft_id": p.id("concert-drafts"),
            "piece_name": "Eranapai",
            "timestamp_seconds": 0,
            "sequence_number": 1,
        },
        update={"piece_name": "Eranapai (edited)", "raga_name": "Todi"},
        duplicate_conflicts=True,  # unique on concert_draft_id+sequence_number
        required_field="piece_name",
        fk_fields=("concert_draft_id", "piece_id", "raga_id", "talam_id", "composer_id"),
    ),
    Entity(
        path="concert-artist-drafts",
        public_read=False,
        payload=lambda p: {
            "concert_draft_id": p.id("concert-drafts"),
            "artist_name": "Lalgudi G Jayaraman",
            "instrument": "Vocal",
            "role": "main artist",
        },
        update={"artist_name": "Lalgudi Jayaraman"},
        required_field="artist_name",
        fk_fields=("concert_draft_id", "artist_id"),
    ),
    Entity(
        path="ingest-drafts",
        public_read=False,
        payload=lambda p: {
            "youtube_id": "6ut4LtnzBYQ",
            "sequence_number": 2,
            "timestamp_seconds": 349,
            "raw_line": "2. Vathapi Ganapatim - Hamsadhwani - Adi talam - 5:49",
            "parsed_piece": "Vathapi Ganapatim",
            "confidence": 0.5,
            "status": "needs_review",
        },
        update={"status": "skipped", "confidence": 0.75},
        required_field="raw_line",
        fk_fields=("resolved_setlist_item_id",),
    ),
)

ENTITY_BY_PATH = {entity.path: entity for entity in ENTITIES}
