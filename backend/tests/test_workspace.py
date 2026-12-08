from fastapi.testclient import TestClient

from backend.app.analysis.llm import LLMSettings
from backend.app.main import create_app

from test_analysis import add, run
from test_operations import post


def test_workspace_read_models_and_scoped_classified_search(tmp_path):
    settings = LLMSettings()
    with TestClient(create_app(tmp_path / "workspace.sqlite", llm_settings=settings)) as client:
        first = post(client, "/api/restaurant-profiles", restaurant_name="First")
        second = post(client, "/api/restaurant-profiles", restaurant_name="Second")
        assert [profile["profile_id"] for profile in client.get("/api/restaurant-profiles").json()] == [
            second["profile_id"], first["profile_id"],
        ]
        add(client,
            ("store-a", "1", "2026-11-20", "Delicious food but delivery was late."),
            ("store-a", "2", "2026-11-21", "The food was bland."),
            ("store-b", "3", "2026-11-20", "Delivery was late."),
        )
        workspace = client.get("/api/workspace").json()
        assert workspace == {
            "stores": ["store-a", "store-b"], "synthetic_demo": False, "simulated_date": None,
            "mode": "mock", "model": "reviewlens-keyword-mock",
        }
        assert client.get("/api/classified-reviews?status=pending").json()["total"] == 3
        run(client)
        query = {"store_id":"store-a", "search":"FOOD", "category":"Food Quality",
                 "sentiment":"negative", "status":"succeeded", "limit":1}
        filtered = client.get("/api/classified-reviews", params=query).json()
        assert filtered["total"] == 1 and filtered["items"][0]["review"]["source_review_id"] == "2"
        assert client.get("/api/classified-reviews", params=query | {"sentiment":"positive"}).json()["total"] == 1
        only_a = post(client, "/api/diagnoses", store_id="store-a")
        post(client, "/api/diagnoses", store_id="store-b")
        assert [item["diagnosis_id"] for item in client.get("/api/diagnoses?store_id=store-a").json()] == [
            only_a["diagnosis_id"],
        ]
