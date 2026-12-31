"""SQLite index for one refresh of the public listings feed."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .jobs import now_iso
from .sources.base import compatible_fallback, identity_fields, merge_jobs


class Store:
    """Keep the last published IDs stable while reconciling new observations."""

    def __init__(self, root):
        self.db = Path(root) / "listings.sqlite3"
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE jobs (
                    id TEXT PRIMARY KEY NOT NULL,
                    payload TEXT NOT NULL,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    canonical_url TEXT NOT NULL,
                    ats_key TEXT,
                    dedupe_key TEXT,
                    ats TEXT,
                    board TEXT
                );
                CREATE INDEX jobs_url ON jobs(canonical_url);
                CREATE INDEX jobs_posting ON jobs(ats_key);
                CREATE INDEX jobs_fallback ON jobs(dedupe_key);
                CREATE INDEX jobs_board ON jobs(ats, board);
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    @staticmethod
    def _save(db, job, first_seen, last_seen):
        db.execute(
            """INSERT INTO jobs
               (id, payload, first_seen, last_seen, canonical_url, ats_key, dedupe_key, ats, board)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 payload=excluded.payload, last_seen=excluded.last_seen,
                 canonical_url=excluded.canonical_url, ats_key=excluded.ats_key,
                 dedupe_key=excluded.dedupe_key, ats=excluded.ats, board=excluded.board""",
            (
                job["id"],
                json.dumps(job),
                first_seen,
                last_seen,
                *identity_fields(job),
                job.get("ats"),
                job.get("board"),
            ),
        )

    def restore(self, rows):
        """Rebuild indexes without treating an old listing as a new sighting."""
        seen = set()
        with self.connect() as db:
            for row in rows:
                if row["id"] in seen or row["id"] != row["job"]["id"]:
                    raise ValueError("Inconsistent or duplicate published listing ID")
                seen.add(row["id"])
                self._save(db, row["job"], row["first_seen"], row["last_seen"])

    @staticmethod
    def _match(db, job):
        url, posting, fallback = identity_fields(job)
        row = db.execute("SELECT payload FROM jobs WHERE id=?", (job["id"],)).fetchone()
        if row is None:
            row = db.execute(
                """SELECT payload FROM jobs WHERE canonical_url=? OR ats_key=?
                   ORDER BY first_seen, id LIMIT 1""",
                (url, posting),
            ).fetchone()
        if row is not None:
            return json.loads(row["payload"])
        if fallback:
            candidates = db.execute(
                "SELECT payload FROM jobs WHERE dedupe_key=? ORDER BY first_seen, id",
                (fallback,),
            )
            for row in candidates:
                existing = json.loads(row["payload"])
                if compatible_fallback(existing, job):
                    return existing
        return None

    def upsert_jobs(self, jobs):
        with self.connect() as db:
            for job in jobs:
                existing = self._match(db, job)
                if existing is not None:
                    job = merge_jobs(existing, job)
                seen = now_iso()
                self._save(db, job, seen, seen)

    def record_source_result(self, result):
        """Infer closures only within the board that supplied a complete list."""
        if not result.can_confirm_absence:
            return
        ats, board = result.key.split(":", 1)
        observed = set(map(str, result.observed_ids))
        now = now_iso()
        with self.connect() as db:
            rows = db.execute(
                "SELECT payload FROM jobs WHERE ats=? AND board=?", (ats, board)
            ).fetchall()
            for row in rows:
                job = json.loads(row["payload"])
                posting = job.get("ats_id")
                if not posting or str(posting) in observed:
                    continue
                record = {
                    "key": result.key,
                    "name": result.name,
                    "id": str(posting),
                    "url": result.url,
                    "status": "closed",
                    "last_seen": now,
                    "authoritative": True,
                }
                merged = merge_jobs(
                    job, {"source_records": [record], "sources": [result.name]}
                )
                if merged["open_status"] == "closed":
                    merged["activity_evidence"] = (
                        "Absent from a complete current official board"
                    )
                    merged["closed_at"] = job.get("closed_at") or now
                # Absence is a status change, not a new sighting.
                db.execute(
                    "UPDATE jobs SET payload=? WHERE id=?",
                    (json.dumps(merged), job["id"]),
                )

    def list_jobs(self):
        with self.connect() as db:
            return [
                {
                    "id": row["id"],
                    "job": json.loads(row["payload"]),
                    "first_seen": row["first_seen"],
                    "last_seen": row["last_seen"],
                    "canonical_url": row["canonical_url"],
                    "ats_key": row["ats_key"],
                    "dedupe_key": row["dedupe_key"],
                }
                for row in db.execute("SELECT * FROM jobs ORDER BY id")
            ]
