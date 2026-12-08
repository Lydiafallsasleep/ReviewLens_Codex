import { request, type Review } from "./api";

export type Scope = { store_id?: string; start_date?: string; end_date?: string };
type Mode = "mock" | "live" | "rule";
export type ReviewFilters = Scope & {search?: string; category?: string; sentiment?: string; status?: string};
export type Evidence = { review_id: string; evidence_quote: string | null };
type Aspect = Evidence & { category: string; subcategory: string; sentiment: string };
export type ClassifiedReview = { review: Review; status: string; error: string | null; aspects: Aspect[] };
export type Rate = { numerator: number; denominator: number; rate: number | null; provisional_rate: number | null };
type Coverage = { valid_reviews: number; analyzed_reviews: number; failed_reviews: number; pending_reviews: number; coverage: number | null; provisional: boolean };
export type Summary = Coverage & { mode: Mode; model: string; negative_review_rate: Rate; positive_feedback_rate: Rate };
export type RankedIssue = { category: string; subcategory: string; safety_flag: boolean; complaint_rate: Rate; evidence: Aspect[] };
type Ranking = { issues: RankedIssue[]; trends: {period: string; issues: RankedIssue[]}[] };
export type Run = {
  id: string; status: "queued" | "running" | "completed" | "completed_with_errors" | "failed";
  mode: Mode; model: string; total: number; succeeded: number; cached: number; failed: number; error: string | null;
};
export type Hypothesis = { hypothesis_id: string; description: string; diagnosis_status: string; evidence_to_check: string };
export type Issue = {
  issue_id: string; issue_name: string; observed_problem: string; complaint_rate: Rate;
  supporting_evidence: Evidence[]; missing_information: string[]; possible_operational_causes: Hypothesis[]; alternative_explanations: Hypothesis[];
  recommended_investigation_steps: string[]; diagnosis_status: string; priority: string; historical_trend: string;
};
export type Diagnosis = {
  diagnosis_id: string; scope: Scope; coverage: Coverage; diagnosis_mode: Mode; diagnosis_model: string | null; issues: Issue[];
};
export type ProfileInput = {
  restaurant_name: string | null; number_of_outlets: number | null; number_of_employees: number | null;
  improvement_budget: string | null; pilot_budget_threshold: string | null; currency: string | null;
  order_volume: number | null; order_volume_period: string | null; delivery_model: string | null;
  cuisine_or_product_type: string | null; operational_constraints: string[]; manager_instructions: string | null;
};
export type Profile = ProfileInput & { profile_id: string };
export type Recommendation = {
  recommendation_id: string; issue_id: string; diagnosis_status: string; profile_id: string | null; version: number; created_at: string; mode: Mode; model: string;
  recommendation_title: string; recommended_action: string; action_steps: string[]; supporting_evidence: Evidence[];
  related_operational_hypothesis: Hypothesis; implementation_conditions: string[]; relative_cost: string;
  implementation_effort: string; feasibility: string; estimated_implementation_duration: string;
  required_resources: string[]; expected_benefit_as_hypothesis: string; potential_risks: string[];
  alternative_actions: string[]; responsible_role: string; evaluation_kpi: string; evaluation_scope: Scope; suggested_test_plan: string;
  requires_manager_approval: boolean;
};

export function write<T>(path: string, payload: object, method = "POST") {
  return request<T>(path, {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
}

export function query(fields: Scope | Record<string, string>) {
  return new URLSearchParams(Object.entries(fields).filter(([, value]) => !!value)).toString();
}

export const operations = {
  start: (scope: Scope) => write<Run>("/analysis-runs", scope),
  run: (id: string, signal: AbortSignal) => request<Run>(`/analysis-runs/${id}`, { signal }),
  summary: (scope: Scope, signal?: AbortSignal) => request<Summary>(`/analysis/summary?${query(scope)}`, { signal }),
  issues: (scope: Scope, signal?: AbortSignal) => request<Ranking>(`/analysis/issues?${query(scope)}`, { signal }),
  classified: (scope: ReviewFilters, offset: number, signal?: AbortSignal) => request<{items: ClassifiedReview[]; total: number}>(
    `/classified-reviews?${query(scope)}&limit=25&offset=${offset}`, { signal },
  ),
  evidence: (id: string, signal?: AbortSignal) => request<ClassifiedReview>(`/review-evidence/${encodeURIComponent(id)}`, { signal }),
  diagnose: (scope: Scope) => write<Diagnosis>("/diagnoses", scope),
  diagnoses: (scope: Scope, signal?: AbortSignal) => request<Diagnosis[]>(`/diagnoses?${query({store_id: scope.store_id})}`, { signal }),
  diagnosis: (id: string) => request<Diagnosis>(`/diagnoses/${encodeURIComponent(id)}`),
  profiles: (signal?: AbortSignal) => request<Profile[]>("/restaurant-profiles", { signal }),
  profile: (id: string) => request<Profile>(`/restaurant-profiles/${encodeURIComponent(id)}`),
  saveProfile: (input: ProfileInput, id?: string) => write<Profile>(
    id ? `/restaurant-profiles/${encodeURIComponent(id)}` : "/restaurant-profiles", input, id ? "PUT" : "POST",
  ),
  recommend: (diagnosis_id: string, issue_id: string, profile_id: string | undefined, action: string, outcome: string) =>
    write<{items: Recommendation[]}>("/recommendations", {
      diagnosis_id, issue_id, profile_id,
      previous_actions: action ? [{ action, observed_outcome: outcome || null }] : [],
    }),
  history: (diagnosis_id: string, issue_id: string, profile_id: string | undefined, offset: number) =>
    request<{items: Recommendation[]}>(`/recommendations/history?${query({
      diagnosis_id, issue_id, profile_id: profile_id ?? "", limit: "25", offset: String(offset),
    })}`),
};

export function message(error: unknown) {
  return error instanceof Error ? error.message : "The request failed.";
}
