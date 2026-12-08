from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query

from ..analysis.contracts import Scope
from ..analysis.llm import LLMSettings, OpenAIClient, ProviderError
from ..analysis.store import AnalysisStore
from .contracts import (
    DiagnosisReport, Evidence, OperatingProfile, Profile, Recommendation, RecommendationBatch,
    RecommendationRequest, SafetyAlert, StrictModel,
)
from .diagnosis import create_diagnosis, prioritize_investigation, safety_alerts
from .recommendations import RECOMMENDATION_VERSION, build_options
from .store import OperationsStore


class DiagnosisRequest(Scope):
    max_regular_issues: Annotated[int, Query(ge=1, le=20)] = 5


class RecommendationFilters(StrictModel):
    issue_id: str | None = None
    profile_id: str | None = None
    diagnosis_id: str | None = None
    limit: Annotated[int, Query(ge=1, le=200)] = 25
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0


def operations_router(
    store: OperationsStore, analysis: AnalysisStore, settings: LLMSettings, api_key: str
) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["Operations"])
    client = OpenAIClient(settings, api_key) if settings.mode == "live" else None

    @router.post("/restaurant-profiles", status_code=201)
    def create_profile(profile: OperatingProfile) -> Profile:
        return store.save_profile(profile)

    @router.get("/restaurant-profiles")
    def profiles(
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
        offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    ) -> list[Profile]:
        with store.connect() as db:
            rows = db.execute("SELECT payload FROM operating_profiles ORDER BY rowid DESC LIMIT ? OFFSET ?", (limit, offset))
            return [Profile.model_validate_json(row[0]) for row in rows]

    @router.get("/restaurant-profiles/{profile_id}")
    def get_profile(profile_id: str) -> Profile:
        if (profile := store.get_profile(profile_id)) is None:
            raise HTTPException(404, "Restaurant profile not found.")
        return profile

    @router.put("/restaurant-profiles/{profile_id}")
    def update_profile(profile_id: str, body: OperatingProfile) -> Profile:
        if (profile := store.save_profile(body, id=profile_id)) is None:
            raise HTTPException(404, "Restaurant profile not found.")
        return profile

    @router.get("/safety-alerts")
    def alerts(scope: Annotated[Scope, Query()]) -> list[SafetyAlert]:
        rows, _ = analysis.select(scope)
        return safety_alerts(rows)

    @router.post("/diagnoses", status_code=201)
    def diagnose(body: DiagnosisRequest) -> DiagnosisReport:
        scope = Scope.model_validate(body.model_dump(exclude={"max_regular_issues"}))
        rows, _ = analysis.select(scope)
        report = create_diagnosis(rows, scope, analysis.model, analysis.mode, body.max_regular_issues)
        if client and any(issue.priority != "immediate" for issue in report.issues):
            if error := settings.configuration_error(api_key):
                raise HTTPException(503, error)
            try:
                report = prioritize_investigation(report, client)
            except ProviderError as error:
                raise HTTPException(502, str(error)) from None
        store.save_diagnosis(report)
        return report

    @router.get("/diagnoses")
    def diagnoses(
        store_id: str | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> list[DiagnosisReport]:
        with store.connect() as db:
            rows = db.execute(
                """SELECT payload FROM diagnosis_reports WHERE (? IS NULL OR json_extract(payload, '$.scope.store_id') = ?)
                   ORDER BY rowid DESC LIMIT ?""", (store_id, store_id, limit),
            )
            return [DiagnosisReport.model_validate_json(row[0]) for row in rows]

    @router.get("/diagnoses/{diagnosis_id}")
    def diagnosis(diagnosis_id: str) -> DiagnosisReport:
        report = store.get_diagnosis(diagnosis_id)
        if report is None:
            raise HTTPException(404, "Diagnosis report not found.")
        return report

    @router.post("/recommendations", status_code=201)
    def generate(body: RecommendationRequest) -> RecommendationBatch:
        report = diagnosis(body.diagnosis_id)
        profile = get_profile(body.profile_id) if body.profile_id else None
        selected = [issue for issue in report.issues if body.issue_id is None or issue.issue_id == body.issue_id]
        if body.issue_id is not None and not selected:
            raise HTTPException(404, "Issue not found in this diagnosis report.")
        if client and any(issue.priority != "immediate" for issue in selected):
            if error := settings.configuration_error(api_key):
                raise HTTPException(503, error)
        records = []
        for issue in selected:
            try:
                options, mode = build_options(issue, profile, body.previous_actions, client)
            except ProviderError as error:
                raise HTTPException(502, str(error)) from None
            hypotheses = {
                hypothesis.hypothesis_id: hypothesis
                for hypothesis in issue.possible_operational_causes + issue.alternative_explanations
            }
            for option in options:
                fields = option.model_dump(exclude={"hypothesis_id", "evidence_indices"})
                records.append(Recommendation(
                    **fields, recommendation_id=uuid4().hex, diagnosis_id=report.diagnosis_id,
                    issue_id=issue.issue_id, profile_id=body.profile_id, version=0, created_at=datetime.now(UTC),
                    model=settings.model if mode == "live" else f"reviewlens-operational-{mode}", mode=mode,
                    prompt_version=RECOMMENDATION_VERSION, operating_profile_inputs=profile,
                    previous_actions=body.previous_actions,
                    supporting_evidence=[issue.supporting_evidence[index] for index in dict.fromkeys(option.evidence_indices)],
                    related_operational_hypothesis=hypotheses[option.hypothesis_id],
                    diagnosis_status=hypotheses[option.hypothesis_id].diagnosis_status,
                    alternative_actions=[
                        other.recommendation_title for other in options if other is not option
                    ], evaluation_scope=report.scope,
                ))
        return RecommendationBatch(items=store.save_recommendations(records))

    @router.get("/recommendations")
    def recommendations(filters: Annotated[RecommendationFilters, Query()]) -> RecommendationBatch:
        return RecommendationBatch(items=store.list_recommendations(**filters.model_dump(), history=False))

    @router.get("/recommendations/history")
    def history(filters: Annotated[RecommendationFilters, Query()]) -> RecommendationBatch:
        return RecommendationBatch(items=store.list_recommendations(**filters.model_dump(), history=True))

    @router.get("/recommendations/{recommendation_id}")
    def recommendation(recommendation_id: str) -> Recommendation:
        if (record := store.get_recommendation(recommendation_id)) is None:
            raise HTTPException(404, "Recommendation not found.")
        return record

    @router.get("/recommendations/{recommendation_id}/evidence")
    def recommendation_evidence(recommendation_id: str) -> list[Evidence]:
        return recommendation(recommendation_id).supporting_evidence

    return router
