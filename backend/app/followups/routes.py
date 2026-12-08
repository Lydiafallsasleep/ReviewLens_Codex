from fastapi import APIRouter, HTTPException

from ..actions.routes import ActionRoute, Limit, Offset
from ..actions.store import MissingRecord
from ..analysis.llm import ProviderError
from .contracts import ActionResult, DemoClock, Evaluation, FollowUpAdvice, Policy, PolicyInput, Progress, RunInput, Trigger
from .engine import FollowUpEngine


def follow_up_router(engine: FollowUpEngine) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["Continuous improvement"], route_class=ActionRoute)
    root = "/restaurants/{restaurant_id}"
    store = engine.store

    @router.get(root + "/follow-up/preferences")
    def preferences(restaurant_id: str) -> Policy:
        with store.actions.connect() as db:
            return store.policy(db, restaurant_id)

    @router.put(root + "/follow-up/preferences")
    def update_preferences(restaurant_id: str, body: PolicyInput) -> Policy:
        return store.save_policy(restaurant_id, body)

    @router.get(root + "/follow-up/status")
    @router.get(root + "/follow-up/readiness")
    def progress(restaurant_id: str) -> Progress:
        return engine.inspect(restaurant_id).progress

    def execute(restaurant_id: str, body: RunInput, mode: Trigger) -> Evaluation:
        try:
            return engine.run(restaurant_id, mode, body)
        except ProviderError as error:
            raise HTTPException(502, f"{error} Pending reviews and schedule were preserved.") from None

    @router.post(root + "/follow-up/evaluate")
    def evaluate(restaurant_id: str, body: RunInput) -> Evaluation:
        return execute(restaurant_id, body, "scheduled")

    @router.post(root + "/follow-up/manual")
    def manual(restaurant_id: str, body: RunInput) -> Evaluation:
        return execute(restaurant_id, body, "manual")

    @router.get(root + "/evaluations")
    def history(restaurant_id: str, limit: Limit = 25, offset: Offset = 0) -> list[Evaluation]:
        with store.actions.connect() as db:
            store.actions.require_restaurant(db, restaurant_id)
            return store.recent(db, restaurant_id, limit, offset)

    @router.get(root + "/evaluations/{evaluation_id}")
    def evaluation(restaurant_id: str, evaluation_id: str) -> Evaluation:
        with store.actions.connect() as db:
            item = store.find(db, restaurant_id, evaluation_id=evaluation_id)
            if item is None:
                raise MissingRecord("Evaluation not found for this restaurant.")
            return item

    @router.get(root + "/evaluations/{evaluation_id}/metrics")
    def metrics(restaurant_id: str, evaluation_id: str) -> list[ActionResult]:
        return evaluation(restaurant_id, evaluation_id).actions

    @router.get(root + "/evaluations/{evaluation_id}/recommendations")
    def recommendations(restaurant_id: str, evaluation_id: str) -> FollowUpAdvice | None:
        return evaluation(restaurant_id, evaluation_id).advice

    @router.get(root + "/actions/{action_id}/evaluations")
    def action_evaluations(
        restaurant_id: str, action_id: str, limit: Limit = 25, offset: Offset = 0,
    ) -> list[Evaluation]:
        with store.actions.connect() as db:
            store.actions.action_for(db, restaurant_id, action_id)
            return [
                Evaluation.model_validate_json(row[0]) for row in db.execute(
                    """SELECT payload FROM follow_up_evaluations WHERE restaurant_id = ?
                       AND EXISTS (SELECT 1 FROM json_each(payload, '$.actions')
                                   WHERE json_extract(value, '$.action_id') = ?)
                       ORDER BY rowid DESC LIMIT ? OFFSET ?""", (restaurant_id, action_id, limit, offset),
                )
            ]

    @router.put("/demo/clock")
    def change_clock(body: DemoClock) -> DemoClock:
        return store.update_clock(body)

    return router
