from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..schemas import Review

TAXONOMY = {
    "Food Quality": ("taste", "freshness", "temperature", "portion size"),
    "Delivery Experience": ("late delivery", "damage during delivery", "delivery instructions"),
    "Order Accuracy": ("missing items", "wrong items", "unfulfilled special requests"),
    "Packaging": ("leakage", "broken packaging", "insulation"),
    "Service & Communication": ("staff attitude", "delay notification", "complaint handling"),
    "Price & Value": ("food price", "delivery fees", "value for money"),
    "Safety & Hygiene": ("food contamination", "foreign objects", "allergen concerns"),
    "Other / Unclear": ("other issues", "insufficient information"),
}
PROMPT_VERSION = "review-aspects-v2"


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    store_id: str | None = None
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def check_dates(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date")
        return self


class PageScope(Scope):
    limit: int = Field(default=25, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=2**63 - 1)


class ReviewFilters(PageScope):
    search: str | None = Field(default=None, max_length=300)
    sentiment: Literal["positive", "negative", "neutral"] | None = None
    category: str | None = None
    status: Literal["pending", "succeeded", "failed"] | None = None


class Aspect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_id: str
    category: str
    subcategory: str
    sentiment: Literal["positive", "negative", "neutral"]
    evidence_quote: str | None
    uncertainty_reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def check_taxonomy(self):
        if self.subcategory not in TAXONOMY.get(self.category, ()):
            raise ValueError("Unknown category or subcategory")
        if self.subcategory == "insufficient information" and (
            self.sentiment != "neutral" or not (self.uncertainty_reason or "").strip()
        ):
            raise ValueError("Unclear feedback needs neutral sentiment and an uncertainty reason")
        if not (self.evidence_quote or "").strip() and self.subcategory != "insufficient information":
            raise ValueError("A concrete aspect requires a verbatim evidence quote")
        return self


class Run(BaseModel):
    id: str
    scope: Scope
    status: Literal["queued", "running", "completed", "completed_with_errors", "failed"]
    mode: Literal["mock", "live"]
    model: str
    prompt_version: str
    total: int
    cached: int
    succeeded: int
    failed: int
    created_at: datetime
    finished_at: datetime | None
    error: str | None


class Classification(BaseModel):
    review: Review
    status: Literal["pending", "succeeded", "failed"]
    mode: Literal["mock", "live"]
    model: str
    prompt_version: str
    analyzed_at: datetime | None = None
    error: str | None = None
    aspects: list[Aspect] = Field(default_factory=list)


class ClassificationPage(BaseModel):
    items: list[Classification]
    total: int
    limit: int
    offset: int


class Rate(BaseModel):
    numerator: int
    denominator: int
    rate: float | None
    provisional_rate: float | None


class Coverage(BaseModel):
    valid_reviews: int
    analyzed_reviews: int
    failed_reviews: int
    pending_reviews: int
    coverage: float | None
    provisional: bool


class Summary(Coverage):
    mode: Literal["mock", "live"]
    model: str
    prompt_version: str
    negative_review_rate: Rate
    positive_feedback_rate: Rate
    positive_feedback_distribution: dict[str, int]


class Issue(BaseModel):
    category: str
    subcategory: str
    safety_flag: bool
    complaint_rate: Rate
    aspect_negative_rate: Rate
    evidence: list[Aspect]


class Trend(BaseModel):
    period: str
    coverage: Coverage
    issues: list[Issue]


class Rankings(BaseModel):
    mode: Literal["mock", "live"]
    model: str
    prompt_version: str
    coverage: Coverage
    issues: list[Issue]
    trends: list[Trend]
