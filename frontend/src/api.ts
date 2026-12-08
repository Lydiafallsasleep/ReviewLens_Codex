export type Review = {
  review_id: string;
  source: string;
  store_id: string;
  source_review_id: string;
  review_date: string;
  review_text: string;
};

export type ReviewPage = {
  items: Review[];
  total: number;
  limit: number;
  offset: number;
};

export type ImportResult = {
  added: number;
  duplicates: number;
  invalid: number;
  total: number;
  invalid_rows: { line: number; reason: string }[];
};

export type SafetyAlert = {
  issue_id: string;
  review_id: string;
  evidence_quote: string;
  issue_name: string;
};

export type Snapshot = "baseline" | "updated";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, options);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    const message = Array.isArray(detail) ? detail.map((item) => item.msg).filter(Boolean).join(" · ") : detail;
    throw new ApiError(response.status, typeof message === "string" && message ? message : `Request failed (${response.status}).`);
  }
  return response.json();
}

export function getReviews(offset: number, signal: AbortSignal) {
  return request<ReviewPage>(`/reviews?offset=${offset}`, { signal });
}

export function syncReviews(snapshot: Snapshot) {
  return request<ImportResult>("/reviews/sync", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ snapshot }),
  });
}

export function uploadReviews(file: File) {
  const form = new FormData();
  form.append("file", file);
  return request<ImportResult>("/reviews/upload", { method: "POST", body: form });
}

export function getSafetyAlerts(signal: AbortSignal) {
  return request<SafetyAlert[]>("/safety-alerts", { signal });
}
