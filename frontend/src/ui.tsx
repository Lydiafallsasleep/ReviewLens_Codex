import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { message, operations, type Evidence, type Rate, type Scope } from "./operationsApi";

export function useLoad<T>(key: string, fetchData: (signal: AbortSignal) => Promise<T>) {
  const latest = useRef(fetchData);
  latest.current = fetchData;
  const [refresh, setRefresh] = useState(0);
  const retry = useCallback(() => setRefresh((value) => value + 1), []);
  const [result, setResult] = useState<{key: string; data?: T; error?: string}>();
  const token = `${key}:${refresh}`;
  useEffect(() => {
    const controller = new AbortController();
    latest.current(controller.signal).then(
      (data) => { if (!controller.signal.aborted) setResult({key: token, data}); },
      (error: unknown) => { if (!controller.signal.aborted) setResult({key: token, error: message(error)}); },
    );
    return () => controller.abort();
  }, [token]);
  return {
    data: result?.key === token ? result.data : undefined,
    error: result?.key === token ? result.error : undefined,
    loading: result?.key !== token,
    retry,
  };
}

export function useWork() {
  const lock = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  async function perform(work: () => Promise<void>, success?: string) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try { await work(); if (success) setNotice(success); }
    catch (err) { setError(message(err)); }
    finally { lock.current = false; setBusy(false); }
  }
  return {busy, error, notice, perform};
}

export function Panel({title, children, className = ""}: {title: string; children: ReactNode; className?: string}) {
  return <section className={`panel ${className}`}><h2>{title}</h2>{children}</section>;
}

export function Feedback({loading, error, notice, retry}: {loading?: boolean; error?: string; notice?: string; retry?: () => void}) {
  return <>
    {loading && <p className="muted" role="status">Loading…</p>}
    {error && <div className="error" role="alert">{error} {retry && <button className="workflow-secondary" onClick={retry}>Retry</button>}</div>}
    {notice && <p className="notice" role="status">{notice}</p>}
  </>;
}

export const percent = (value?: number | null) => value == null ? "Unavailable" : `${(value * 100).toLocaleString(undefined, {maximumFractionDigits: 1})}%`;
export const rateLabel = (value: Rate) => value.rate != null ? percent(value.rate)
  : value.provisional_rate != null ? `${percent(value.provisional_rate)} provisional` : "Unavailable";
export const label = (value: string) => value.replaceAll("-", " ").replaceAll("_", " ");
export const localDay = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
};

export function DateInputs({scope, change}: {scope: Scope; change: (scope: Scope) => void}) {
  return <>
    <label className="workflow-label">Start date<input className="workflow-input" type="date" value={scope.start_date ?? ""}
      max={scope.end_date || undefined} onChange={(e) => change({...scope, start_date: e.target.value || undefined})}/></label>
    <label className="workflow-label">End date<input className="workflow-input" type="date" value={scope.end_date ?? ""}
      min={scope.start_date || undefined} onChange={(e) => change({...scope, end_date: e.target.value || undefined})}/></label>
  </>;
}

export function List({items}: {items: string[]}) {
  return items.length ? <ul className="bullet">{items.map((item, index) => <li key={index}>{item}</li>)}</ul> : <p className="muted">None recorded.</p>;
}

export function Pager({offset, next, move}: {offset: number; next: boolean; move: (offset: number) => void}) {
  return <nav aria-label="Pagination" className="controls">
    <button className="workflow-secondary" disabled={offset === 0} onClick={() => move(offset - 25)}>Previous</button>
    <span className="muted">Page {offset / 25 + 1}</span>
    <button className="workflow-secondary" disabled={!next} onClick={() => move(offset + 25)}>Next</button>
  </nav>;
}

export function EvidenceList({items}: {items: Evidence[]}) {
  const [selected, setSelected] = useState("");
  return <>
    <ul className="bullet">{items.map((item, index) => <li key={index}>
      {item.evidence_quote && <q>{item.evidence_quote}</q>}{" "}
      <button className="text-button" onClick={() => setSelected(item.review_id)}>Read review <span className="sr-only">{item.review_id}</span></button>
    </li>)}</ul>
    {selected && <ReviewDetail id={selected} close={() => setSelected("")} />}
  </>;
}

export function ReviewDetail({id, close}: {id: string; close: () => void}) {
  const detail = useLoad(id, (signal) => operations.evidence(id, signal));
  return <aside className="inset" aria-label="Review detail">
    <div className="split"><strong>Original review</strong><button className="workflow-secondary" onClick={close}>Close review</button></div>
    <Feedback {...detail} />
    {detail.data && <>
      <p className="muted break-all">{detail.data.review.review_id} · {detail.data.review.review_date} · {detail.data.status}</p>
      <p>{detail.data.review.review_text}</p>
      {detail.data.error && <p className="error">{detail.data.error}</p>}
      <List items={detail.data.aspects.map((aspect) => `${aspect.category} / ${aspect.subcategory} · ${aspect.sentiment}${aspect.evidence_quote ? ` · “${aspect.evidence_quote}”` : ""}`)} />
    </>}
  </aside>;
}
