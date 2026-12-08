from datetime import date
from enum import Enum

from pydantic import BaseModel


class DemoSnapshot(str, Enum):
    baseline = "baseline"
    updated = "updated"


class SyncRequest(BaseModel):
    snapshot: DemoSnapshot


class InvalidRow(BaseModel):
    line: int
    reason: str


class ImportResult(BaseModel):
    added: int
    duplicates: int
    invalid: int
    total: int
    invalid_rows: list[InvalidRow]


class Review(BaseModel):
    review_id: str
    source: str
    store_id: str
    source_review_id: str
    review_date: date
    review_text: str


class ReviewPage(BaseModel):
    items: list[Review]
    total: int
    limit: int
    offset: int
