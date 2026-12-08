from datetime import date

import pytest
from fastapi.testclient import TestClient

from backend.app.analysis.llm import LLMSettings, ProviderError
from backend.app.followups.calendar import next_after, next_date
from backend.app.main import create_app

from test_actions import begin, create_action, decide, prepare
from test_analysis import add, run
from test_operations import post

SETTINGS = LLMSettings()


def policy(client, root, frequency="reviews_100", **changes):
    body = {"store_id": "test-store", "frequency": frequency, "minimum_sample": 1, **changes}
    response = client.put(f"{root}/follow-up/preferences", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def status(client, root):
    return client.get(f"{root}/follow-up/status").json()


def batch(client, start, count, *, store="test-store", text="Delivered on time.", day="2026-12-01"):
    add(client, *((store, str(i + 100), day, text) for i in range(start, start + count)))


def evaluate(client, root, mode="evaluate", **body):
    response = client.post(f"{root}/follow-up/{mode}", json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(("frequency", "threshold"), [("reviews_100", 100), ("reviews_200", 200)])
def test_review_boundaries_and_incomplete_analysis(tmp_path, frequency, threshold):
    with TestClient(create_app(tmp_path / "followups.sqlite", llm_settings=SETTINGS, synthetic_actions=True)) as client:
        root, other, cards = prepare(client)
        action = create_action(client, root, decide(client, root, cards[0]))
        assert begin(client, f"{root}/actions/{action['action_id']}").status_code == 200
        assert client.put("/api/demo/clock", json={"simulated_date": "2026-12-07"}).status_code == 200
        initial = policy(client, root, frequency)
        assert client.put(f"{other}/follow-up/preferences", json={
            "store_id": "test-store", "frequency": frequency,
        }).status_code == 409
        batch(client, 0, threshold - 1)
        batch(client, 1000, 1, store="another-store")
        response = client.post("/api/reviews/upload", files={"file": ("duplicates.csv",
            "source,store_id,source_review_id,review_date,review_text\n"
            "platform,test-store,100,2026-12-01,Duplicate\n"
            "platform,test-store,bad,invalid,Invalid\n", "text/csv")})
        assert response.json()["duplicates"] == 1 and response.json()["invalid"] == 1
        assert status(client, root)["accumulated_valid_reviews"] == threshold - 1
        assert status(client, root)["trigger_due"] is False
        assert status(client, root)["remaining_review_count"] == 1
        batch(client, threshold - 1, 1)
        progress = status(client, root)
        assert progress["trigger_due"] and progress["status"] == "Waiting for Analysis"
        failed = evaluate(client, root)
        assert failed["outcome"] == "Insufficient Data"
        assert failed["review_checkpoint_after"] == initial["last_processed_review_checkpoint"]
        assert evaluate(client, root)["evaluation_id"] == failed["evaluation_id"]
        run(client, store_id="test-store")
        assert status(client, root)["status"] == "Ready for Evaluation"
        result = evaluate(client, root, request_id="first-cycle")
        assert result["outcome"] == "Improved"
        assert result["actions"][0]["baseline"]["complaint_rate"] == 1.0
        assert result["actions"][0]["post"]["valid_reviews"] == threshold
        assert result["actions"][0]["change_pp"] == -100
        assert evaluate(client, root, request_id="first-cycle") == result
        assert client.get(f"{other}/evaluations/{result['evaluation_id']}").status_code == 404
        assert client.get(f"{root}/actions/{action['action_id']}/evaluations").status_code == 200
        assert client.get(f"{root}/evaluations/{result['evaluation_id']}/recommendations").json()["requires_manager_approval"]


def test_large_import_cycles_restart_and_frequency_change(tmp_path):
    db = tmp_path / "cycles.sqlite"
    with TestClient(create_app(db, llm_settings=SETTINGS, synthetic_actions=True)) as client:
        root, _, cards = prepare(client)
        action = create_action(client, root, decide(client, root, cards[0]))
        assert begin(client, f"{root}/actions/{action['action_id']}").status_code == 200
        client.put("/api/demo/clock", json={"simulated_date": "2026-12-07"})
        policy(client, root)
        batch(client, 0, 120)
        batch(client, 120, 85, text="Delivery was late.")
        run(client)
        first = evaluate(client, root)
        assert first["selected_review_count"] == 100
        assert status(client, root)["accumulated_valid_reviews"] == 105
        checkpoint = first["review_checkpoint_after"]
    with TestClient(create_app(db, llm_settings=SETTINGS)) as client:
        assert status(client, root)["as_of"] == "2026-12-07"
        changed = policy(client, root, "reviews_200")
        assert changed["last_processed_review_checkpoint"] == checkpoint
        assert status(client, root)["remaining_review_count"] == 95
        policy(client, root)
        second = evaluate(client, root)
        assert second["actions"][0]["previous_evaluation_id"] == first["evaluation_id"]
        assert second["actions"][0]["change_from_previous_pp"] == 80
        assert status(client, root)["accumulated_valid_reviews"] == 5
        assert len(client.get(f"{root}/evaluations").json()) == 2


@pytest.mark.parametrize(("frequency", "before", "due"), [
    ("weekly", "2026-02-06", "2026-02-07"),
    ("monthly", "2026-02-27", "2026-02-28"),
])
def test_calendar_readiness_and_unimplemented_action(tmp_path, frequency, before, due):
    with TestClient(create_app(tmp_path / "clock.sqlite", llm_settings=SETTINGS, synthetic_actions=True)) as client:
        root, _, cards = prepare(client)
        create_action(client, root, decide(client, root, cards[0]))
        assert client.put("/api/demo/clock", json={"simulated_date": "2026-01-31"}).status_code == 200
        assert policy(client, root, frequency, timezone="Asia/Hong_Kong")["next_evaluation_date"] == due
        client.put("/api/demo/clock", json={"simulated_date": before})
        assert status(client, root)["status"] == "Waiting for Scheduled Date"
        client.put("/api/demo/clock", json={"simulated_date": due})
        current = status(client, root)
        assert current["trigger_due"] and not current["sufficient_data"]
        assert current["status"] == "Waiting for Implementation"
        assert evaluate(client, root)["outcome"] == "Insufficient Data"
        assert status(client, root)["policy"]["next_evaluation_date"] == due


def test_month_end_and_leap_year():
    assert next_date(date(2028, 1, 31), "monthly", 31) == date(2028, 2, 29)
    assert next_date(date(2028, 2, 29), "monthly", 31) == date(2028, 3, 31)
    assert next_after(date(2026, 1, 31), date(2026, 2, 28), "monthly", 31) == date(2026, 3, 31)
    assert next_date(date(2026, 12, 31), "monthly", 31) == date(2027, 1, 31)


def test_manual_never_consumes_and_provider_failure_preserves_checkpoint(tmp_path, monkeypatch):
    with TestClient(create_app(tmp_path / "normal.sqlite", llm_settings=SETTINGS)) as normal:
        assert normal.put("/api/demo/clock", json={"simulated_date": "2026-12-07"}).status_code == 409
    with TestClient(create_app(tmp_path / "manual.sqlite", llm_settings=SETTINGS, synthetic_actions=True)) as client:
        root, _, cards = prepare(client)
        action = create_action(client, root, decide(client, root, cards[0], "Accepted"))
        assert begin(client, f"{root}/actions/{action['action_id']}").status_code == 200
        assert client.put("/api/demo/clock", json={"simulated_date": "2026-12-07"}).status_code == 200
        initial = policy(client, root, minimum_sample=2)
        # Use an actual post-action date available in the repository's demo comparison window.
        batch(client, 0, 100)
        run(client)
        insufficient = evaluate(client, root, "manual", action_id=action["action_id"])
        assert insufficient["actions"][0]["baseline"]["valid_reviews"] == 1
        assert insufficient["outcome"] == "Insufficient Data"
        policy(client, root)
        manual = evaluate(client, root, "manual", action_id=action["action_id"], request_id="manual-1")
        assert manual["status"] == "evaluated" and manual["trigger"] == "manual"
        assert manual["review_checkpoint_after"] == initial["last_processed_review_checkpoint"]
        alias = evaluate(client, root, "manual", action_id=action["action_id"], request_id="alias")
        assert alias["evaluation_id"] == manual["evaluation_id"]
        assert client.post(f"{root}/follow-up/evaluate", json={"request_id": "alias"}).status_code == 409
        assert status(client, root)["accumulated_valid_reviews"] == 100

        def fail(*args):
            raise ProviderError("Test provider declined.")
        monkeypatch.setattr("backend.app.followups.engine.interpret", fail)
        response = client.post(f"{root}/follow-up/evaluate", json={})
        assert response.status_code == 502
        assert status(client, root)["policy"]["last_processed_review_checkpoint"] == initial["last_processed_review_checkpoint"]


def test_outcomes_from_actual_reviews_and_zero_baseline(tmp_path):
    with TestClient(create_app(tmp_path / "outcomes.sqlite", llm_settings=SETTINGS, synthetic_actions=True)) as client:
        profile = post(client, "/api/restaurant-profiles", restaurant_name="Demo")["profile_id"]
        root = f"/api/restaurants/{profile}"
        add(client,
            ("test-store", "baseline-1", "2026-11-18", "Delivery was late."),
            ("test-store", "baseline-2", "2026-11-18", "Delicious."),
            # This diagnosis observes packaging complaints outside the metric baseline.
            ("test-store", "older", "2026-10-10", "The lid leaked."),
        )
        run(client)
        report = post(client, "/api/diagnoses", store_id="test-store")
        ids = {}
        for issue in report["issues"]:
            card = post(client, "/api/recommendations", diagnosis_id=report["diagnosis_id"], issue_id=issue["issue_id"])["items"][0]
            action = create_action(client, root, decide(client, root, card))
            assert begin(client, f"{root}/actions/{action['action_id']}").status_code == 200
            ids[issue["subcategory"]] = action["action_id"]
        client.put("/api/demo/clock", json={"simulated_date":"2026-12-07"})
        policy(client, root)
        batch(client, 0, 2, text="The lid leaked.")
        run(client)
        evaluation = evaluate(client, root, "manual")
        assert evaluation["outcome"] == "Mixed"
        reports = {item["action_id"]: item for item in evaluation["actions"]}
        assert reports[ids["late delivery"]]["outcome"] == "Improved"
        worse = reports[ids["leakage"]]
        assert worse["outcome"] == "Worsened" and worse["baseline"]["complaint_rate"] == 0
        assert worse["relative_change_percent"] is None

        # Equal ratios and a small change under a configurable threshold are descriptive, not statistical.
        policy(client, root, meaningful_change_pp=60)
        assert evaluate(client, root, "manual", action_id=ids["late delivery"])["outcome"] == "No Clear Change"


def test_original_group_snapshots_complete_engine_workflow(tmp_path):
    db = tmp_path / "demo_workflow.sqlite"
    with TestClient(create_app(db, llm_settings=SETTINGS, synthetic_actions=True)) as client:
        assert client.put("/api/demo/clock", json={"simulated_date":"2026-11-30"}).status_code == 200
        profile = post(client, "/api/restaurant-profiles", restaurant_name="Synthetic workflow")["profile_id"]
        root = f"/api/restaurants/{profile}"
        assert client.post("/api/reviews/sync", json={"snapshot":"baseline"}).json()["added"] == 100
        assert run(client)["succeeded"] == 100
        report = post(client, "/api/diagnoses", store_id="store-01", max_regular_issues=20)
        issue = next(issue for issue in report["issues"] if issue["subcategory"] == "late delivery")
        options = post(client, "/api/recommendations", diagnosis_id=report["diagnosis_id"],
                       issue_id=issue["issue_id"], profile_id=profile)["items"]
        action = create_action(client, root, decide(client, root, options[0]))
        endpoint = f"{root}/actions/{action['action_id']}"
        assert begin(client, endpoint).status_code == 200
        assert client.patch(endpoint, json={
            "implementation_status":"Completed", "actual_completion_date":"2026-12-03",
        }).status_code == 200
        policy(client, root, store_id="store-01", minimum_sample=30)
        assert client.post("/api/reviews/sync", json={"snapshot":"updated"}).json()["added"] == 100
        # Future-dated synthetic reviews remain pending until the demo date reaches them.
        assert status(client, root)["accumulated_valid_reviews"] == 0
        client.put("/api/demo/clock", json={"simulated_date":"2026-12-14"})
        result = run(client)
        assert result["cached"] == 100 and result["succeeded"] == 100
        evaluation = evaluate(client, root, request_id="class-demo-first")
        assert evaluation["advice_mode"] == "mock" and evaluation["synthetic_demo"]
        metrics = evaluation["actions"][0]
        assert metrics["baseline"]["valid_reviews"] == metrics["post"]["valid_reviews"] == 100
        assert metrics["change_pp"] == metrics["post"]["negative_reviews"] - metrics["baseline"]["negative_reviews"]
        assert client.post("/api/reviews/sync", json={"snapshot":"updated"}).json()["added"] == 0
        assert not status(client, root)["trigger_due"]
        assert evaluate(client, root, request_id="class-demo-first") == evaluation
        assert client.get(f"{endpoint}/history").json()[-1]["evaluation_result"]["evaluation_id"] == evaluation["evaluation_id"]


def test_calendar_success_and_phase5_live_advice_model(tmp_path, monkeypatch):
    from backend.app.analysis.classifier import MockClassifier
    from backend.app.analysis.llm import OpenAIClient
    from backend.app.followups.advice import interpret
    from backend.app.followups.contracts import FollowUpAdvice

    db = tmp_path / "calendar.sqlite"
    with TestClient(create_app(db, llm_settings=SETTINGS, synthetic_actions=True)) as client:
        root, _, cards = prepare(client)
        action = create_action(client, root, decide(client, root, cards[0]))
        assert begin(client, f"{root}/actions/{action['action_id']}").status_code == 200
        client.put("/api/demo/clock", json={"simulated_date":"2026-11-30"})
        assert policy(client, root, "monthly")["next_evaluation_date"] == "2026-12-30"
        batch(client, 0, 2)
        client.put("/api/demo/clock", json={"simulated_date":"2026-12-30"})

    profile_settings = LLMSettings(mode="live", model="gpt-5.6-luna", base_url="https://example.test/v1")
    monkeypatch.setattr("backend.app.main.load_settings", lambda: (profile_settings, "test-token"))
    calls = []

    def generate(self, task, payload, schema):
        from backend.app.followups.contracts import Evaluation

        assert schema is FollowUpAdvice
        assert self.settings.model == "gpt-5.6-luna"
        assert payload["actions_and_original_diagnoses"][0]["action"]["action_id"] == action["action_id"]
        calls.append(payload)
        return interpret(Evaluation.model_validate(payload["evaluation"]), {}, None).model_copy(
            update={"suggested_next_follow_up_frequency": "weekly"}
        )

    monkeypatch.setattr(OpenAIClient, "generate_structured", generate)
    with TestClient(create_app(db, classifier=MockClassifier())) as client:
        assert run(client)["succeeded"] == 3
        assert status(client, root)["status"] == "Ready for Evaluation"
        result = evaluate(client, root)
        assert result["advice_mode"] == "live" and result["advice_model"] == "gpt-5.6-luna"
        assert len(calls) == 1
        saved = status(client, root)["policy"]
        assert saved["frequency"] == "monthly" and saved["next_evaluation_date"] == "2027-01-30"
        assert client.post(f"{root}/follow-up/evaluate", json={}).status_code == 409


def test_late_preimplementation_import_does_not_block_fifo_forever(tmp_path):
    with TestClient(create_app(tmp_path / "fifo.sqlite", llm_settings=SETTINGS, synthetic_actions=True)) as client:
        root, _, cards = prepare(client)
        action = create_action(client, root, decide(client, root, cards[0]))
        assert begin(client, f"{root}/actions/{action['action_id']}").status_code == 200
        client.put("/api/demo/clock", json={"simulated_date":"2026-12-07"})
        initial = policy(client, root)
        batch(client, 0, 100, day="2026-11-25")
        run(client)
        assert status(client, root)["status"] == "Insufficient Data"
        failed = evaluate(client, root)
        assert failed["review_checkpoint_after"] == initial["last_processed_review_checkpoint"]
        batch(client, 100, 3)
        run(client)
        result = evaluate(client, root)
        assert result["selected_review_count"] == 101
        assert result["actions"][0]["post"]["valid_reviews"] == 1
        assert status(client, root)["accumulated_valid_reviews"] == 2
