from collections import Counter, defaultdict

from .contracts import PROMPT_VERSION, Aspect, Classification, Coverage, Issue, Rate, Summary, Trend


def coverage(rows: list[Classification]) -> Coverage:
    total = len(rows)
    states = Counter(row.status for row in rows)
    analyzed = states["succeeded"]
    return Coverage(
        valid_reviews=total, analyzed_reviews=analyzed, failed_reviews=states["failed"],
        pending_reviews=states["pending"], coverage=analyzed / total if total else None,
        provisional=analyzed < total,
    )


def rate(numerator: int, denominator: int, status: Coverage) -> Rate:
    # A provisional number still uses its documented denominator.
    value = numerator / denominator if status.analyzed_reviews and denominator else None
    return Rate(
        numerator=numerator, denominator=denominator,
        rate=None if status.provisional else value,
        provisional_rate=value if status.provisional else None,
    )


def summarize(rows: list[Classification], mode: str, model: str) -> Summary:
    status = coverage(rows)
    negative = positive = 0
    distribution: Counter[str] = Counter()
    for row in rows:
        if row.status != "succeeded":
            continue
        positives = {a.category for a in row.aspects if a.sentiment == "positive"}
        positive += bool(positives)
        negative += any(a.sentiment == "negative" for a in row.aspects)
        distribution.update(positives)
    return Summary(
        **status.model_dump(), mode=mode, model=model, prompt_version=PROMPT_VERSION,
        negative_review_rate=rate(negative, len(rows), status),
        positive_feedback_rate=rate(positive, len(rows), status),
        positive_feedback_distribution=dict(sorted(distribution.items())),
    )


def rank(
    rows: list[Classification], status: Coverage, include: set[tuple[str, str]] | None = None
) -> list[Issue]:
    mentions: dict[tuple[str, str], set[str]] = defaultdict(set)
    evidence: dict[tuple[str, str], dict[str, Aspect]] = defaultdict(dict)
    for row in rows:
        if row.status != "succeeded":
            continue
        for aspect in row.aspects:
            key = aspect.category, aspect.subcategory
            mentions[key].add(aspect.review_id)
            if aspect.sentiment == "negative":
                evidence[key].setdefault(aspect.review_id, aspect)

    results = []
    keys = evidence.keys() | (include or set())
    for category, subcategory in sorted(keys, key=lambda key: (-len(evidence.get(key, {})), key)):
        key = category, subcategory
        negative = evidence[key]
        results.append(Issue(
            category=category, subcategory=subcategory, safety_flag=category == "Safety & Hygiene",
            complaint_rate=rate(len(negative), status.valid_reviews, status),
            aspect_negative_rate=rate(len(negative), len(mentions[key]), status),
            evidence=list(negative.values()),
        ))
    return results


def monthly_trends(rows: list[Classification], issues: list[Issue]) -> list[Trend]:
    by_month: dict[str, list[Classification]] = defaultdict(list)
    for row in rows:
        by_month[row.review.review_date.strftime("%Y-%m")].append(row)
    periods = [(month, group, coverage(group)) for month, group in sorted(by_month.items())]
    if sum(status.analyzed_reviews > 0 for _, _, status in periods) < 2:
        return []
    keys = {(issue.category, issue.subcategory) for issue in issues}
    return [
        Trend(period=month, coverage=status, issues=rank(group, status, keys))
        for month, group, status in periods
    ]
