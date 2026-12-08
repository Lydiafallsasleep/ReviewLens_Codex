import { useState, type FormEvent } from "react";
import { management, type DecisionStatus } from "./managementApi";
import { OperatingProfile } from "./OperatingProfile";
import { operations, type Diagnosis, type Profile, type Recommendation } from "./operationsApi";
import { EvidenceList, Feedback, List, Pager, Panel, useLoad, useWork } from "./ui";

const decisionButtons = [["Accepted", "Accept"], ["Modified", "Modify"], ["Rejected", "Reject"], ["Deferred", "Defer"]] as const;

function RecommendationCard({card, restaurant, refresh}: {card: Recommendation; restaurant: string; refresh: () => void}) {
  const work = useWork();
  const [choice, choose] = useState<DecisionStatus>();
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!choice) return;
    const input = new FormData(event.currentTarget);
    await work.perform(async () => {
      await management.decide(restaurant, card.recommendation_id, choice, String(input.get("reason")).trim(),
        choice === "Modified" ? String(input.get("modified")).trim() : undefined,
        String(input.get("decision_date") || "") || undefined);
      choose(undefined);
      refresh();
    }, "Manager decision saved.");
  }
  return <Panel title={card.recommendation_title}>
    <div className="controls"><span className="tag">Version {card.version}</span><span className="tag">{card.mode} · {card.model}</span></div>
    <p className="muted">{card.issue_id.replaceAll("-", " ")} · {card.diagnosis_status}</p>
    <p>{card.recommended_action}</p>
    <div className="detail-grid">
      <div><h3>Cost and effort</h3><p>{card.relative_cost} cost · {card.implementation_effort} effort · {card.estimated_implementation_duration}</p><p>{card.feasibility}</p></div>
      <div><h3>Evaluation KPI</h3><p>{card.evaluation_kpi}</p></div>
    </div>
    <details><summary>Implementation steps, alternatives and risks</summary>
      <h3>Steps</h3><List items={card.action_steps} />
      <h3>Related hypothesis</h3><p>{card.related_operational_hypothesis.description}</p>
      <h3>Conditions</h3><List items={card.implementation_conditions} />
      <h3>Resources and owner</h3><p>{card.responsible_role}</p><List items={card.required_resources} />
      <h3>Expected benefit to verify</h3><p>{card.expected_benefit_as_hypothesis}</p>
      <h3>Alternatives</h3><List items={card.alternative_actions} />
      <h3>Risks</h3><List items={card.potential_risks} />
      <h3>Test plan</h3><p>{card.suggested_test_plan}</p>
    </details>
    <details><summary>Source evidence</summary><EvidenceList items={card.supporting_evidence} /></details>
    <div className="controls">{decisionButtons.map(([status, title]) => <button key={status} className={choice === status ? "workflow-primary" : "workflow-secondary"} aria-pressed={choice === status}
      disabled={work.busy} onClick={() => choose(status)}>{title}</button>)}</div>
    {choice && <form className="inset stack-sm" onSubmit={save}>
      <p>Record decision · {choice}</p>
      <label className="workflow-label">Decision date (optional)<input className="workflow-input" name="decision_date" type="date" /></label>
      <label className="workflow-label">Decision reason<textarea name="reason" className="workflow-input" required maxLength={1200}/></label>
      {choice === "Modified" && <label className="workflow-label">Modified action<textarea name="modified" className="workflow-input" required maxLength={1200}/></label>}
      <div className="controls"><button className="workflow-primary" disabled={work.busy}>Save decision</button>
        <button className="workflow-secondary" type="button" disabled={work.busy} onClick={() => choose(undefined)}>Cancel</button></div>
    </form>}
    <Feedback error={work.error} notice={work.notice} />
  </Panel>;
}

export function SuggestionsPage({profile, setProfile, store, report, onReport, chosenIssue, revision, refresh}: {
  profile?: Profile; setProfile: (profile?: Profile) => void; store: string; report?: Diagnosis;
  onReport: (report: Diagnosis) => void; chosenIssue: string; revision: number; refresh: () => void;
}) {
  const [issue, setIssue] = useState(chosenIssue);
  const [prior, setPrior] = useState("");
  const [outcome, setOutcome] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const [offset, move] = useState(0);
  const work = useWork();
  const reports = useLoad(`reports:${store}:${revision}`, (signal) => operations.diagnoses({store_id: store || undefined}, signal));
  const cards = useLoad(`cards:${profile?.profile_id}:${revision}:${offset}:${showHistory}`, (signal) =>
    profile ? management.suggestions(profile.profile_id, signal, offset, showHistory) : Promise.resolve({items: []}));
  const selected = report?.issues.find((item) => item.issue_id === issue);
  return <div className="stack">
    <OperatingProfile profile={profile} onChange={setProfile} />
    <Panel title="Generate recommendations">
      <div className="form-grid">
        <label className="workflow-label">Diagnosis report<select className="workflow-input" value={report?.diagnosis_id ?? ""} onChange={(e) => {
          const next = reports.data?.find((item) => item.diagnosis_id === e.target.value);
          if (next) { onReport(next); setIssue(""); }
        }}>
          <option value="" disabled>Select a report</option>
          {reports.data?.map((item) => <option key={item.diagnosis_id} value={item.diagnosis_id}>
            {item.scope.store_id ?? "All stores"} · {item.diagnosis_id.slice(0, 8)}
          </option>)}
        </select></label>
        <label className="workflow-label">Issue<select className="workflow-input" value={selected?.issue_id ?? ""} onChange={(e) => setIssue(e.target.value)}>
          <option value="" disabled>Select an issue</option>{report?.issues.map((item) => <option key={item.issue_id} value={item.issue_id}>{item.issue_name}</option>)}
        </select></label>
        <label className="workflow-label">Previous action (optional)<input className="workflow-input" maxLength={1200} value={prior} onChange={(e) => setPrior(e.target.value)} /></label>
        <label className="workflow-label">Observed outcome (optional)<input className="workflow-input" maxLength={1200} value={outcome} onChange={(e) => setOutcome(e.target.value)} /></label>
      </div>
      <Feedback {...reports} />
      {!profile && <p className="muted">Save or select a restaurant profile first.</p>}
      <button className="workflow-primary" disabled={work.busy || !profile || !report || !selected} onClick={() => {
        if (profile && report && selected) void work.perform(async () => {
          await operations.recommend(report.diagnosis_id, selected.issue_id, profile.profile_id, prior.trim(), outcome.trim());
          move(0);
          refresh();
        }, "Recommendations saved.");
      }}>{work.busy ? "Generating…" : "Generate recommendations"}</button>
      <Feedback error={work.error} notice={work.notice} />
    </Panel>
    <div className="split"><h2>Saved recommendations</h2>
      <label className="checkbox"><input type="checkbox" checked={showHistory} onChange={(e) => { setShowHistory(e.target.checked); move(0); }} /> Include earlier versions</label>
    </div>
    <Feedback {...cards} />
    {!cards.loading && !cards.error && !cards.data?.items.length && <p className="empty">No recommendations on this page.</p>}
    {profile && cards.data?.items.map((card) => <RecommendationCard key={card.recommendation_id} card={card} restaurant={profile.profile_id} refresh={refresh} />)}
    {(offset > 0 || (cards.data?.items.length ?? 0) >= 25) && <Pager offset={offset} next={(cards.data?.items.length ?? 0) >= 25} move={move} />}
  </div>;
}
