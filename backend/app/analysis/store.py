import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from ..schemas import Review
from .contracts import PROMPT_VERSION, Aspect, Classification, Run, Scope
from .llm import LLMSettings

SCHEMA = """
CREATE TABLE IF NOT EXISTS review_classifications (
    review_id TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    config_key TEXT NOT NULL,
    mode TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    analyzed_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('succeeded', 'failed')),
    aspects TEXT NOT NULL,
    error TEXT,
    PRIMARY KEY (review_id, text_hash, config_key)
);
CREATE TABLE IF NOT EXISTS analysis_runs (
    id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    status TEXT NOT NULL,
    mode TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    total INTEGER NOT NULL DEFAULT 0,
    cached INTEGER NOT NULL DEFAULT 0,
    succeeded INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    error TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_analysis_run ON analysis_runs ((1))
WHERE status IN ('queued', 'running');
"""


def now() -> str:
    return datetime.now(UTC).isoformat()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ActiveRunError(Exception):
    pass


class AnalysisStore:
    def __init__(self, path: Path, settings: LLMSettings):
        self.path = path
        self.mode = settings.mode
        self.model = settings.model_name
        provider = settings.base_url.rstrip("/") if self.mode == "live" else ""
        if self.mode == "live" and (settings.chat_url or settings.auth_header != "Authorization" or not settings.json_mode):
            provider = [settings.endpoint, settings.auth_header, settings.json_mode]
        self.key = digest(json.dumps([self.mode, self.model, provider, PROMPT_VERSION]))

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.create_function("review_hash", 1, digest, deterministic=True)
            yield db

    def initialize(self) -> None:
        with self.connect() as db:
            db.executescript(SCHEMA)
            db.execute(
                """UPDATE analysis_runs SET status = 'failed', finished_at = ?,
                   error = 'Analysis was interrupted. Start a new run to resume.'
                   WHERE status IN ('queued', 'running')""",
                (now(),),
            )

    def create_run(self, scope: Scope) -> Run:
        id = uuid4().hex
        try:
            with self.connect() as db:
                db.execute(
                    """INSERT INTO analysis_runs
                       (id, scope, status, mode, model, prompt_version, created_at)
                       VALUES (?, ?, 'queued', ?, ?, ?, ?)""",
                    (id, scope.model_dump_json(), self.mode, self.model, PROMPT_VERSION, now()),
                )
                return self.decode_run(db.execute("SELECT * FROM analysis_runs WHERE id = ?", (id,)).fetchone())
        except sqlite3.IntegrityError as error:
            raise ActiveRunError from error

    @staticmethod
    def decode_run(row: sqlite3.Row) -> Run:
        return Run.model_validate(dict(row) | {"scope": Scope.model_validate_json(row["scope"])})

    def get_run(self, id: str) -> Run | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM analysis_runs WHERE id = ?", (id,)).fetchone()
        return self.decode_run(row) if row else None

    def begin(self, id: str, total: int, cached: int) -> None:
        with self.connect() as db:
            db.execute(
                "UPDATE analysis_runs SET status = 'running', total = ?, cached = ? WHERE id = ?",
                (total, cached, id),
            )

    def finish(self, id: str, error: str | None = None) -> None:
        with self.connect() as db:
            db.execute(
                """UPDATE analysis_runs SET status = CASE
                     WHEN ? IS NOT NULL THEN 'failed'
                     WHEN failed > 0 THEN 'completed_with_errors'
                     ELSE 'completed' END, error = ?, finished_at = ? WHERE id = ?""",
                (error, error, now(), id),
            )

    def save_batch(self, id: str, reviews: list[Review], results: list[list[Aspect] | str]) -> None:
        records = []
        failed = 0
        timestamp = now()
        for review, result in zip(reviews, results, strict=True):
            error = result if isinstance(result, str) else None
            failed += error is not None
            records.append((
                review.review_id, digest(review.review_text), self.key, self.mode, self.model,
                PROMPT_VERSION, timestamp, "failed" if error is not None else "succeeded",
                json.dumps([] if error is not None else [aspect.model_dump() for aspect in result]),
                error,
            ))
        with self.connect() as db:
            db.executemany(
                """INSERT INTO review_classifications VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(review_id, text_hash, config_key) DO UPDATE SET
                   analyzed_at = excluded.analyzed_at, status = excluded.status,
                   aspects = excluded.aspects, error = excluded.error""",
                records,
            )
            db.execute(
                "UPDATE analysis_runs SET succeeded = succeeded + ?, failed = failed + ? WHERE id = ?",
                (len(records) - failed, failed, id),
            )

    def select(
        self, scope: Scope, limit: int = -1, offset: int = 0, review_id: str | None = None
    ) -> tuple[list[Classification], int]:
        filters = """
            FROM reviews r
            LEFT JOIN review_classifications c ON r.review_id = c.review_id
                AND c.text_hash = review_hash(r.review_text) AND c.config_key = ?
            WHERE (? IS NULL OR r.store_id = ?)
                AND (? IS NULL OR r.review_date >= ?)
                AND (? IS NULL OR r.review_date <= ?)
                AND (? IS NULL OR r.review_id = ?)
        """
        start = scope.start_date and scope.start_date.isoformat()
        end = scope.end_date and scope.end_date.isoformat()
        params = (self.key, scope.store_id, scope.store_id, start, start, end, end, review_id, review_id)
        with self.connect() as db:
            db.execute("BEGIN")
            total = db.execute(f"SELECT COUNT(*) {filters}", params).fetchone()[0]
            rows = db.execute(
                f"""SELECT r.*, c.status, c.analyzed_at, c.error, c.aspects {filters}
                    ORDER BY r.review_date DESC, r.review_id LIMIT ? OFFSET ?""",
                (*params, limit, offset),
            ).fetchall()
        return [
            Classification(
                review=Review.model_validate(dict(row)), status=row["status"] or "pending",
                mode=self.mode, model=self.model, prompt_version=PROMPT_VERSION,
                analyzed_at=row["analyzed_at"], error=row["error"],
                aspects=json.loads(row["aspects"]) if row["aspects"] else [],
            )
            for row in rows
        ], total
