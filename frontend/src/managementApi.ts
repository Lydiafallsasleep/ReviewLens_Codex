import { ApiError, request } from "./api";
import { query, write, type Recommendation, type Scope } from "./operationsApi";

export type Workspace = { stores: string[]; synthetic_demo: boolean; simulated_date: string | null; mode: "mock" | "live"; model: string };
export type DecisionStatus = "Accepted" | "Modified" | "Rejected" | "Deferred";
export type Status = "Planned" | "In Progress" | "Completed" | "Paused" | "Cancelled";
export type Decision = { decision_id: string; issue_id: string; recommendation_id: string; decision_status: DecisionStatus; decision_reason: string; decision_date: string; modified_action: string | null };
export type Action = {
  action_id: string; issue_id: string; manager_decision: Decision; original_recommendation: Recommendation;
  implementation_status: Status; actual_action_description: string | null; responsible_owner: string | null;
  planned_start_date: string | null; actual_start_date: string | null; planned_completion_date: string | null;
  actual_completion_date: string | null; planned_review_date: string | null; evaluation_kpi: string;
  evaluation_scope: Scope; implementation_notes: string | null; implementation_evidence: string[]; synthetic: boolean;
};
export const frequencies = {reviews_100: "Every 100 new valid reviews", reviews_200: "Every 200 new valid reviews", weekly: "Weekly", monthly: "Monthly"} as const;
export type Frequency = keyof typeof frequencies;
export type PolicyInput = {store_id: string; frequency: Frequency; timezone: string; enabled: boolean; minimum_sample: number; meaningful_change_pp: number; baseline_days: number};
export type Policy = PolicyInput & {last_successful_evaluation_at: string | null; next_evaluation_date: string | null; review_threshold: number | null};
export type Progress = {policy: Policy; as_of: string; accumulated_valid_reviews: number; analyzed_new_reviews: number; remaining_review_count: number | null; eligible_action_ids: string[]; trigger_due: boolean; sufficient_data: boolean; status: string; reasons: string[]};
type Period = {start_date: string; end_date: string; valid_reviews: number; coverage: number | null; complaint_rate: number | null};
type Result = {action_id: string; issue_id: string; baseline: Period; post: Period; change_pp: number | null; relative_change_percent: number | null; outcome: string; limitations: string[]};
type Advice = {evaluation_summary: string; observed_improvements: string[]; remaining_problems: string[]; newly_emerging_problems: string[]; possible_explanations: string[]; recommended_next_action: string; disposition: string; suggested_alternative_actions: string[]; updated_evaluation_kpi: string; suggested_next_follow_up_frequency: Frequency; limitations: string[]};
export type Evaluation = {evaluation_id: string; trigger: "manual" | "scheduled"; as_of: string; created_at: string; outcome: string; actions: Result[]; limitations: string[]; advice: Advice | null; advice_mode: string | null; advice_model: string | null};

const root = (restaurant: string) => `/restaurants/${encodeURIComponent(restaurant)}`;
export async function optional<T>(result: Promise<T>): Promise<T | undefined> {
  try { return await result; } catch (error) {
    if (error instanceof ApiError && error.status === 404) return undefined;
    throw error;
  }
}

export const management = {
  workspace: (signal?: AbortSignal) => request<Workspace>("/workspace", {signal}),
  clock: (simulated_date: string | null) => write("/demo/clock", {simulated_date}, "PUT"),
  suggestions: (profile_id: string, signal?: AbortSignal, offset = 0, history = false) => request<{items: Recommendation[]}>(
    `/recommendations${history ? "/history" : ""}?${query({profile_id, limit: "25", offset: String(offset)})}`, {signal},
  ),
  decide: (restaurant: string, recommendation_id: string, decision_status: DecisionStatus, decision_reason: string, modified_action?: string, decision_date?: string) =>
    write<Decision>(root(restaurant) + "/decisions", {recommendation_id, decision_status, decision_reason, modified_action, decision_date}),
  decisions: (restaurant: string, signal?: AbortSignal, offset = 0) => request<Decision[]>(`${root(restaurant)}/decisions?limit=25&offset=${offset}`, {signal}),
  actions: (restaurant: string, status: string, signal?: AbortSignal, offset = 0) => request<Action[]>(`${root(restaurant)}/actions?${query({status, limit: "25", offset: String(offset)})}`, {signal}),
  createAction: (restaurant: string, decision_id: string) => write<Action>(root(restaurant) + "/actions", {decision_id}),
  updateAction: (restaurant: string, id: string, body: object) => write<Action>(root(restaurant) + `/actions/${id}`, body, "PATCH"),
  history: (restaurant: string, id: string, signal?: AbortSignal, offset = 0) => request<{event_type: string; created_at: string; changed_fields: string[]; snapshot: Action; evaluation_result: {outcome: string} | null}[]>(`${root(restaurant)}/actions/${id}/history?limit=25&offset=${offset}`, {signal}),
  eligibility: (restaurant: string, id: string, signal?: AbortSignal) => request<{eligible: boolean; reasons: string[]}>(root(restaurant) + `/actions/${id}/eligibility`, {signal}),
  preferences: (restaurant: string, signal?: AbortSignal) => optional(request<Policy>(root(restaurant) + "/follow-up/preferences", {signal})),
  progress: (restaurant: string, signal?: AbortSignal) => optional(request<Progress>(root(restaurant) + "/follow-up/status", {signal})),
  savePolicy: (restaurant: string, input: PolicyInput) => write<Policy>(root(restaurant) + "/follow-up/preferences", input, "PUT"),
  evaluate: (restaurant: string, mode: "evaluate" | "manual", request_id: string, action_id?: string) =>
    write<Evaluation>(root(restaurant) + `/follow-up/${mode}`, {request_id, action_id}),
  evaluations: (restaurant: string, signal?: AbortSignal, offset = 0) => request<Evaluation[]>(`${root(restaurant)}/evaluations?limit=25&offset=${offset}`, {signal}),
};
