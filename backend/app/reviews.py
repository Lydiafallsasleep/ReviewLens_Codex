import sqlite3
from contextlib import closing
from pathlib import Path

from sync_reviews import CREATE_REVIEWS, OUTPUT_COLUMNS, sync_reviews

from .schemas import ImportResult, InvalidRow, Review, ReviewPage


def initialize_database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(CREATE_REVIEWS)


def import_reviews(csv_path: Path, db_path: Path) -> ImportResult:
    counts, invalid_rows = sync_reviews(csv_path, db_path)
    return ImportResult(
        **counts,
        invalid_rows=[InvalidRow(line=line, reason=reason) for line, reason in invalid_rows],
    )


def list_reviews(
    db_path: Path, limit: int, offset: int, source: str | None, store_id: str | None
) -> ReviewPage:
    with closing(sqlite3.connect(db_path)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        where = "WHERE (? IS NULL OR source = ?) AND (? IS NULL OR store_id = ?)"
        parameters = (source, source, store_id, store_id)
        total = db.execute(f"SELECT COUNT(*) FROM reviews {where}", parameters).fetchone()[0]
        rows = db.execute(
            f"""
            SELECT {", ".join(OUTPUT_COLUMNS)} FROM reviews {where}
            ORDER BY review_date DESC, review_id ASC LIMIT ? OFFSET ?
            """,
            (*parameters, limit, offset),
        ).fetchall()
    return ReviewPage(
        items=[Review.model_validate(dict(row)) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )
