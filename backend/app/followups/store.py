import sqlite3
from datetime import UTC, date, datetime

from ..actions.contracts import ActionRecord, EvaluationAudit
from ..actions.store import ActionStore, InvalidTransition, MissingRecord
from ..operations.contracts import DiagnosisReport, Profile
from .calendar import local_date, next_after, next_date
from .contracts import DemoClock, Evaluation, Policy, PolicyInput, THRESHOLDS

SCHEMA = """
CREATE TABLE IF NOT EXISTS follow_up_review_ledger (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id TEXT NOT NULL UNIQUE REFERENCES reviews(review_id),
    store_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS follow_up_review_scope ON follow_up_review_ledger (store_id, sequence);
CREATE TRIGGER IF NOT EXISTS follow_up_record_import AFTER INSERT ON reviews BEGIN
    INSERT INTO follow_up_review_ledger (review_id, store_id) VALUES (NEW.review_id, NEW.store_id);
END;
CREATE TABLE IF NOT EXISTS follow_up_policies (
    restaurant_id TEXT PRIMARY KEY REFERENCES operating_profiles(profile_id),
    store_id TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS follow_up_evaluations (
    evaluation_id TEXT PRIMARY KEY,
    restaurant_id TEXT NOT NULL REFERENCES operating_profiles(profile_id),
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS follow_up_requests (
    restaurant_id TEXT NOT NULL REFERENCES operating_profiles(profile_id),
    request_id TEXT NOT NULL,
    evaluation_id TEXT NOT NULL REFERENCES follow_up_evaluations(evaluation_id),
    PRIMARY KEY (restaurant_id, request_id)
);
CREATE INDEX IF NOT EXISTS follow_up_evaluation_scope ON follow_up_evaluations (restaurant_id);
CREATE TABLE IF NOT EXISTS follow_up_demo_clock (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    simulated_date TEXT
);
"""


