from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ..analysis.contracts import Coverage, Rate, Scope

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
DiagnosisStatus = Literal["Supported", "Needs Verification", "Unclear", "Contradicted"]
Cost = Literal["minimal", "low", "moderate"]
Operation = Literal["investigation", "pilot", "immediate safety review"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OperatingProfile(StrictModel):
    restaurant_name: Text | None = None
    number_of_outlets: int | None = Field(default=None, ge=1)
    number_of_employees: int | None = Field(default=None, ge=0)
    improvement_budget: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    pilot_budget_threshold: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    order_volume: int | None = Field(default=None, ge=0)
    order_volume_period: Literal["daily", "weekly"] | None = None
    delivery_model: Text | None = None
    cuisine_or_product_type: Text | None = None
    operational_constraints: list[Text] = Field(default_factory=list, max_length=20)
    manager_instructions: Text | None = None

    @model_validator(mode="after")
    def check_units(self) -> Self:
        if (self.improvement_budget is None) != (self.currency is None):
            raise ValueError("Specify improvement_budget and currency together")
        if self.pilot_budget_threshold is not None and self.currency is None:
            raise ValueError("A pilot budget threshold requires a budget and currency")
        if (self.order_volume is None) != (self.order_volume_period is None):
            raise ValueError("Specify order_volume and order_volume_period together")
        return self


class Profile(OperatingProfile):
    profile_id: str
    created_at: datetime
    updated_at: datetime


class Evidence(StrictModel):
    review_id: str
    evidence_quote: str


class SafetyAlert(StrictModel):
    issue_id: str
    review_id: str
    evidence_quote: str
    issue_name: str
    source: Literal["triage", "classified"]
    attention: Literal["Immediate manager attention"] = "Immediate manager attention"
    diagnosis_status: Literal["Needs Verification"] = "Needs Verification"


class Hypothesis(StrictModel):
    hypothesis_id: str
    description: str
    diagnosis_status: DiagnosisStatus
    evidence_to_check: str


class DiagnosedIssue(StrictModel):
    issue_id: str
    issue_name: str
    category: str
    subcategory: str
    observed_problem: str
    affected_review_count: int
    complaint_rate: Rate
    supporting_review_ids: list[str]
    supporting_evidence: list[Evidence]
    possible_operational_causes: list[Hypothesis]
    alternative_explanations: list[Hypothesis]
    diagnosis_status: DiagnosisStatus
    missing_information: list[str]
    recommended_investigation_steps: list[str]
    priority: Literal["immediate", "high", "standard"]
    historical_trend: Literal["rising", "falling", "stable", "insufficient data"]


class DiagnosisReport(StrictModel):
    diagnosis_id: str
    created_at: datetime
    source_model: str
    source_mode: Literal["mock", "live"]
    source_prompt_version: str
    diagnosis_version: str
    diagnosis_mode: Literal["rule", "live"] = "rule"
    diagnosis_model: str | None = None
    scope: Scope
    coverage: Coverage
    issues: list[DiagnosedIssue]
    safety_alerts: list[SafetyAlert]


class PreviousAction(StrictModel):
    action: Text
    observed_outcome: Text | None = None


class RecommendationRequest(StrictModel):
    diagnosis_id: str
    profile_id: str | None = None
    issue_id: str | None = None
    previous_actions: list[PreviousAction] = Field(default_factory=list, max_length=10)


class OptionDraft(StrictModel):
    hypothesis_id: Text
    evidence_indices: list[int] = Field(min_length=1, max_length=3)
    operation: Operation
    recommendation_title: Text
    recommended_action: Text
    action_steps: list[Text] = Field(min_length=1, max_length=8)
    implementation_conditions: list[Text] = Field(min_length=1, max_length=8)
    relative_cost: Cost
    implementation_effort: Literal["low", "medium"]
    feasibility: Literal["feasible with existing staff", "verify staffing and budget", "manager review required"]
    estimated_implementation_duration: Literal["one shift", "one week", "two weeks", "immediately"]
    required_resources: list[Text] = Field(min_length=1, max_length=8)
    expected_benefit_as_hypothesis: Text
    potential_risks: list[Text] = Field(min_length=1, max_length=8)
    responsible_role: Literal["manager", "shift lead", "food safety lead"]
    evaluation_kpi: Text
    suggested_test_plan: Text


class OptionSet(StrictModel):
    options: list[OptionDraft] = Field(min_length=2, max_length=3)


class Recommendation(StrictModel):
    recommendation_id: str
    diagnosis_id: str
    issue_id: str
    profile_id: str | None
    version: int
    created_at: datetime
    model: str
    mode: Literal["mock", "live", "rule"]
    prompt_version: str
    operating_profile_inputs: Profile | None
    previous_actions: list[PreviousAction]
    recommendation_title: str
    recommended_action: str
    action_steps: list[str]
    supporting_evidence: list[Evidence]
    related_operational_hypothesis: Hypothesis
    diagnosis_status: DiagnosisStatus
    implementation_conditions: list[str]
    relative_cost: Cost
    estimated_cost_range: None = None
    implementation_effort: str
    feasibility: str
    estimated_implementation_duration: str
    required_resources: list[str]
    expected_benefit_as_hypothesis: str
    potential_risks: list[str]
    alternative_actions: list[str]
    responsible_role: str
    evaluation_kpi: str
    evaluation_scope: Scope
    suggested_test_plan: str
    operation: Operation
    requires_manager_approval: Literal[True] = True


class RecommendationBatch(StrictModel):
    items: list[Recommendation]
