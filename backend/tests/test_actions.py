
import pytest
from fastapi.testclient import TestClient

from backend.app.actions.contracts import EvaluationAudit
from backend.app.actions.store import ActionStore, InvalidTransition
from backend.app.analysis.llm import LLMSettings
from backend.app.main import create_app

from test_analysis import add, run
from test_operations import generate, post

SETTINGS = LLMSettings(mode="mock")


def prepare(client):
    first = post(client, "/api/restaurant-profiles", restaurant_name="First restaurant")["profile_id"]
    second = post(client, "/api/restaurant-profiles", restaurant_name="Second restaurant")["profile_id"]
    add(client, ("test-store", "1", "2026-11-20", "Delivery was late."))
    run(client)
    report = post(client, "/api/diagnoses", store_id="test-store")
    cards = generate(client, report, {"profile_id": first})
    return f"/api/restaurants/{first}", f"/api/restaurants/{second}", cards


@pytest.fixture
def setup(tmp_path):
    with TestClient(create_app(tmp_path / "actions.sqlite", llm_settings=SETTINGS)) as client:
        root, other, cards = prepare(client)
        yield client, root, other, cards


def decide(client, root, card, status="Accepted", **kwargs):
    return post(client, f"{root}/decisions", recommendation_id=card["recommendation_id"],
                decision_status=status, decision_reason="Manager reviewed the evidence",
                decision_date="2026-11-30", **kwargs)


def create_action(client, root, decision, **kwargs):
    return post(client, f"{root}/actions", decision_id=decision["decision_id"], **kwargs)


def begin(client, endpoint):
    return client.patch(endpoint, json={
        "implementation_status": "In Progress", "actual_start_date": "2026-12-01",
        "actual_action_description": "Review handoff timestamps each shift", "responsible_owner": "Shift manager",
    })


def test_decisions_and_multiple_actions_same_issue(setup):
    client, root, _, cards = setup
    accepted = decide(client, root, cards[0])
    first = create_action(client, root, accepted)
    modify = decide(client, root, cards[0], "Modified", modified_action="Pilot during quieter shifts")
    second = create_action(client, root, modify)
    assert first["action_id"] != second["action_id"] and first["issue_id"] == second["issue_id"]
    assert first["implementation_status"] == second["implementation_status"] == "Planned"
    assert first["manager_decision"]["decision_status"] == "Accepted"
    assert second["manager_decision"]["modified_action"] == "Pilot during quieter shifts"
    assert second["original_recommendation"] == cards[0]
    assert second["actual_action_description"] is None
    assert second["evaluation_kpi"] == cards[0]["evaluation_kpi"]
    assert client.get(f"/api/recommendations/{cards[0]['recommendation_id']}").json() == cards[0]
    for status in ("Rejected", "Deferred"):
        decision = decide(client, root, cards[0], status)
        assert client.post(f"{root}/actions", json={"decision_id": decision["decision_id"]}).status_code == 409
    assert client.post(f"{root}/actions", json={"decision_id": modify["decision_id"]}).status_code == 409
    decisions = client.get(f"{root}/decisions", params={"issue_id": first["issue_id"]}).json()
    assert [d["decision_status"] for d in decisions] == ["Deferred", "Rejected", "Modified", "Accepted"]


