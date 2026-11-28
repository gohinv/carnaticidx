"""Direct database seeding through the repo layer.

The catalog is two real concerts copied by hand from ingest/cleaned_data.txt
(that file is gitignored, so the excerpt is hardcoded here). Spellings are
normalised to plain ASCII; artists, pieces, ragas, composers, talams and
timestamps are as collected.

Flow tests seed here rather than through the API so that a broken CRUD route
doesn't also fail every flow test. Each call uses its own short app context and
session, like a separate request would.
"""

from __future__ import annotations

from dataclasses import dataclass


class Seeder:
    def __init__(self, flask_app):
        self.app = flask_app

    def add(self, repo_name: str, **fields) -> dict:
        return self.add_many(repo_name, [fields])[0]

    def add_many(self, repo_name: str, rows: list[dict]) -> list[dict]:
        import repo as repos
        from api.crud import row_to_dict
        from dbmodel import db

        target = getattr(repos, repo_name.replace("-", "_"))
        with self.app.app_context():
            created = [target.create(commit=False, **fields) for fields in rows]
            out = [row_to_dict(row) for row in created]  # ids are assigned by the flush
            db.session.commit()
            db.session.remove()
        return out


@dataclass
class Catalog:
    """Dicts are keyed by name (concerts by key: c1 = 1980, c2 = 1971)."""

    ragas: dict[str, dict]
    composers: dict[str, dict]
    talams: dict[str, dict]
    artists: dict[str, dict]
    pieces: dict[str, dict]
    concerts: dict[str, dict]
    setlist_items: list[dict]
    concert_artists: list[dict]
    piece_aliases: list[dict]

    def items_of(self, concert_key: str) -> list[dict]:
        concert_id = self.concerts[concert_key]["id"]
        return sorted(
            (i for i in self.setlist_items if i["concert_id"] == concert_id),
            key=lambda i: i["sequence_number"],
        )


# (sequence, timestamp_seconds, piece, kind, raga, talam, composer)
# c1: video fTvhN0ddPF0, KGS, 1980. The source line for item 16 names no raga,
# talam or composer; they are taken from the same piece in c2.
C1_SETLIST = [
    (1, 0, "Nera Nammiti Nayya", "varnam", "Kanada", "Adi", "Poochi Srinivasa Iyengar"),
    (2, 341, "Tulasi Dalamulache", "krithi", "Mayamalavagowla", "Rupakam", "Tyagaraja"),
    (3, 884, "Nada Sudha Rasambilanu", "krithi", "Arabhi", "Rupakam", "Tyagaraja"),
    (4, 1208, "Sujana Jivana", "krithi", "Khamas", "Rupakam", "Tyagaraja"),
    (5, 1586, "Azhi Mazhai Kanna", "tiruppavai", "Varali", "Adi", "Andal"),
    (6, 2217, "Samaja Vara Gamana", "krithi", "Hindolam", "Adi", "Tyagaraja"),
    (7, 2968, "Pogadirelo Ranga", "krithi", "Shankarabharanam", "Chapu", "Purandara Dasa"),
    (8, 5707, "Ini Oru Kanam", "krithi", "Sriranjani", "Rupakam", "Papanasam Sivan"),
    (9, 5965, "Taye Yashode", "krithi", "Todi", "Adi", "Oothukadu Venkata Kavi"),
    (10, 6515, "Paridanamichite", "krithi", "Bilahari", "Khanda Chapu", "Patnam Subramanya Iyer"),
    (11, 6994, "RTP (Shanmukhapriya)", "rtp", "Shanmukhapriya", "Rupakam", None),
    (12, 8530, "Kandu Dhanyanadeno Shri Udupi Krishnana", "krithi", "Behag", "Adi", "Kamalesha Vittala Dasa"),
    (13, 8747, "Krishna Nee Begane Baro", "krithi", "Yamunakalyani", "Rupakam", "Vyasaraya"),
    (14, 9219, "Shri Venugopala", "krithi", "Kurinji", "Adi", "Muthuswami Dikshitar"),
    (15, 9486, "Dim Tana Nana Dhirana", "tillana", "Kanada", "Rupakam", "Ariyakudi Ramanuja Iyengar"),
    (16, 9673, "Ni Nama Rupamulaku", "mangalam", "Saurashtra", "Adi", "Tyagaraja"),
]
# c2: video d0jVVb_kyWA, Madras Music Academy, 27.12.1971. The source numbering
# skips 8; it is kept as collected.
C2_SETLIST = [
    (1, 0, "Intachalamu", "varnam", "Begada", "Adi", "Veena Kuppaiyar"),
    (2, 278, "Seshachala Nayakam Bhajami", "krithi", "Varali", "Rupakam", "Muthuswami Dikshitar"),
    (3, 714, "Entanuchu Sairintunu", "krithi", "Yadukulakambhoji", "Adi", "Tyagaraja"),
    (4, 1419, "Amba Nannu Brovave", "krithi", "Todi", "Desadi", "Anai-Aiyya"),
    (5, 2497, "Kapali", "krithi", "Mohanam", "Adi", "Papanasam Sivan"),
    (6, 2788, "Karunanidhiye Taye", "krithi", "Bauli", "Misra Chapu", "Papanasam Sivan"),
    (7, 3148, "Manasu Swadheenamaina", "krithi", "Shankarabharanam", "Misra Chapu", "Tyagaraja"),
    (9, 5901, "Mayamma", "krithi", "Ahiri", "Adi", "Syama Sastri"),
    (10, 6303, "Koniyade Nayeda", "krithi", "Kokiladhvani", "Adi", "Tyagaraja"),
    (11, 6474, "RTP (Purvikalyani)", "rtp", "Purvikalyani", "Misra Chapu", None),
    (12, 7795, "Marubari Talalenura", "javali", "Khamas", "Adi", "Tiruppanandal Pattabhiramaiyya"),
    (13, 8058, "Ambhodheshviha", "slokam", "Ragamalika", None, "Maharaja Swati Tirunal"),
    (14, 8679, "Nand Ke Lala", "bhajan", "Misra Piloo", None, None),
    (15, 8857, "Jagadoddharana", "krithi", "Hindustani Kapi", "Adi", "Purandaradasa"),
    (16, 9185, "Ni Nama Rupamulaku", "mangalam", "Saurashtra", "Adi", "Tyagaraja"),
]
LINEUPS = {
    "c1": [("KV Narayanaswamy", "Vocal", "main artist"),
           ("M Chandrasekaran", "Violin", "accompanist"),
           ("Palghat Raghu", "Mridangam", "accompanist")],
    "c2": [("KV Narayanaswamy", "Vocal", "main artist"),
           ("Coimbatore B Dakshinamurthy", "Violin", "accompanist"),
           ("Thanjavur Upendran", "Mridangam", "accompanist")],
}


