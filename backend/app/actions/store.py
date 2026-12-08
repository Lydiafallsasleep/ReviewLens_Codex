import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from ..operations.contracts import Recommendation
from .contracts import (
    ActionEvent, ActionInput, ActionPatch, ActionRecord, Decision, DecisionInput, DecisionStatus,
    EvaluationAudit, ImplementationStatus,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS action_tracking_settings (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    synthetic INTEGER NOT NULL CHECK (synthetic IN (0, 1))
);

CREATE TABLE IF NOT EXISTS manager_decisions (
    decision_id TEXT PRIMARY KEY,
    recommendation_id TEXT NOT NULL REFERENCES operational_recommendations(recommendation_id),
    issue_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL REFERENCES operating_profiles(profile_id),
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS manager_decisions_scope
ON manager_decisions (restaurant_id, recommendation_id, issue_id);

CREATE TABLE IF NOT EXISTS improvement_actions (
    action_id TEXT PRIMARY KEY,
    decision_id TEXT NOT NULL REFERENCES manager_decisions(decision_id),
    recommendation_id TEXT NOT NULL REFERENCES operational_recommendations(recommendation_id),
    issue_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL REFERENCES operating_profiles(profile_id),
    status TEXT NOT NULL CHECK (status IN ('Planned', 'In Progress', 'Completed', 'Paused', 'Cancelled')),
    actual_start_date TEXT,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS improvement_actions_scope
ON improvement_actions (restaurant_id, status, issue_id);

CREATE TABLE IF NOT EXISTS improvement_action_events (
    event_id INTEGER PRIMARY KEY,
    action_id TEXT NOT NULL REFERENCES improvement_actions(action_id),
    evaluation_id TEXT,
    payload TEXT NOT NULL,
    UNIQUE (action_id, evaluation_id)
);
CREATE INDEX IF NOT EXISTS improvement_action_events_action
ON improvement_action_events (action_id, event_id);
"""

Status = ImplementationStatus
TRANSITIONS = {
    Status.planned: {Status.in_progress, Status.cancelled},
    Status.in_progress: {Status.completed, Status.paused, Status.cancelled},
    Status.paused: {Status.in_progress, Status.cancelled},
    Status.completed: set(),
    Status.cancelled: set(),
}


class MissingRecord(Exception):
    pass


class InvalidTransition(Exception):
    pass


class ActionStore:
    def __init__(self, path: Path, synthetic: bool = False):
        self.path = path
        self.synthetic = synthetic

    @contextmanager
    def connect(self, *, write: bool = False):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db

    def initialize(self) -> None:
        with self.connect() as db:
            db.executescript(SCHEMA)
            db.execute("INSERT OR IGNORE INTO action_tracking_settings VALUES (1, ?)", (self.synthetic,))
            self.synthetic = bool(db.execute("SELECT synthetic FROM action_tracking_settings WHERE singleton = 1").fetchone()[0])

    @staticmethod
    def require_restaurant(db: sqlite3.Connection, restaurant: str) -> None:
        if not db.execute("SELECT 1 FROM operating_profiles WHERE profile_id = ?", (restaurant,)).fetchone():
            raise MissingRecord("Restaurant profile not found.")

    @staticmethod
    def recommendation_for(db: sqlite3.Connection, restaurant: str, recommendation_id: str) -> Recommendation:
        row = db.execute(
            """SELECT payload FROM operational_recommendations
               WHERE recommendation_id = ? AND (profile_id IS NULL OR profile_id = ?)""",
            (recommendation_id, restaurant),
        ).fetchone()
        if row is None:
            raise MissingRecord("Recommendation not found for this restaurant.")
        return Recommendation.model_validate_json(row[0])

    def decide(self, restaurant: str, body: DecisionInput) -> Decision:
        timestamp = datetime.now(UTC)
        with self.connect(write=True) as db:
            self.require_restaurant(db, restaurant)
            recommendation = self.recommendation_for(db, restaurant, body.recommendation_id)
            decision = Decision(
                **body.model_dump(exclude={"decision_date"}), decision_id=uuid4().hex,
                issue_id=recommendation.issue_id, restaurant_id=restaurant,
                decision_date=body.decision_date or timestamp.date(), created_at=timestamp,
            )
            db.execute(
                "INSERT INTO manager_decisions VALUES (?, ?, ?, ?, ?)",
                (decision.decision_id, decision.recommendation_id, decision.issue_id,
                 restaurant, decision.model_dump_json()),
            )
        return decision

    def decisions(
        self, restaurant: str, issue_id: str | None, recommendation_id: str | None, limit: int, offset: int,
    ) -> list[Decision]:
        with self.connect() as db:
            self.require_restaurant(db, restaurant)
            rows = db.execute(
                """SELECT payload FROM manager_decisions WHERE restaurant_id = ?
                   AND (? IS NULL OR issue_id = ?) AND (? IS NULL OR recommendation_id = ?)
                   ORDER BY rowid DESC LIMIT ? OFFSET ?""",
                (restaurant, issue_id, issue_id, recommendation_id, recommendation_id, limit, offset),
            )
            return [Decision.model_validate_json(row[0]) for row in rows]

    @staticmethod
    def decision_for(db: sqlite3.Connection, restaurant: str, decision_id: str) -> Decision:
        row = db.execute(
            "SELECT payload FROM manager_decisions WHERE restaurant_id = ? AND decision_id = ?",
            (restaurant, decision_id),
        ).fetchone()
        if not row:
            raise MissingRecord("Decision not found for this restaurant.")
        return Decision.model_validate_json(row[0])

    def decision(self, restaurant: str, decision_id: str) -> Decision:
        with self.connect() as db:
            return self.decision_for(db, restaurant, decision_id)

    @staticmethod
    def append_event(
        db: sqlite3.Connection, action: ActionRecord, event_type: str,
        changed_fields: list[str], evaluation: EvaluationAudit | None = None,
    ) -> ActionEvent:
        event = ActionEvent(
            action_id=action.action_id, event_type=event_type, created_at=datetime.now(UTC),
            changed_fields=changed_fields, snapshot=action, evaluation_result=evaluation,
        )
        db.execute(
            "INSERT INTO improvement_action_events (action_id, evaluation_id, payload) VALUES (?, ?, ?)",
            (action.action_id, evaluation.evaluation_id if evaluation else None, event.model_dump_json()),
        )
        return event

    def create_action(self, restaurant: str, body: ActionInput) -> ActionRecord:
        timestamp = datetime.now(UTC)
        with self.connect(write=True) as db:
            decision = self.decision_for(db, restaurant, body.decision_id)
            if decision.decision_status not in {DecisionStatus.accepted, DecisionStatus.modified}:
                raise InvalidTransition("Only Accepted or Modified decisions can create actions.")
            latest = db.execute(
                """SELECT decision_id FROM manager_decisions WHERE restaurant_id = ? AND recommendation_id = ?
                   ORDER BY rowid DESC LIMIT 1""", (restaurant, decision.recommendation_id),
            ).fetchone()[0]
            if latest != decision.decision_id:
                raise InvalidTransition("Use the latest manager decision for this recommendation.")
            recommendation = self.recommendation_for(db, restaurant, decision.recommendation_id)
            fields = body.model_dump(exclude={"decision_id"})
            fields["evaluation_kpi"] = body.evaluation_kpi or recommendation.evaluation_kpi
            fields["evaluation_scope"] = body.evaluation_scope or recommendation.evaluation_scope
            action = ActionRecord(
                **fields, action_id=uuid4().hex, recommendation_id=recommendation.recommendation_id,
                issue_id=recommendation.issue_id, restaurant_id=restaurant, original_recommendation=recommendation,
                manager_decision=decision, implementation_status=Status.planned, synthetic=self.synthetic,
                created_at=timestamp, updated_at=timestamp,
            )
            db.execute(
                """INSERT INTO improvement_actions
                   (action_id, decision_id, recommendation_id, issue_id, restaurant_id, status, actual_start_date, payload)
                   VALUES (?, ?, ?, ?, ?, ?, NULL, ?)""",
                (action.action_id, decision.decision_id, action.recommendation_id, action.issue_id,
                 restaurant, action.implementation_status, action.model_dump_json()),
            )
            self.append_event(db, action, "created", [])
        return action

    @staticmethod
    def action_for(db: sqlite3.Connection, restaurant: str, action_id: str) -> ActionRecord:
        row = db.execute(
            "SELECT payload FROM improvement_actions WHERE restaurant_id = ? AND action_id = ?",
            (restaurant, action_id),
        ).fetchone()
        if not row:
            raise MissingRecord("Action not found for this restaurant.")
        return ActionRecord.model_validate_json(row[0])

    def action(self, restaurant: str, action_id: str) -> ActionRecord:
        with self.connect() as db:
            return self.action_for(db, restaurant, action_id)

    def update(self, restaurant: str, action_id: str, body: ActionPatch) -> ActionRecord:
        with self.connect(write=True) as db:
            original = self.action_for(db, restaurant, action_id)
            current = original.model_dump()
            changes = {
                field: value for field, value in body.model_dump(exclude_unset=True).items()
                if value != current[field]
            }
            if not changes:
                return original
            target = changes.get("implementation_status", original.implementation_status)
            if target != original.implementation_status and target not in TRANSITIONS[original.implementation_status]:
                raise InvalidTransition(f"Cannot change {original.implementation_status.value} to {target.value}.")
            updated = ActionRecord.model_validate(current | changes | {"updated_at": datetime.now(UTC)})
            db.execute(
                "UPDATE improvement_actions SET status = ?, actual_start_date = ?, payload = ? WHERE action_id = ?",
                (updated.implementation_status,
                 updated.actual_start_date.isoformat() if updated.actual_start_date else None,
                 updated.model_dump_json(), action_id),
            )
            self.append_event(db, updated, "updated", sorted(changes))
            return updated

    def actions(
        self, restaurant: str, issue_id: str | None, status: Status | None,
        eligible_only: bool, limit: int, offset: int,
    ) -> list[ActionRecord]:
        with self.connect() as db:
            self.require_restaurant(db, restaurant)
            rows = db.execute(
                """SELECT payload FROM improvement_actions WHERE restaurant_id = ?
                   AND (? IS NULL OR issue_id = ?) AND (? IS NULL OR status = ?)
                   AND (NOT ? OR (actual_start_date IS NOT NULL AND status IN ('In Progress', 'Completed')))
                   ORDER BY rowid DESC LIMIT ? OFFSET ?""",
                (restaurant, issue_id, issue_id, status, status, eligible_only, limit, offset),
            )
            return [ActionRecord.model_validate_json(row[0]) for row in rows]

    def history(self, restaurant: str, action_id: str, limit: int, offset: int) -> list[ActionEvent]:
        with self.connect() as db:
            self.action_for(db, restaurant, action_id)
            rows = db.execute(
                """SELECT payload FROM improvement_action_events WHERE action_id = ?
                   ORDER BY event_id LIMIT ? OFFSET ?""", (action_id, limit, offset),
            )
            return [ActionEvent.model_validate_json(row[0]) for row in rows]

    def record_evaluation(self, restaurant: str, action_id: str, result: EvaluationAudit) -> ActionEvent:
        """Append an immutable result from the future evaluator; retries reuse the same event."""
        with self.connect(write=True) as db:
            action = self.action_for(db, restaurant, action_id)
            row = db.execute(
                "SELECT payload FROM improvement_action_events WHERE action_id = ? AND evaluation_id = ?",
                (action_id, result.evaluation_id),
            ).fetchone()
            if row:
                event = ActionEvent.model_validate_json(row[0])
                if event.evaluation_result != result:
                    raise InvalidTransition("An evaluation with that ID is already recorded.")
                return event
            return self.append_event(db, action, "evaluation_recorded", [], evaluation=result)
