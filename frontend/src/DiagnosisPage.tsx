import { useState } from "react";
import { operations, type Diagnosis, type Scope } from "./operationsApi";
import { DateInputs, EvidenceList, Feedback, List, Panel, rateLabel, useLoad, useWork } from "./ui";

export function DiagnosisPage({store, report, onReport, suggest}: {
  store: string; report?: Diagnosis; onReport: (report: Diagnosis) => void; suggest: (issue: string) => void;
}) {
  const [scope, setScope] = useState<Scope>({});
  const work = useWork();
  const [refresh, setRefresh] = useState(0);
  const reports = useLoad(`${store}:${refresh}`, (signal) => operations.diagnoses({store_id: store || undefined}, signal));
  return <div className="stack">
    <Panel title="Diagnosis reports">
      <div className="form-grid">
        <DateInputs scope={scope} change={setScope} />
        <button className="workflow-primary self-end" disabled={work.busy} onClick={() => void work.perform(async () => {
          onReport(await operations.diagnose({...scope, store_id: store || undefined}));
          setRefresh((value) => value + 1);
        }, "Diagnosis saved.")}>{work.busy ? "Generating…" : "Generate diagnosis"}</button>
      </div>
      <Feedback {...reports} /><Feedback error={work.error} notice={work.notice} />
      <label className="workflow-label">Saved report<select className="workflow-input" value={report?.diagnosis_id ?? ""} onChange={(e) => {
        const selected = reports.data?.find((item) => item.diagnosis_id === e.target.value);
        if (selected) onReport(selected);
      }}><option value="" disabled>Select a report</option>{reports.data?.map((item) => <option key={item.diagnosis_id} value={item.diagnosis_id}>
        {item.scope.store_id ?? "All stores"} · {item.scope.start_date ?? "All dates"} to {item.scope.end_date ?? "latest"} · {item.diagnosis_id.slice(0, 8)}
      </option>)}</select></label>
      {report && <p className="muted">{report.diagnosis_mode === "live" ? report.diagnosis_model : "Rules-based diagnosis"} · {report.coverage.analyzed_reviews} of {report.coverage.valid_reviews} reviews analyzed</p>}
    </Panel>
    {report && !report.issues.length && <Panel title="Priority issues"><p className="empty">No diagnosed issues. Check the review scope and run analysis first.</p></Panel>}
    {report?.issues.map((issue) => <Panel key={issue.issue_id} title={issue.issue_name}>
      <div className="controls"><span className={issue.priority === "immediate" ? "tag urgent" : "tag"}>{issue.priority}</span>
        <span className="tag">{issue.diagnosis_status}</span><span>{issue.complaint_rate.numerator}/{issue.complaint_rate.denominator} · {rateLabel(issue.complaint_rate)}</span></div>
      <h3>Observed problem</h3><p>{issue.observed_problem}</p>
      <h3>Operational hypotheses</h3><List items={issue.possible_operational_causes.map((item) => `${item.description} · ${item.diagnosis_status}`)} />
      <h3>Alternative explanations</h3><List items={issue.alternative_explanations.map((item) => item.description)} />
      <h3>Missing information</h3><List items={issue.missing_information} />
      <h3>Recommended investigation</h3><List items={issue.recommended_investigation_steps} />
      <details><summary>Review evidence ({issue.supporting_evidence.length})</summary><EvidenceList items={issue.supporting_evidence}/></details>
      <button className="workflow-primary" onClick={() => suggest(issue.issue_id)}>View suggestions for this issue</button>
    </Panel>)}
  </div>;
}
