from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.routing import APIRoute
from pydantic import ValidationError

from .contracts import (
    ActionEvent, ActionInput, ActionPatch, ActionRecord, Decision, DecisionInput, Eligibility,
    ImplementationStatus, follow_up_eligibility,
)
from .store import ActionStore, InvalidTransition, MissingRecord

Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=2**63 - 1)]


class ActionRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def translate(request):
            try:
                return await handler(request)
            except MissingRecord as error:
                raise HTTPException(404, str(error)) from None
            except InvalidTransition as error:
                raise HTTPException(409, str(error)) from None
            except ValidationError as error:
                detail = error.errors(include_input=False, include_context=False, include_url=False)
                raise HTTPException(422, detail=detail) from None

        return translate


def action_router(store: ActionStore) -> APIRouter:
    router = APIRouter(prefix="/api/restaurants/{restaurant_id}", tags=["Manager actions"], route_class=ActionRoute)

    @router.post("/decisions", status_code=201, responses={404: {"description": "Restaurant or recommendation not found"}})
    def decide(restaurant_id: str, body: DecisionInput) -> Decision:
        return store.decide(restaurant_id, body)

    @router.get("/decisions")
    def decisions(
        restaurant_id: str, issue_id: str | None = None, recommendation_id: str | None = None,
        limit: Limit = 25, offset: Offset = 0,
    ) -> list[Decision]:
        return store.decisions(restaurant_id, issue_id, recommendation_id, limit, offset)

    @router.get("/decisions/{decision_id}")
    def decision(restaurant_id: str, decision_id: str) -> Decision:
        return store.decision(restaurant_id, decision_id)

    @router.post("/actions", status_code=201, responses={409: {"description": "Decision cannot create actions"}})
    def create_action(restaurant_id: str, body: ActionInput) -> ActionRecord:
        return store.create_action(restaurant_id, body)

    @router.get("/actions")
    def actions(
        restaurant_id: str, issue_id: str | None = None, status: ImplementationStatus | None = None,
        limit: Limit = 25, offset: Offset = 0,
    ) -> list[ActionRecord]:
        return store.actions(restaurant_id, issue_id, status, False, limit, offset)

    @router.get("/actions/eligible")
    def eligible_actions(
        restaurant_id: str, issue_id: str | None = None, limit: Limit = 25, offset: Offset = 0,
    ) -> list[ActionRecord]:
        return store.actions(restaurant_id, issue_id, None, True, limit, offset)

    @router.get("/actions/{action_id}")
    def action(restaurant_id: str, action_id: str) -> ActionRecord:
        return store.action(restaurant_id, action_id)

    @router.patch("/actions/{action_id}", responses={409: {"description": "Invalid status transition"}})
    def update_action(restaurant_id: str, action_id: str, body: ActionPatch) -> ActionRecord:
        return store.update(restaurant_id, action_id, body)

    @router.get("/actions/{action_id}/history")
    def history(restaurant_id: str, action_id: str, limit: Limit = 25, offset: Offset = 0) -> list[ActionEvent]:
        return store.history(restaurant_id, action_id, limit, offset)

    @router.get("/actions/{action_id}/eligibility")
    def eligibility(restaurant_id: str, action_id: str) -> Eligibility:
        return follow_up_eligibility(store.action(restaurant_id, action_id))

    return router