def test_transition_dates_notes_and_follow_up_eligibility(setup):
    client, root, _, cards = setup
    decision = decide(client, root, cards[0])
    action = create_action(client, root, decision, planned_start_date="2026-12-01")
    assert client.get(f"{root}/actions/eligible").json() == []
    endpoint = f"{root}/actions/{action['action_id']}"
    assert client.get(f"{endpoint}/eligibility").json()["eligible"] is False
    assert client.patch(endpoint, json={"implementation_status": "Completed"}).status_code == 409
    assert client.patch(endpoint, json={"implementation_status": "In Progress"}).status_code == 422
    assert client.patch(endpoint, json={"planned_completion_date": "2026-11-20"}).status_code == 422
    assert client.patch(endpoint, json={"actual_start_date": "2026-12-01"}).status_code == 422
    assert client.patch(endpoint, json={"evaluation_scope": {"store_id": "other-store"}}).status_code == 422
    assert begin(client, endpoint).status_code == 200
    assert client.get(f"{endpoint}/eligibility").json()["eligible"] is True
    assert client.get(f"{root}/actions/eligible", params={"issue_id": action["issue_id"]}).json()[0]["action_id"] == action["action_id"]
    paused = client.patch(endpoint, json={"implementation_status": "Paused", "implementation_notes": "Pilot paused due to staffing."})
    assert paused.status_code == 200
    assert client.get(f"{root}/actions/eligible").json() == []
    assert client.patch(endpoint, json={"implementation_status": "In Progress", "actual_start_date": None}).status_code == 422
    assert client.patch(endpoint, json={"implementation_status": "In Progress"}).status_code == 200
    assert client.patch(endpoint, json={"implementation_status": "Completed", "actual_completion_date": "2026-11-30"}).status_code == 422
    assert client.patch(endpoint, json={"implementation_status": "Completed", "actual_completion_date": "2026-12-03"}).status_code == 200
    assert client.patch(endpoint, json={"implementation_status": "Cancelled"}).status_code == 409
    assert client.patch(endpoint, json={"implementation_notes": "Completed.", "implementation_evidence": ["Handoff log"]}).status_code == 200
    statuses = client.get(f"{root}/actions", params={"status": "Completed"}).json()
    assert len(statuses) == 1 and statuses[0]["implementation_notes"] == "Completed."
    history = client.get(f"{endpoint}/history").json()
    assert [event["snapshot"]["implementation_status"] for event in history] == [
        "Planned", "In Progress", "Paused", "In Progress", "Completed", "Completed",
    ]
    assert history[2]["snapshot"]["implementation_notes"] == "Pilot paused due to staffing."
    assert history[1]["snapshot"]["actual_action_description"] == "Review handoff timestamps each shift"
    assert history[-1]["changed_fields"] == ["implementation_evidence", "implementation_notes"]

    cancelled = create_action(client, root, decision)
    assert client.patch(f"{root}/actions/{cancelled['action_id']}", json={"implementation_status": "Cancelled"}).status_code == 200
    assert [item["action_id"] for item in client.get(f"{root}/actions/eligible").json()] == [action["action_id"]]


def test_restaurant_filters_block_cross_profile_access(setup):
    client, root, other, cards = setup
    decision = decide(client, root, cards[0])
    action = create_action(client, root, decision)
    assert client.post(f"{other}/decisions", json={
        "recommendation_id": cards[0]["recommendation_id"], "decision_status": "Accepted", "decision_reason": "test",
    }).status_code == 404
    assert client.get(f"{other}/decisions").json() == []
    assert client.get(f"{other}/decisions/{decision['decision_id']}").status_code == 404
    assert client.post(f"{other}/actions", json={"decision_id": decision["decision_id"]}).status_code == 404
    assert client.get(f"{other}/actions").json() == []
    endpoint = f"{other}/actions/{action['action_id']}"
    assert client.get(endpoint).status_code == 404
    assert client.get(f"{endpoint}/history").status_code == 404
    assert client.patch(endpoint, json={"implementation_notes": "tamper attempt"}).status_code == 404


def test_action_records_and_evaluation_audit_survive_restart(tmp_path):
    path = tmp_path / "persistence.sqlite"
    with TestClient(create_app(path, llm_settings=SETTINGS)) as client:
        root, _, cards = prepare(client)
        action = create_action(client, root, decide(client, root, cards[0]))
        endpoint = f"{root}/actions/{action['action_id']}"
        assert begin(client, endpoint).status_code == 200
    store = ActionStore(path)
    result = EvaluationAudit(evaluation_id="test-evaluation", outcome="Insufficient follow-up data")
    event = store.record_evaluation(action["restaurant_id"], action["action_id"], result)
    assert store.record_evaluation(action["restaurant_id"], action["action_id"], result) == event
    with pytest.raises(InvalidTransition):
        store.record_evaluation(action["restaurant_id"], action["action_id"], result.model_copy(update={"outcome": "Changed"}))
    with TestClient(create_app(path, llm_settings=SETTINGS)) as client:
        assert client.get(endpoint).json()["actual_start_date"] == "2026-12-01"
        history = client.get(f"{endpoint}/history").json()
        assert len(history) == 3 and history[-1]["evaluation_result"] == result.model_dump()
