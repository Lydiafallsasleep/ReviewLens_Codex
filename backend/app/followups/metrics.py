from datetime import date, timedelta
from fractions import Fraction

from ..actions.contracts import ActionRecord
from ..analysis.contracts import Classification
from ..operations.contracts import DiagnosedIssue
from .contracts import ActionResult, Metrics, Outcome, Policy


def windows(action: ActionRecord, policy: Policy, today: date) -> tuple[date, date, date]:
    start = action.actual_start_date
    baseline_start = start - timedelta(days=min(policy.baseline_days, start.toordinal() - 1))
    post_end = today
    # Phase 4 defaults to the original diagnosis window, which is often entirely before implementation.
    scope = action.evaluation_scope
    original = action.original_recommendation.evaluation_scope
    if scope.start_date is not None and scope.start_date != original.start_date:
        baseline_start = max(baseline_start, scope.start_date)
        start = max(start, scope.start_date)
    if scope.end_date is not None and scope.end_date != original.end_date:
        post_end = min(post_end, scope.end_date)
    return baseline_start, start, post_end


def in_post(row: Classification, action: ActionRecord, policy: Policy, today: date) -> bool:
    _, start, end = windows(action, policy, today)
    return start <= row.review.review_date <= end


def calculate_period(rows: list[Classification], issue: DiagnosedIssue, start: date, end: date) -> Metrics:
    analyzed = [row for row in rows if row.status == "succeeded"]
    negative = sum(any(
        aspect.sentiment == "negative" and aspect.category == issue.category and aspect.subcategory == issue.subcategory
        for aspect in row.aspects
    ) for row in analyzed)
    return Metrics(
        start_date=start, end_date=end, valid_reviews=len(rows), analyzed_reviews=len(analyzed),
        coverage=len(analyzed) / len(rows) if rows else None, negative_reviews=negative,
        complaint_rate=negative / len(rows) if rows and len(rows) == len(analyzed) else None,
    )


def calculate(
    action: ActionRecord, issue: DiagnosedIssue, policy: Policy, today: date,
    all_rows: list[Classification], selected: list[Classification],
) -> ActionResult:
    baseline_start, post_start, post_end = windows(action, policy, today)
    baseline_end = action.actual_start_date - timedelta(days=min(1, action.actual_start_date.toordinal() - 1))
    selected_post = [row for row in selected if post_start <= row.review.review_date <= post_end]
    if selected_post:
        post_end = max(row.review.review_date for row in selected_post)
    baseline = calculate_period(
        [row for row in all_rows if baseline_start <= row.review.review_date < action.actual_start_date],
        issue, baseline_start, baseline_end,
    )
    post = calculate_period(selected_post, issue, post_start, max(post_end, post_start))
    limitations = ["Review data cannot reliably identify product-level scope. This comparison is store- and issue-level.",
                   "Observed changes do not establish causation. Volume, concurrent actions and seasonality may affect the results."]
    if baseline.valid_reviews != post.valid_reviews:
        limitations.append("Baseline and post-implementation sample sizes differ.")
    outcome: Outcome = "Insufficient Data"
    change = relative = None
    if min(baseline.valid_reviews, post.valid_reviews) < policy.minimum_sample:
        limitations.append(f"Both comparison periods require at least {policy.minimum_sample} reviews.")
    if any(window.valid_reviews and window.coverage != 1 for window in (baseline, post)):
        limitations.append("Both comparison periods require complete classification coverage.")
    if (min(baseline.valid_reviews, post.valid_reviews) >= policy.minimum_sample
            and baseline.complaint_rate is not None and post.complaint_rate is not None):
        before = Fraction(baseline.negative_reviews, baseline.valid_reviews)
        after = Fraction(post.negative_reviews, post.valid_reviews)
        points = (after - before) * 100
        threshold = Fraction(str(policy.meaningful_change_pp))
        change = float(points)
        relative = float(points / before) if before else None
        outcome = "Improved" if points <= -threshold else "Worsened" if points >= threshold else "No Clear Change"
        if not before:
            limitations.append("Relative change is undefined because the baseline complaint rate is zero.")
    return ActionResult(
        action_id=action.action_id, issue_id=action.issue_id, recommendation_id=action.recommendation_id,
        actual_start_date=action.actual_start_date, baseline=baseline, post=post, change_pp=change,
        relative_change_percent=relative, outcome=outcome, limitations=limitations,
    )


def aggregate(results: list[ActionResult]) -> Outcome:
    outcomes = {result.outcome for result in results}
    if not outcomes or "Insufficient Data" in outcomes:
        return "Insufficient Data"
    if {"Improved", "Worsened"} <= outcomes:
        return "Mixed"
    if "Worsened" in outcomes:
        return "Worsened"
    if "Improved" in outcomes:
        return "Improved"
    return "No Clear Change"
