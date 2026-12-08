import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .contracts import DiagnosisReport, OperatingProfile, Profile, Recommendation

SCHEMA = """
CREATE TABLE IF NOT EXISTS operating_profiles (
    profile_id TEXT PRIMARY KEY,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS diagnosis_reports (
    diagnosis_id TEXT PRIMARY KEY,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS operational_recommendations (
    recommendation_id TEXT PRIMARY KEY,
    diagnosis_id TEXT NOT NULL REFERENCES diagnosis_reports(diagnosis_id),
    profile_id TEXT REFERENCES operating_profiles(profile_id),
    issue_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS operational_recommendations_lookup
ON operational_recommendations (issue_id, profile_id, version DESC);
CREATE INDEX IF NOT EXISTS operational_recommendations_report
ON operational_recommendations (diagnosis_id);
"""


class OperationsStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            yield db

    def initialize(self) -> None:
        with self.connect() as db:
            db.executescript(SCHEMA)

    def save_profile(self, data: OperatingProfile, id: str | None = None) -> Profile | None:
        timestamp = datetime.now(UTC)
        with self.connect() as db:
            if id is None:
                profile = Profile(
                    **data.model_dump(), profile_id=uuid4().hex, created_at=timestamp, updated_at=timestamp,
                )
                db.execute("INSERT INTO operating_profiles VALUES (?, ?)", (profile.profile_id, profile.model_dump_json()))
            else:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT payload FROM operating_profiles WHERE profile_id = ?", (id,)).fetchone()
                if row is None:
                    return None
                existing = Profile.model_validate_json(row[0])
                profile = Profile(
                    **data.model_dump(), profile_id=id, created_at=existing.created_at, updated_at=timestamp,
                )
                db.execute("UPDATE operating_profiles SET payload = ? WHERE profile_id = ?", (profile.model_dump_json(), id))
        return profile

    def get_profile(self, id: str) -> Profile | None:
        with self.connect() as db:
            row = db.execute("SELECT payload FROM operating_profiles WHERE profile_id = ?", (id,)).fetchone()
        return Profile.model_validate_json(row[0]) if row else None

    def save_diagnosis(self, report: DiagnosisReport) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO diagnosis_reports VALUES (?, ?)", (report.diagnosis_id, report.model_dump_json()))

    def get_diagnosis(self, id: str) -> DiagnosisReport | None:
        with self.connect() as db:
            row = db.execute("SELECT payload FROM diagnosis_reports WHERE diagnosis_id = ?", (id,)).fetchone()
        return DiagnosisReport.model_validate_json(row[0]) if row else None

    def save_recommendations(self, records: list[Recommendation]) -> list[Recommendation]:
        versions: dict[tuple[str, str | None], int] = {}
        saved = []
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            timestamp = datetime.now(UTC)
            for item in records:
                key = item.issue_id, item.profile_id
                if key not in versions:
                    versions[key] = db.execute(
                        """SELECT COALESCE(MAX(version), 0) + 1 FROM operational_recommendations
                           WHERE issue_id = ? AND profile_id IS ?""", key,
                    ).fetchone()[0]
                record = item.model_copy(update={"version": versions[key], "created_at": timestamp})
                db.execute(
                    "INSERT INTO operational_recommendations VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (record.recommendation_id, record.diagnosis_id, record.profile_id, record.issue_id,
                     record.version, record.created_at.isoformat(), record.model_dump_json()),
                )
                saved.append(record)
        return saved

    def list_recommendations(
        self, issue_id: str | None, profile_id: str | None, diagnosis_id: str | None,
        history: bool, limit: int, offset: int,
    ) -> list[Recommendation]:
        with self.connect() as db:
            rows = db.execute(
                """SELECT r.payload FROM operational_recommendations r
                   WHERE (? IS NULL OR r.issue_id = ?) AND (? IS NULL OR r.profile_id = ?)
                     AND (? IS NULL OR r.diagnosis_id = ?)
                     AND (? OR r.version = (
                         SELECT MAX(v.version) FROM operational_recommendations v
                         WHERE v.issue_id = r.issue_id AND v.profile_id IS r.profile_id
                           AND (? IS NULL OR v.diagnosis_id = ?)
                     ))
                   ORDER BY r.created_at DESC, r.rowid LIMIT ? OFFSET ?""",
                (issue_id, issue_id, profile_id, profile_id, diagnosis_id, diagnosis_id,
                 history, diagnosis_id, diagnosis_id, limit, offset),
            ).fetchall()
        return [Recommendation.model_validate_json(row[0]) for row in rows]

    def get_recommendation(self, id: str) -> Recommendation | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT payload FROM operational_recommendations WHERE recommendation_id = ?", (id,)
            ).fetchone()
        return Recommendation.model_validate_json(row[0]) if row else None
