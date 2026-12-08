import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Response

from .classifier import Classifier, LiveClassifier, MockClassifier
from .contracts import PROMPT_VERSION, Classification, ClassificationPage, ReviewFilters, Rankings, Run, Scope, Summary
from .llm import LLMSettings, OpenAIClient
from .metrics import coverage, monthly_trends, rank, summarize
from .store import ActiveRunError, AnalysisStore

logger = logging.getLogger(__name__)


def router_for(
    store: AnalysisStore, settings: LLMSettings, api_key: str, classifier: Classifier | None = None
) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["Review analysis"])
    model = classifier or (
        MockClassifier() if settings.mode == "mock" else LiveClassifier(OpenAIClient(settings, api_key))
    )

    def process(run: Run) -> None:
        try:
            rows, total = store.select(run.scope)
            pending = [row.review for row in rows if row.status != "succeeded"]
            store.begin(run.id, total, total - len(pending))
            size = settings.batch_size
            for start in range(0, len(pending), size):
                batch = pending[start:start + size]
                store.save_batch(run.id, batch, model.classify(batch))
            store.finish(run.id)
        except Exception:
            logger.error("Analysis run %s stopped due to an internal error.", run.id)
            store.finish(run.id, "Analysis stopped due to an internal error. Start a new run to resume.")

    @router.post("/analysis-runs", response_model=Run, status_code=202)
    def start_analysis(scope: Scope, tasks: BackgroundTasks, response: Response) -> Run:
        if error := settings.configuration_error(api_key):
            raise HTTPException(503, error)
        try:
            run = store.create_run(scope)
        except ActiveRunError:
            raise HTTPException(409, "Another analysis run is already queued or running.") from None
        tasks.add_task(process, run)
        response.headers["Location"] = f"/api/analysis-runs/{run.id}"
        return run

    @router.get("/analysis-runs/{run_id}", response_model=Run)
    def get_run(run_id: str) -> Run:
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(404, "Analysis run not found.")
        return run

    @router.get("/classified-reviews", response_model=ClassificationPage)
    def classified_reviews(
        scope: Annotated[ReviewFilters, Query()],
    ) -> ClassificationPage:
        rows, total = store.select(scope, scope.limit, scope.offset, filters_query=scope)
        return ClassificationPage(items=rows, total=total, limit=scope.limit, offset=scope.offset)

    @router.get("/review-evidence/{review_id:path}", response_model=Classification)
    def review_evidence(review_id: str) -> Classification:
        rows, _ = store.select(Scope(), review_id=review_id)
        if not rows:
            raise HTTPException(404, "Review not found.")
        return rows[0]

    @router.get("/analysis/summary", response_model=Summary)
    def summary(scope: Annotated[Scope, Query()]) -> Summary:
        rows, _ = store.select(scope)
        return summarize(rows, store.mode, store.model)

    @router.get("/analysis/issues", response_model=Rankings)
    def issues(scope: Annotated[Scope, Query()]) -> Rankings:
        rows, _ = store.select(scope)
        status = coverage(rows)
        ranked = rank(rows, status)
        return Rankings(
            coverage=status, issues=ranked, trends=monthly_trends(rows, ranked),
            mode=store.mode, model=store.model, prompt_version=PROMPT_VERSION,
        )

    return router
