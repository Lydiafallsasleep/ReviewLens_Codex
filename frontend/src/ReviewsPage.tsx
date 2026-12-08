import { useEffect, useState, type FormEvent } from "react";
import { getSafetyAlerts, syncReviews, uploadReviews, type ImportResult, type Snapshot } from "./api";
import { message, operations, type ReviewFilters, type Run, type Scope } from "./operationsApi";
import { DateInputs, EvidenceList, Feedback, Pager, Panel, ReviewDetail, useLoad, useWork } from "./ui";

const categories = ["Food Quality", "Delivery Experience", "Order Accuracy", "Packaging", "Service & Communication", "Price & Value", "Safety & Hygiene", "Other / Unclear"];
const active = (run?: Run) => run?.status === "queued" || run?.status === "running";

export function ReviewsPage({store, stores, setStore, revision, refresh}: {
  store: string; stores: string[]; setStore: (store: string) => void; revision: number; refresh: () => void;
}) {
  const [scope, setScope] = useState<Scope>({});
  const [filters, setFilters] = useState<ReviewFilters>({});
  const [offset, move] = useState(0);
  const [selected, select] = useState("");
  const [file, setFile] = useState<File | undefined>();
  const [imported, setImported] = useState<ImportResult>();
  const [run, setRun] = useState<Run>();
  const [runId, setRunId] = useState(() => sessionStorage.getItem("reviewlens:analysis") ?? "");
  const [pollError, setPollError] = useState("");
  const [pollAttempt, setPollAttempt] = useState(0);
  const uploads = useWork();
  const analysis = useWork();
  const scoped = {...filters, store_id: store || undefined};
  const rows = useLoad(`${JSON.stringify(scoped)}:${offset}:${revision}`, (signal) => operations.classified(scoped, offset, signal));
  const alerts = useLoad(String(revision), getSafetyAlerts);
  const refreshAlerts = alerts.retry;
  useEffect(() => {
    const timer = window.setInterval(refreshAlerts, 30_000);
    return () => window.clearInterval(timer);
  }, [refreshAlerts]);

  useEffect(() => {
    if (!runId) return;
    const controller = new AbortController();
    let timer: number | undefined;
    const poll = async () => {
      try {
        const current = await operations.run(runId, controller.signal);
        if (controller.signal.aborted) return;
        setRun(current);
        setPollError("");
        if (active(current)) timer = window.setTimeout(poll, 900);
        else {
          setRunId("");
          sessionStorage.removeItem("reviewlens:analysis");
          refresh();
        }
      } catch (error) {
        if (!controller.signal.aborted) setPollError(message(error));
      }
    };
    void poll();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [runId, pollAttempt, refresh]);

  function ingest(op: () => Promise<ImportResult>) {
    return uploads.perform(async () => {
      setImported(await op());
      move(0);
      refresh();
    });
  }
  function start() {
    return analysis.perform(async () => {
      const queued = await operations.start({store_id: store || undefined, start_date: filters.start_date, end_date: filters.end_date});
      setRun(queued);
      setRunId(queued.id);
      sessionStorage.setItem("reviewlens:analysis", queued.id);
    });
  }
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setStore(String(data.get("store") ?? ""));
    setFilters({...scope,
      search: String(data.get("search") ?? "").trim() || undefined,
      category: String(data.get("category") ?? "") || undefined,
      sentiment: String(data.get("sentiment") ?? "") || undefined,
      status: String(data.get("status") ?? "") || undefined,
    });
    move(0);
  }
  return <div className="stack">
    <Feedback {...alerts} />
    {!!alerts.data?.length && <Panel title="Immediate manager attention" className="safety-panel">
      <p>Potential food-safety reports. Verify them promptly using your incident procedure.</p>
      <EvidenceList items={alerts.data} />
    </Panel>}
    <div className="two">
      <Panel title="Import reviews">
        <form className="stack-sm" onSubmit={(e) => { e.preventDefault(); if (file) void ingest(() => uploadReviews(file)); }}>
          <label className="workflow-label">Review CSV<input type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0])}/></label>
          <button className="workflow-primary" disabled={!file || uploads.busy}>Upload CSV</button>
        </form>
        <div className="controls">
          {(["baseline", "updated"] as Snapshot[]).map((snapshot) => <button key={snapshot} className="workflow-secondary"
            disabled={uploads.busy} onClick={() => void ingest(() => syncReviews(snapshot))}>Sync {snapshot === "baseline" ? "baseline" : "updated snapshot"}</button>)}
        </div>
        <Feedback error={uploads.error} loading={uploads.busy} />
        {imported && <div className="notice" role="status">
          {imported.added} added · {imported.duplicates} duplicates · {imported.invalid} invalid · {imported.total} total
          {!!imported.invalid_rows.length && <details><summary>Skipped rows</summary><ul className="bullet">{imported.invalid_rows.map((row) => <li key={row.line}>Line {row.line}: {row.reason}</li>)}</ul></details>}
        </div>}
      </Panel>
      <Panel title="Analysis">
        <p className="muted">Analyzes unprocessed reviews and retries failed classifications in the applied store and date range.</p>
        <div className="controls"><button className="workflow-primary" disabled={analysis.busy || !!runId} onClick={() => void start()}>
          {runId ? "Analysis in progress…" : run?.failed ? "Retry failed analysis" : "Run analysis"}
        </button></div>
        <Feedback error={analysis.error || pollError} retry={pollError ? () => setPollAttempt((value) => value + 1) : undefined} />
        {run && <div role="status" className="inset">
          <strong>{run.status.replaceAll("_", " ")}</strong> · {run.mode} · {run.model}
          <p>{run.succeeded} analyzed · {run.cached} cached · {run.failed} failed · {run.total} total</p>
          {run.error && <p>{run.error}</p>}
        </div>}
      </Panel>
    </div>
    <Panel title="Review records">
      <form className="form-grid" onSubmit={apply}>
        <label className="workflow-label">Store<select className="workflow-input" name="store" value={store}
          onChange={(e) => { setStore(e.target.value); move(0); }}><option value="">All stores</option>
          {stores.map((item) => <option key={item}>{item}</option>)}</select></label>
        <DateInputs scope={scope} change={setScope} />
        <label className="workflow-label">Search reviews<input className="workflow-input" name="search" maxLength={300} /></label>
        <label className="workflow-label">Category<select className="workflow-input" name="category"><option value="">All categories</option>{categories.map((item) => <option key={item}>{item}</option>)}</select></label>
        <label className="workflow-label">Sentiment<select className="workflow-input" name="sentiment"><option value="">All sentiments</option>{["positive", "negative", "neutral"].map((item) => <option key={item}>{item}</option>)}</select></label>
        <label className="workflow-label">Analysis status<select className="workflow-input" name="status"><option value="">Any status</option>{["pending", "succeeded", "failed"].map((item) => <option key={item}>{item}</option>)}</select></label>
        <button className="workflow-secondary self-end">Apply filters</button>
      </form>
      <Feedback {...rows} />
      {rows.data && (rows.data.total === 0 ? <p className="empty">No reviews match these filters.</p> : <>
        <p className="muted">{rows.data.total} matching reviews</p>
        <div className="table-scroll"><table><thead><tr><th>Date</th><th>Store</th><th>Review</th><th>Analysis</th></tr></thead>
          <tbody>{rows.data.items.map((item) => <tr key={item.review.review_id}>
            <td>{item.review.review_date}</td><td>{item.review.store_id}</td>
            <td><button className="text-button text-left" onClick={() => select(item.review.review_id)}>{item.review.review_text}</button></td>
            <td><span className="tag">{item.status}</span></td>
          </tr>)}</tbody></table></div>
        <Pager offset={offset} next={offset + 25 < rows.data.total} move={move} />
      </>)}
      {selected && <ReviewDetail id={selected} close={() => select("")} />}
    </Panel>
  </div>;
}
