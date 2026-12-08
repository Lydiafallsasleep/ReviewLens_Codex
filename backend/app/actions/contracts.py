from datetime import date, datetime
from enum import Enum
from typing import Self

from pydantic import Field, model_validator

from ..analysis.contracts import Scope
from ..operations.contracts import Recommendation, StrictModel, Text


class DecisionStatus(str, Enum):
    accepted = "Accepted"
    modified = "Modified"
    rejected = "Rejected"
    deferred = "Deferred"


class ImplementationStatus(str, Enum):
    planned = "Planned"
    in_progress = "In Progress"
    completed = "Completed"
    paused = "Paused"
    cancelled = "Cancelled"


class DecisionInput(StrictModel):
    recommendation_id: str
    decision_status: DecisionStatus
    decision_reason: Text
    modified_action: Text | None = None
    decision_date: date | None = None

    @model_validator(mode="after")
    def validate_modification(self) -> Self:
        if (self.decision_status == DecisionStatus.modified) != (self.modified_action is not None):
            raise ValueError("Supply modified_action exactly when the decision is Modified")
        return self


class Decision(DecisionInput):
    decision_id: str
    issue_id: str
    restaurant_id: str
    decision_date: date
    created_at: datetime


class ActionFields(StrictModel):
    actual_action_description: Text | None = None
    responsible_owner: Text | None = None
    planned_start_date: date | None = None
    actual_start_date: date | None = None
    planned_completion_date: date | None = None
    actual_completion_date: date | None = None
    planned_review_date: date | None = None
    evaluation_kpi: Text | None = None
    evaluation_scope: Scope | None = None
    implementation_notes: Text | None = None
    implementation_evidence: list[Text] = Field(default_factory=list, max_length=20)


class ActionInput(ActionFields):
    decision_id: str


class ActionPatch(ActionFields):
    implementation_status: ImplementationStatus | None = None

    @model_validator(mode="after")
    def require_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Specify at least one field to update")
        if "implementation_status" in self.model_fields_set and self.implementation_status is None:
            raise ValueError("implementation_status cannot be null")
        return self


class ActionRecord(ActionFields):
    action_id: str
    recommendation_id: str
    issue_id: str
    restaurant_id: str
    original_recommendation: Recommendation
    manager_decision: Decision
    implementation_status: ImplementationStatus
    evaluation_kpi: Text
    evaluation_scope: Scope
    synthetic: bool = False
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def validate_implementation(self) -> Self:
        if self.actual_start_date and self.actual_start_date < self.manager_decision.decision_date:
            raise ValueError("Actual start cannot precede the recorded manager decision")
        source_store = self.original_recommendation.evaluation_scope.store_id
        if source_store and self.evaluation_scope.store_id != source_store:
            raise ValueError("Evaluation scope must retain the recommendation's store")
        if self.actual_completion_date and (
            not self.actual_start_date or self.actual_completion_date < self.actual_start_date
        ):
            raise ValueError("Actual completion requires an actual start on or before completion")
        if self.planned_start_date and self.planned_completion_date and (
            self.planned_completion_date < self.planned_start_date
        ):
            raise ValueError("Planned completion cannot precede planned start")
        if self.planned_review_date and (
            (self.planned_start_date and self.planned_review_date < self.planned_start_date)
            or (self.planned_completion_date and self.planned_review_date < self.planned_completion_date)
        ):
            raise ValueError("Planned review cannot precede the planned implementation dates")
        if self.implementation_status == ImplementationStatus.planned and self.actual_start_date:
            raise ValueError("Planned actions cannot have an actual start")
        if self.implementation_status in {
            ImplementationStatus.in_progress, ImplementationStatus.paused, ImplementationStatus.completed,
        }:
            if not self.actual_start_date:
                raise ValueError("The selected status requires an actual start date")
            if not self.actual_action_description or not self.responsible_owner:
                raise ValueError("Record the actual action and responsible owner before implementation")
        if (self.implementation_status == ImplementationStatus.completed) != (self.actual_completion_date is not None):
            raise ValueError("An actual completion date is required exactly when the action is Completed")
        return self


class EvaluationAudit(StrictModel):
    evaluation_id: Text
    outcome: Text


class ActionEvent(StrictModel):
    action_id: str
    event_type: str
    created_at: datetime
    changed_fields: list[str]
    snapshot: ActionRecord
    evaluation_result: EvaluationAudit | None = None


class Eligibility(StrictModel):
    eligible: bool
    reasons: list[str]


def follow_up_eligibility(action: ActionRecord) -> Eligibility:
    reasons = []
    if action.implementation_status not in {ImplementationStatus.in_progress, ImplementationStatus.completed}:
        reasons.append("Only actions in progress or completed are eligible.")
    if action.actual_start_date is None:
        reasons.append("An actual implementation start date is required.")
    return Eligibility(eligible=not reasons, reasons=reasons)
