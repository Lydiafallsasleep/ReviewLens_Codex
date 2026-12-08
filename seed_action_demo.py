"""Seed synthetic Phase 4 records into a new, separate SQLite database."""

import argparse
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.analysis.llm import LLMSettings
from backend.app.main import create_app
from backend.app.settings import DEFAULT_DB, database_path

REVIEWS = """source,store_id,source_review_id,review_date,review_text
phase4_demo,synthetic-store,pack-1,2026-11-20,The lid leaked.
phase4_demo,synthetic-store,pack-2,2026-11-21,The soup leaked.
phase4_demo,synthetic-store,order-1,2026-11-20,My order was missing a side.
phase4_demo,synthetic-store,order-2,2026-11-21,One item was missing.
phase4_demo,synthetic-store,delivery-1,2026-11-20,My delivery was late.
phase4_demo,synthetic-store,delivery-2,2026-11-21,The order arrived late.
"""

DEMO_ACTIONS = {
    "leakage": ("Trial a lid and fill check on soup orders.", "Packaging lead"),
    "missing items": ("Compare each order slip to the bag before sealing.", "Packing lead"),
    "late delivery": ("Record food-ready and pickup times on selected shifts.", "Shift lead"),
}


def checked(response, status: int):
    if response.status_code != status:
        raise RuntimeError(f"Demo seed failed at {response.request.url.path}: {response.text}")
    return response.json()


def seed(path: Path, group_baseline: bool = False) -> str:
    with TestClient(create_app(path, llm_settings=LLMSettings(mode="mock"), synthetic_actions=True)) as client:
        if group_baseline:
            checked(client.post("/api/reviews/sync", json={"snapshot": "baseline"}), 200)
            checked(client.put("/api/demo/clock", json={"simulated_date": "2026-11-30"}), 200)
        else:
            checked(client.post("/api/reviews/upload", files={"file": ("phase4_demo.csv", REVIEWS, "text/csv")}), 200)
        queued = checked(client.post("/api/analysis-runs", json={}), 202)
        run = checked(client.get(f"/api/analysis-runs/{queued['id']}"), 200)
        if run["status"] != "completed" or run["succeeded"] != (100 if group_baseline else 6):
            raise RuntimeError("Synthetic review analysis did not complete.")
        report = checked(client.post("/api/diagnoses", json={"max_regular_issues": 20}), 201)
        profile = checked(client.post("/api/restaurant-profiles", json={
            "restaurant_name": "Synthetic demonstration restaurant", "number_of_employees": 3,
        }), 201)
        restaurant_id = profile["profile_id"]
        root = f"/api/restaurants/{restaurant_id}"
        issues = [item for item in report["issues"] if item["subcategory"] in DEMO_ACTIONS]
        if len(issues) != len(DEMO_ACTIONS):
            raise RuntimeError("Synthetic data did not produce all expected action categories.")
        for issue in issues:
            description, owner = DEMO_ACTIONS[issue["subcategory"]]
            cards = checked(client.post("/api/recommendations", json={
                "diagnosis_id": report["diagnosis_id"], "issue_id": issue["issue_id"], "profile_id": restaurant_id,
            }), 201)["items"]
            decision = checked(client.post(f"{root}/decisions", json={
                "recommendation_id": cards[0]["recommendation_id"], "decision_status": "Modified",
                "decision_reason": "Synthetic classroom demonstration", "modified_action": description,
                "decision_date": "2026-11-30",
            }), 201)
            action = checked(client.post(f"{root}/actions", json={
                "decision_id": decision["decision_id"], "responsible_owner": owner,
                "planned_start_date": "2026-12-01", "planned_completion_date": "2026-12-07",
                "planned_review_date": "2026-12-14",
            }), 201)
            endpoint = f"{root}/actions/{action['action_id']}"
            checked(client.patch(endpoint, json={
                "implementation_status": "In Progress", "actual_start_date": "2026-12-01",
                "actual_action_description": description, "implementation_notes": "Synthetic record.",
            }), 200)
            checked(client.patch(endpoint, json={
                "implementation_status": "Completed", "actual_completion_date": "2026-12-07",
            }), 200)
    return restaurant_id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="New demo database path. Existing databases are refused.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--group-baseline", action="store_true", help="Use the original 100 synthetic baseline reviews.")
    mode.add_argument("--empty", action="store_true", help="Initialize a fresh synthetic workspace without preloaded records.")
    args = parser.parse_args()
    path = database_path(args.db)
    if path in {database_path(None), DEFAULT_DB}:
        parser.error("Use a separate path from the normal application database.")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.touch(exist_ok=False)
    except FileExistsError:
        parser.error(f"Demo database path already exists: {path}")
    try:
        if args.empty:
            with TestClient(create_app(path, llm_settings=LLMSettings(mode="mock"), synthetic_actions=True)):
                pass
            restaurant_id = None
        else:
            restaurant_id = seed(path, args.group_baseline)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    print(f"Synthetic demo database: {path}")
    if restaurant_id is not None:
        print(f"Demo restaurant ID: {restaurant_id}")


if __name__ == "__main__":
    main()
