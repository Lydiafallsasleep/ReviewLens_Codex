"""Import a simulated takeaway-platform CSV into ReviewLens.

Run: python3 sync_reviews.py demo_reviews.csv --export clean_reviews.csv
Run the same command again to check that no reviews are added twice.
"""

import argparse
import csv
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote


INPUT_COLUMNS = ('source', 'store_id', 'source_review_id', 'review_date', 'review_text')
OUTPUT_COLUMNS = ('review_id', *INPUT_COLUMNS)

CREATE_REVIEWS = '''
CREATE TABLE IF NOT EXISTS reviews (
    review_id TEXT PRIMARY KEY NOT NULL,
    source TEXT NOT NULL,
    store_id TEXT NOT NULL,
    source_review_id TEXT NOT NULL,
    review_date TEXT NOT NULL,
    review_text TEXT NOT NULL,
    UNIQUE (source, store_id, source_review_id)
)
'''

INSERT_REVIEW = '''
INSERT INTO reviews (review_id, source, store_id, source_review_id, review_date, review_text)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT (source, store_id, source_review_id) DO NOTHING
'''


def clean_review(row):
    """Validate required fields and preserve wording for evidence quotes."""
    source, store_id, source_id, review_date, review_text = (
        (row.get(column) or '').strip() for column in INPUT_COLUMNS
    )
    if not all((source, store_id, source_id, review_date, review_text)):
        raise ValueError('missing required value')
    if None in row:
        raise ValueError('extra values without column headers')

    try:
        clean_date = date.fromisoformat(review_date).isoformat()
        if review_date != clean_date:
            raise ValueError
    except ValueError:
        raise ValueError('review_date must be a valid date in YYYY-MM-DD format') from None

    source = source.lower()
    review_id = ':'.join(quote(part, safe='') for part in (source, store_id, source_id))
    return review_id, source, store_id, source_id, clean_date, review_text


def sync_reviews(csv_path, db_path):
    """Read one platform snapshot and add valid, previously unseen records."""
    counts = {'added': 0, 'duplicates': 0, 'invalid': 0, 'total': 0}
    invalid_rows = []

    with csv_path.open(encoding='utf-8-sig', newline='') as source_file:
        reader = csv.DictReader(source_file, strict=True)
        missing = [column for column in INPUT_COLUMNS if column not in (reader.fieldnames or ())]
        if missing:
            raise ValueError('missing CSV columns: ' + ', '.join(missing))
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError('CSV contains duplicate column names')

        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute(CREATE_REVIEWS)
            for row in reader:
                try:
                    review = clean_review(row)
                except ValueError as error:
                    counts['invalid'] += 1
                    invalid_rows.append((reader.line_num, str(error)))
                    continue

                inserted = db.execute(INSERT_REVIEW, review).rowcount
                counts['added'] += inserted
                counts['duplicates'] += 1 - inserted

            counts['total'] = db.execute('SELECT COUNT(*) FROM reviews').fetchone()[0]

    return counts, invalid_rows


def export_reviews(db_path, export_path):
    """Write a complete CSV snapshot that downstream implementations can share."""
    temporary_path = None
    try:
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            reviews = db.execute('''
                SELECT review_id, source, store_id, source_review_id, review_date, review_text
                FROM reviews
                ORDER BY review_date, review_id
            ''')
            with NamedTemporaryFile(
                mode='w', encoding='utf-8', newline='', dir=export_path.parent, delete=False
            ) as output:
                temporary_path = Path(output.name)
                writer = csv.writer(output)
                writer.writerow(OUTPUT_COLUMNS)
                writer.writerows(reviews)
            temporary_path.replace(export_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('csv', type=Path, help='simulated platform CSV snapshot')
    parser.add_argument('--db', type=Path, default=Path('reviewlens.db'), help='SQLite database path')
    parser.add_argument('--export', type=Path, help='optional output CSV for the team')
    args = parser.parse_args()

    paths = [args.csv, args.db]
    if args.export is not None:
        paths.append(args.export)
    if len({path.resolve() for path in paths}) != len(paths):
        parser.error('the input CSV, database, and export CSV must have different paths')

    try:
        counts, invalid_rows = sync_reviews(args.csv, args.db)
    except (OSError, csv.Error, ValueError, sqlite3.Error) as error:
        parser.exit(1, f'Sync failed: {error}\n')

    print(f"Added: {counts['added']} | Duplicates: {counts['duplicates']} | "
          f"Invalid: {counts['invalid']} | Total in database: {counts['total']}")
    for line_number, reason in invalid_rows:
        print(f'  Skipped record ending on CSV line {line_number}: {reason}')

    if args.export is not None:
        try:
            export_reviews(args.db, args.export)
        except (OSError, sqlite3.Error) as error:
            parser.exit(1, f'Sync saved, but CSV export failed: {error}\n')
        print(f'Exported clean reviews to {args.export}')


if __name__ == '__main__':
    main()
