import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime

from ..actions.contracts import ActionRecord, follow_up_eligibility
from ..actions.store import InvalidTransition, MissingRecord
from ..analysis.contracts import PROMPT_VERSION, Classification, Scope
from ..analysis.llm import OpenAIClient, ProviderError
from ..analysis.metrics import coverage, rank
from ..analysis.store import AnalysisStore
from .advice import interpret
from .contracts import ActionResult, Evaluation, Progress, RunInput, Trigger
from .metrics import aggregate, calculate, in_post
from .store import FollowUpStore


@dataclass
class Snapshot:
    progress: Progress
    records: list[ActionRecord]
    results: list[ActionResult]
    context: dict
    checkpoint: int
    review_ids: list[str]


class FollowUpEngine:
    def __init__(self, store: FollowUpStore, analysis: AnalysisStore, client: OpenAIClient | None):
        self.store = store
        self.analysis = analysis
        self.client = client

    def inspect(self, restaurant: str, *, manual: bool = False, action_id: str | None = None) -> Snapshot:
        now = datetime.now(UTC)
        with self.analysis.connect() as db:
            db.execute("BEGIN")
            policy = self.store.policy(db, restaurant)
            today, demo = self.store.current_date(db, policy.timezone, now)
            rows, _ = self.analysis.select(Scope(store_id=policy.store_id, end_date=today), connection=db)
            by_review = {row.review.review_id: row for row in rows}
            pending = self.store.pending(db, policy, today)
            candidates = self.store.action_records(db, restaurant)
            if action_id and not any(action.action_id == action_id for action in candidates):
                raise MissingRecord("Action not found for this restaurant.")
            records = [
                action for action in candidates if follow_up_eligibility(action).eligible
                and action.actual_start_date <= today and action.evaluation_scope.store_id in (None, policy.store_id)
                and (action_id is None or action.action_id == action_id)
            ]
            threshold = policy.review_threshold
            due = policy.enabled and (
                len(pending) >= threshold if threshold is not None else today >= policy.next_evaluation_date
            )
            remaining = max(0, threshold - len(pending)) if threshold else None
            if manual or threshold is None:
                batch = pending
            else:
                # Preserve FIFO order. Extend only when the first threshold batch cannot supply enough
                # post-start reviews for an action; never skip or discard any remaining entries.
                counts = [0] * len(records)
                size = 0
                for _, review_id in pending:
                    size += 1
                    row = by_review[review_id]
                    for index, record in enumerate(records):
                        counts[index] += in_post(row, record, policy, today)
                    if size >= threshold and all(count >= policy.minimum_sample for count in counts):
                        break
                batch = pending[:size]

            selected = rows if manual else [by_review[review_id] for _, review_id in batch]
            history = self.store.recent(db, restaurant, limit=-1)
            findings = []
            current_results = []
            for record in records:
                diagnosis = self.store.diagnosis(db, record.original_recommendation.diagnosis_id)
                issue = next(issue for issue in diagnosis.issues if issue.issue_id == record.issue_id)
                result = calculate(record, issue, policy, today, rows, selected)
                current_results.append(self.with_previous(result, history, policy.store_id) if result.outcome != "Insufficient Data" else result)
                findings.append({
                    "diagnosis": issue.model_dump(mode="json", exclude={"supporting_review_ids", "supporting_evidence"})
                    | {"supporting_evidence": [item.model_dump(mode="json") for item in issue.supporting_evidence[:5]]},
                    "action": record.model_dump(mode="json"),
                })
            profile = self.store.profile(db, restaurant)
        sufficient = aggregate(current_results) != "Insufficient Data"
        if not policy.enabled and not manual:
            state, reasons = "Disabled", ["Follow-up scheduling is disabled."]
        elif not due and not manual:
            if policy.last_successful_evaluation_at and not pending:
                state, reasons = "Evaluated", ["Waiting for the next configured trigger."]
            elif threshold:
                state, reasons = "Waiting for Reviews", [f"{remaining} more valid reviews are required."]
            else:
                state, reasons = "Waiting for Scheduled Date", ["The next scheduled date has not arrived."]
        elif not records:
            state, reasons = "Waiting for Implementation", ["Record an actual start for an in-progress or completed action in this store."]
        elif sufficient:
            state, reasons = "Ready for Evaluation", []
        else:
            incomplete = any(
                period.valid_reviews and period.coverage != 1
                for result in current_results for period in (result.baseline, result.post)
            )
            state = "Waiting for Analysis" if incomplete else "Insufficient Data"
            reasons = ["Classify the remaining reviews in the comparison windows."] if incomplete else [
                f"Every eligible action needs {policy.minimum_sample} reviews in both periods."
            ]
        progress = Progress(
            policy=policy, as_of=today, synthetic_demo=demo, accumulated_valid_reviews=len(pending),
            analyzed_new_reviews=sum(by_review[id].status == "succeeded" for _, id in pending),
            selected_batch_size=len(selected), remaining_review_count=remaining,
            eligible_action_ids=[record.action_id for record in records], trigger_due=due,
            sufficient_data=sufficient, status=state, reasons=reasons,
        )
        context = {
            "actions_and_original_diagnoses": findings,
            "current_operating_profile": profile.model_dump(mode="json", exclude={"restaurant_name"}),
            "previous_cycles": [item.model_dump(mode="json") for item in history[:3]],
            "observed_issues": [
                {"category": issue.category, "subcategory": issue.subcategory, "complaint_rate": issue.complaint_rate.model_dump()}
                for issue in rank(selected, coverage(selected))
            ],
        }
        checkpoint = batch[-1][0] if batch else policy.last_processed_review_checkpoint
        return Snapshot(progress, records, current_results, context, checkpoint, [row.review.review_id for row in selected])

    def with_previous(self, result: ActionResult, history: list[Evaluation], store_id: str) -> ActionResult:
        comparable = []
        for evaluation in history:
            if (
                evaluation.status != "evaluated" or evaluation.store_id != store_id
                or evaluation.classification_model != self.analysis.model
                or evaluation.classification_mode != self.analysis.mode
                or evaluation.prompt_version != PROMPT_VERSION
            ):
                continue
            previous = next((item for item in evaluation.actions if item.action_id == result.action_id
                             and item.actual_start_date == result.actual_start_date
                             and item.baseline.start_date == result.baseline.start_date
                             and item.post.start_date == result.post.start_date), None)
            if previous and previous.post.complaint_rate is not None:
                comparable.append((evaluation, previous))
        if not comparable or result.post.complaint_rate is None:
            return result
        latest, previous = comparable[0]
        first, original = comparable[-1]
        return result.model_copy(update={
            "original_evaluation_id": first.evaluation_id, "original_baseline": original.baseline,
            "previous_evaluation_id": latest.evaluation_id, "previous_post": previous.post,
            "change_from_previous_pp": (result.post.complaint_rate - previous.post.complaint_rate) * 100,
        })

    def run(self, restaurant: str, trigger: Trigger, body: RunInput) -> Evaluation:
        if body.request_id:
            with self.store.actions.connect() as db:
                existing = self.store.find(db, restaurant, request_id=body.request_id)
                if existing:
                    self.store.check_request(existing, trigger, body.action_id)
                    return existing
        manual = trigger == "manual"
        if not manual and body.action_id:
            raise InvalidTransition("Select an individual action only for manual evaluations.")
        snapshot = self.inspect(restaurant, manual=manual, action_id=body.action_id)
        progress = snapshot.progress
        policy = progress.policy
        if not manual and not progress.trigger_due:
            raise InvalidTransition(progress.reasons[0])
        outcome = aggregate(snapshot.results)
        fingerprint = {
            "restaurant": restaurant, "trigger": trigger, "policy_revision": policy.revision,
            "due_date": policy.next_evaluation_date if not manual else None,
            "checkpoint": policy.last_processed_review_checkpoint if not manual else None,
            "as_of": progress.as_of, "action_filter": body.action_id, "reviews": snapshot.review_ids,
            "action_updates": [record.updated_at for record in snapshot.records],
            "profile_updated_at": snapshot.context["current_operating_profile"]["updated_at"],
            "actions": [item.model_dump(exclude={"original_evaluation_id", "original_baseline", "previous_evaluation_id",
                                                   "previous_post", "change_from_previous_pp"})
                        for item in snapshot.results], "analysis": self.analysis.key,
        }
        evaluation_id = hashlib.sha256(json.dumps(fingerprint, sort_keys=True, default=str).encode()).hexdigest()
        limitations = [
            "Complaint-rate changes are descriptive and do not establish causation.",
            "Review text does not reliably identify product-level scope.",
        ]
        if not progress.sufficient_data:
            limitations.extend(progress.reasons)
        evaluation = Evaluation(
            evaluation_id=evaluation_id, restaurant_id=restaurant, store_id=policy.store_id, trigger=trigger,
            requested_action_id=body.action_id,
            frequency=policy.frequency, as_of=progress.as_of, synthetic_demo=progress.synthetic_demo,
            created_at=datetime.now(UTC), status="evaluated" if progress.sufficient_data else "insufficient_data",
            outcome=outcome, review_checkpoint_before=policy.last_processed_review_checkpoint,
            review_checkpoint_after=snapshot.checkpoint if progress.sufficient_data and not manual else policy.last_processed_review_checkpoint,
            selected_review_count=progress.selected_batch_size, classification_mode=self.analysis.mode,
            classification_model=self.analysis.model, prompt_version=PROMPT_VERSION,
            policy_revision=policy.revision, actions=snapshot.results, limitations=limitations,
        )
        if existing := self.store.reuse(evaluation, body.request_id, evaluation_id):
            return existing
        if progress.sufficient_data:
            if self.client and (error := self.client.settings.configuration_error(self.client.api_key)):
                raise ProviderError(error)
            evaluation = evaluation.model_copy(update={
                "advice": interpret(evaluation, snapshot.context, self.client),
                "advice_mode": "live" if self.client else "mock",
                "advice_model": self.client.settings.model if self.client else "deterministic-follow-up",
            })
        return self.store.persist(evaluation, policy, snapshot.records, body.request_id)
