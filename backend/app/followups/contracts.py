from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator

from ..operations.contracts import StrictModel, Text

Frequency = Literal["reviews_100", "reviews_200", "weekly", "monthly"]
Outcome = Literal["Improved", "No Clear Change", "Worsened", "Mixed", "Insufficient Data"]
Trigger = Literal["scheduled", "manual"]
THRESHOLDS = {"reviews_100": 100, "reviews_200": 200}


class PolicyInput(StrictModel):
    store_id: Text
    frequency: Frequency
    enabled: bool = True
    timezone: str = "UTC"
    minimum_sample: int = Field(default=30, ge=1, le=10000)
    meaningful_change_pp: float = Field(default=3.0, gt=0, le=100)
    baseline_days: int = Field(default=14, ge=1, le=365)

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Use an IANA timezone such as Asia/Hong_Kong") from None
        return value


class Policy(PolicyInput):
    restaurant_id: str
    trigger_type: Literal["review", "calendar"]
    review_threshold: int | None
    calendar_frequency: Literal["weekly", "monthly"] | None
    configured_at: datetime
    updated_at: datetime
    last_successful_evaluation_at: datetime | None = None
    last_processed_review_checkpoint: int
    next_evaluation_date: date | None
    anchor_day: int
    revision: int


class DemoClock(StrictModel):
    simulated_date: date | None = None


class Metrics(StrictModel):
    start_date: date | None
    end_date: date | None
    valid_reviews: int
    analyzed_reviews: int
    coverage: float | None
    negative_reviews: int
    complaint_rate: float | None


class ActionResult(StrictModel):
    action_id: str
    issue_id: str
    recommendation_id: str
    actual_start_date: date | None
    baseline: Metrics
    post: Metrics
    change_pp: float | None
    relative_change_percent: float | None
    original_evaluation_id: str | None = None
    original_baseline: Metrics | None = None
    previous_evaluation_id: str | None = None
    previous_post: Metrics | None = None
    change_from_previous_pp: float | None = None
    outcome: Outcome
    limitations: list[str]


class Progress(StrictModel):
    policy: Policy
    as_of: date
    synthetic_demo: bool
    accumulated_valid_reviews: int
    analyzed_new_reviews: int
    selected_batch_size: int
    remaining_review_count: int | None
    eligible_action_ids: list[str]
    trigger_due: bool
    sufficient_data: bool
    status: Literal[
        "Disabled", "Waiting for Reviews", "Waiting for Scheduled Date", "Waiting for Implementation",
        "Waiting for Analysis", "Ready for Evaluation", "Insufficient Data", "Evaluated",
    ]
    reasons: list[str]


class FollowUpAdvice(StrictModel):
    evaluation_summary: Text
    observed_improvements: list[Text] = Field(max_length=12)
    remaining_problems: list[Text] = Field(max_length=12)
    newly_emerging_problems: list[Text] = Field(max_length=12)
    possible_explanations: list[Text] = Field(max_length=12)
    recommended_next_action: Text
    disposition: Literal["continue", "modify", "stop", "investigate"]
    suggested_alternative_actions: list[Text] = Field(max_length=12)
    updated_evaluation_kpi: Text
    suggested_next_follow_up_frequency: Frequency
    limitations: list[Text] = Field(min_length=1, max_length=12)
    requires_manager_approval: Literal[True] = True


class Evaluation(StrictModel):
    evaluation_id: str
    restaurant_id: str
    store_id: str
    trigger: Trigger
    requested_action_id: str | None = None
    frequency: Frequency
    as_of: date
    synthetic_demo: bool
    created_at: datetime
    status: Literal["evaluated", "insufficient_data"]
    outcome: Outcome
    review_checkpoint_before: int
    review_checkpoint_after: int
    selected_review_count: int
    classification_mode: Literal["mock", "live"]
    classification_model: str
    prompt_version: str
    policy_revision: int
    actions: list[ActionResult]
    limitations: list[str]
    advice: FollowUpAdvice | None = None
    advice_mode: Literal["mock", "live"] | None = None
    advice_model: str | None = None


class RunInput(StrictModel):
    request_id: Text | None = None
    action_id: Text | None = None