def build_catalog(seed: Seeder) -> Catalog:
    """The two real concerts above. KV Narayanaswamy headlines both, and
    Ni Nama Rupamulaku closes both."""
    rows = C1_SETLIST + C2_SETLIST

    def distinct(index):
        return sorted({r[index] for r in rows if r[index]})

    ragas = {r["name"]: r for r in seed.add_many("ragas", [{"name": n} for n in distinct(4)])}
    talams = {t["name"]: t for t in seed.add_many("talams", [{"name": n} for n in distinct(5)])}
    composers = {c["name"]: c for c in seed.add_many("composers", [{"name": n} for n in distinct(6)])}
    artist_names = []
    for lineup in LINEUPS.values():
        artist_names += [n for n, _, _ in lineup if n not in artist_names]
    artists = {a["name"]: a for a in seed.add_many("artists", [{"name": n} for n in artist_names])}

    piece_rows, seen = [], set()
    for _, _, name, kind, raga, talam, composer in rows:
        if name in seen:
            continue
        seen.add(name)
        piece_rows.append({
            "name": name, "kind": kind,
            "raga_id": ragas[raga]["id"] if raga else None,
            "talam_id": talams[talam]["id"] if talam else None,
            "composer_id": composers[composer]["id"] if composer else None,
        })
    pieces = {p["name"]: p for p in seed.add_many("pieces", piece_rows)}

    concerts = {
        "c1": seed.add(
            "concerts", youtube_id="fTvhN0ddPF0", year=1980, venue="Krishna Gana Sabha",
            title="KV Narayanaswamy - M Chandrasekaran - Palghat R Raghu - August 1980 concert held at KGS",
        ),
        "c2": seed.add(
            "concerts", youtube_id="d0jVVb_kyWA", year=1971, venue="Madras Music Academy",
            title="K V Narayanaswamy at The Music Academy, Madras, 27.12.1971",
        ),
    }

    setlist_items = seed.add_many("setlist-items", [
        {"concert_id": concerts[key]["id"], "piece_id": pieces[name]["id"],
         "sequence_number": seq, "timestamp_seconds": ts}
        for key, setlist in (("c1", C1_SETLIST), ("c2", C2_SETLIST))
        for seq, ts, name, *_ in setlist
    ])
    concert_artists = seed.add_many("concert-artists", [
        {"concert_id": concerts[key]["id"], "artist_id": artists[name]["id"],
         "instrument": instrument, "role": role}
        for key, lineup in LINEUPS.items() for name, instrument, role in lineup
    ])
    # the 1971 source line spells the closing piece with diacritics
    piece_aliases = seed.add_many("piece-aliases", [
        {"piece_id": pieces["Ni Nama Rupamulaku"]["id"], "alias": "nī nāma rūpamulaku"},
    ])

    return Catalog(
        ragas=ragas, composers=composers, talams=talams, artists=artists,
        pieces=pieces, concerts=concerts, setlist_items=setlist_items,
        concert_artists=concert_artists, piece_aliases=piece_aliases,
    )