class FollowUpStore:
    def __init__(self, actions: ActionStore):
        self.actions = actions

    def initialize(self) -> None:
        with self.actions.connect() as db:
            db.executescript(SCHEMA)
            db.execute(
                """INSERT OR IGNORE INTO follow_up_review_ledger (review_id, store_id)
                   SELECT review_id, store_id FROM reviews
                   WHERE NOT EXISTS (SELECT 1 FROM follow_up_review_ledger l WHERE l.review_id = reviews.review_id)
                   ORDER BY rowid"""
            )

    @staticmethod
    def policy(db: sqlite3.Connection, restaurant: str) -> Policy:
        row = db.execute("SELECT payload FROM follow_up_policies WHERE restaurant_id = ?", (restaurant,)).fetchone()
        if row is None:
            raise MissingRecord("Configure follow-up preferences for this restaurant first.")
        return Policy.model_validate_json(row[0])

    @staticmethod
    def current_date(db: sqlite3.Connection, timezone: str, now: datetime) -> tuple[date, bool]:
        synthetic = bool(db.execute("SELECT synthetic FROM action_tracking_settings WHERE singleton = 1").fetchone()[0])
        row = db.execute("SELECT simulated_date FROM follow_up_demo_clock WHERE singleton = 1").fetchone() if synthetic else None
        return (date.fromisoformat(row[0]) if row and row[0] else local_date(now, timezone)), synthetic

    def update_clock(self, body: DemoClock) -> DemoClock:
        with self.actions.connect(write=True) as db:
            if not self.current_date(db, "UTC", datetime.now(UTC))[1]:
                raise InvalidTransition("The simulated clock is available only in a synthetic demo database.")
            db.execute(
                """INSERT INTO follow_up_demo_clock VALUES (1, ?) ON CONFLICT(singleton)
                   DO UPDATE SET simulated_date = excluded.simulated_date""",
                (body.simulated_date.isoformat() if body.simulated_date else None,),
            )
        return body

    def save_policy(self, restaurant: str, body: PolicyInput) -> Policy:
        now = datetime.now(UTC)
        with self.actions.connect(write=True) as db:
            self.actions.require_restaurant(db, restaurant)
            row = db.execute("SELECT payload FROM follow_up_policies WHERE restaurant_id = ?", (restaurant,)).fetchone()
            previous = Policy.model_validate_json(row[0]) if row else None
            if previous and body == PolicyInput.model_validate(previous.model_dump(include=set(PolicyInput.model_fields))):
                return previous
            if previous and previous.store_id != body.store_id:
                raise InvalidTransition("A configured store cannot be reassigned to a different follow-up stream.")
            owner = db.execute(
                "SELECT restaurant_id FROM follow_up_policies WHERE store_id = ? AND restaurant_id <> ?",
                (body.store_id, restaurant),
            ).fetchone()
            if owner:
                raise InvalidTransition("This review store is already assigned to another restaurant.")
            today, _ = self.current_date(db, body.timezone, now)
            schedule_changed = not previous or (
                previous.frequency != body.frequency or previous.timezone != body.timezone
            )
            checkpoint = previous.last_processed_review_checkpoint if previous else db.execute(
                "SELECT COALESCE(MAX(sequence), 0) FROM follow_up_review_ledger WHERE store_id = ?", (body.store_id,),
            ).fetchone()[0]
            threshold = THRESHOLDS.get(body.frequency)
            policy = Policy(
                **body.model_dump(), restaurant_id=restaurant, trigger_type="review" if threshold else "calendar",
                review_threshold=threshold, calendar_frequency=None if threshold else body.frequency,
                configured_at=previous.configured_at if previous else now, updated_at=now,
                last_successful_evaluation_at=previous.last_successful_evaluation_at if previous else None,
                last_processed_review_checkpoint=checkpoint,
                next_evaluation_date=next_date(today, body.frequency, today.day) if schedule_changed else previous.next_evaluation_date,
                anchor_day=today.day if schedule_changed else previous.anchor_day,
                revision=previous.revision + 1 if previous else 1,
            )
            self.write_policy(db, policy)
            return policy

    @staticmethod
    def write_policy(db: sqlite3.Connection, policy: Policy) -> None:
        db.execute(
            """INSERT INTO follow_up_policies VALUES (?, ?, ?) ON CONFLICT(restaurant_id)
               DO UPDATE SET payload = excluded.payload""",
            (policy.restaurant_id, policy.store_id, policy.model_dump_json()),
        )

    @staticmethod
    def pending(db: sqlite3.Connection, policy: Policy, today: date) -> list[tuple[int, str]]:
        pending = []
        rows = db.execute(
            """SELECT l.sequence, l.review_id, r.review_date FROM follow_up_review_ledger l
               JOIN reviews r ON r.review_id = l.review_id
               WHERE l.store_id = ? AND l.sequence > ? ORDER BY l.sequence""",
            (policy.store_id, policy.last_processed_review_checkpoint),
        )
        for sequence, review_id, review_date in rows:
            if review_date > today.isoformat():
                break  # Never advance past an earlier, future-dated entry.
            pending.append((sequence, review_id))
        return pending

    @staticmethod
    def action_records(db: sqlite3.Connection, restaurant: str) -> list[ActionRecord]:
        return [ActionRecord.model_validate_json(row[0]) for row in db.execute(
            "SELECT payload FROM improvement_actions WHERE restaurant_id = ? ORDER BY rowid", (restaurant,),
        )]

    @staticmethod
    def recent(db: sqlite3.Connection, restaurant: str, limit: int, offset: int = 0) -> list[Evaluation]:
        return [Evaluation.model_validate_json(row[0]) for row in db.execute(
            """SELECT payload FROM follow_up_evaluations WHERE restaurant_id = ?
               ORDER BY rowid DESC LIMIT ? OFFSET ?""", (restaurant, limit, offset),
        )]

    @staticmethod
    def find(db: sqlite3.Connection, restaurant: str, *, evaluation_id: str = "", request_id: str | None = None) -> Evaluation | None:
        row = db.execute(
            """SELECT payload FROM follow_up_evaluations WHERE restaurant_id = ?
               AND evaluation_id = COALESCE((
                   SELECT evaluation_id FROM follow_up_requests WHERE restaurant_id = ? AND request_id = ?
               ), ?)""", (restaurant, restaurant, request_id, evaluation_id),
        ).fetchone()
        return Evaluation.model_validate_json(row[0]) if row else None

    @staticmethod
    def profile(db: sqlite3.Connection, restaurant: str) -> Profile:
        return Profile.model_validate_json(db.execute(
            "SELECT payload FROM operating_profiles WHERE profile_id = ?", (restaurant,),
        ).fetchone()[0])

    @staticmethod
    def diagnosis(db: sqlite3.Connection, diagnosis_id: str) -> DiagnosisReport:
        return DiagnosisReport.model_validate_json(db.execute(
            "SELECT payload FROM diagnosis_reports WHERE diagnosis_id = ?", (diagnosis_id,),
        ).fetchone()[0])

    @staticmethod
    def bind_request(db: sqlite3.Connection, evaluation: Evaluation, request_id: str | None) -> None:
        if request_id:
            db.execute(
                "INSERT OR IGNORE INTO follow_up_requests VALUES (?, ?, ?)",
                (evaluation.restaurant_id, request_id, evaluation.evaluation_id),
            )

    def reuse(
        self, candidate: Evaluation, request_id: str | None, evaluation_id: str = "",
    ) -> Evaluation | None:
        with self.actions.connect(write=True) as db:
            existing = self.find(db, candidate.restaurant_id, evaluation_id=evaluation_id, request_id=request_id)
            if existing:
                self.check_request(existing, candidate.trigger, candidate.requested_action_id)
                self.bind_request(db, existing, request_id)
            return existing

    @staticmethod
    def check_request(existing: Evaluation, trigger: str, action_id: str | None) -> None:
        if existing.trigger != trigger or existing.requested_action_id != action_id:
            raise InvalidTransition("That request ID was used for a different evaluation request.")

    def persist(
        self, evaluation: Evaluation, policy: Policy, records: list[ActionRecord], request_id: str | None,
    ) -> Evaluation:
        restaurant = policy.restaurant_id
        with self.actions.connect(write=True) as db:
            existing = self.find(db, restaurant, evaluation_id=evaluation.evaluation_id, request_id=request_id)
            if existing:
                self.check_request(existing, evaluation.trigger, evaluation.requested_action_id)
                self.bind_request(db, existing, request_id)
                return existing
            if self.policy(db, restaurant) != policy or any(
                self.actions.action_for(db, restaurant, item.action_id) != item for item in records
            ):
                raise InvalidTransition("Follow-up preferences or actions changed. Refresh readiness and retry.")
            if self.current_date(db, policy.timezone, datetime.now(UTC))[0] != evaluation.as_of:
                raise InvalidTransition("The evaluation date changed. Refresh readiness and retry.")
            db.execute(
                "INSERT INTO follow_up_evaluations VALUES (?, ?, ?)",
                (evaluation.evaluation_id, restaurant, evaluation.model_dump_json()),
            )
            self.bind_request(db, evaluation, request_id)
            if evaluation.status == "evaluated":
                for record, result in zip(records, evaluation.actions, strict=True):
                    self.actions.append_event(db, record, "evaluation_recorded", [], EvaluationAudit(
                        evaluation_id=evaluation.evaluation_id, outcome=result.outcome,
                    ))
                updates = {"last_successful_evaluation_at": evaluation.created_at}
                if evaluation.trigger == "scheduled":
                    updates["last_processed_review_checkpoint"] = evaluation.review_checkpoint_after
                    if policy.next_evaluation_date:
                        updates["next_evaluation_date"] = next_after(
                            policy.next_evaluation_date, evaluation.as_of, policy.frequency, policy.anchor_day,
                        )
                self.write_policy(db, policy.model_copy(update=updates))
        return evaluation
