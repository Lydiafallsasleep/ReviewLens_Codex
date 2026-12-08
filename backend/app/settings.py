import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / "backend" / "data" / "reviewlens.sqlite3"

DEMO_SNAPSHOTS = {
    "baseline": ROOT / "reviews_before.csv",
    "updated": ROOT / "reviews_updated_snapshot.csv",
}
PROTECTED_DATA = (
    *DEMO_SNAPSHOTS.values(),
    ROOT / "demo_reviews.csv",
    ROOT / "clean_reviews.csv",
    ROOT / "reviewlens.db",
    ROOT / "ReviewLens.docx",
)


def database_path(override: Path | None) -> Path:
    if override is None:
        values = dotenv_values(ROOT / ".env")
        configured = os.environ.get("REVIEWLENS_DB_PATH", values.get("REVIEWLENS_DB_PATH"))
        override = Path(configured) if configured else DEFAULT_DB
    path = (ROOT / override).resolve()
    if any(
        path == source or (path.exists() and source.exists() and path.samefile(source))
        for source in PROTECTED_DATA
    ):
        raise ValueError("Choose an application database outside the original group data.")
    return path
