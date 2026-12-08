import { useState, type FormEvent } from "react";
import { management, type Action, type Status } from "./managementApi";
import { Feedback, List, Pager, Panel, useLoad, useWork } from "./ui";

const statuses: Status[] = ["Planned", "In Progress", "Completed", "Paused", "Cancelled"];
const transitions: Record<Status, Status[]> = {
  Planned: ["In Progress", "Cancelled"], "In Progress": ["Completed", "Paused", "Cancelled"], Paused: ["In Progress", "Cancelled"], Completed: [], Cancelled: [],
};
const dates = [
  ["planned_start_date", "Planned start"], ["actual_start_date", "Actual start"], ["planned_completion_date", "Planned completion"],
  ["actual_completion_date", "Actual completion"], ["planned_review_date", "Planned review"],
] as const;

function ActionCard({action, restaurant, refresh}: {action: Action; restaurant: string; refresh: () => void}) {
  const [edit, setEdit] = useState(false);
  const [history, showHistory] = useState(false);
  const [offset, move] = useState(0);
  const work = useWork();
  const urlKey = `${action.action_id}:${action.implementation_status}:${action.actual_start_date}`;
  const eligibility = useLoad(urlKey, (signal) => management.eligibility(restaurant, action.action_id, signal));
  const events = useLoad(`${urlKey}:${history}:${offset}`, (signal) => history ? management.history(restaurant, action.action_id, signal, offset) : Promise.resolve([]));
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const body: Record<string, string | string[] | null> = {};
    data.forEach((value, name) => {
      body[name] = name === "implementation_evidence"
        ? String(value).split("\n").map((line) => line.trim()).filter(Boolean)
        : String(value).trim() || null;
    });
    return work.perform(async () => {
      await management.updateAction(restaurant, action.action_id, body);
      setEdit(false); events.retry(); refresh();
    }, "Action updated.");
  }
  return <Panel title={action.actual_action_description ?? action.manager_decision.modified_action ?? action.original_recommendation.recommendation_title}>
    <div className="controls"><span className="tag">Decision · {action.manager_decision.decision_status}</span>
      <span className="tag">Implementation · {action.implementation_status}</span>{action.synthetic && <span className="tag">Synthetic</span>}</div>
    <p className="muted">{action.responsible_owner ?? "Unassigned"}{action.actual_start_date ? ` · Started ${action.actual_start_date}` : ""}{action.actual_completion_date ? ` · Completed ${action.actual_completion_date}` : ""}</p>
    <p>{action.implementation_notes}</p>
    <details><summary>Original recommendation and evaluation KPI</summary><p>{action.original_recommendation.recommended_action}</p><p>{action.evaluation_kpi}</p></details>
    <Feedback {...eligibility} />
    {eligibility.data && <p className="muted">{eligibility.data.eligible ? "Eligible for follow-up readiness checks." : eligibility.data.reasons.join(" ")}</p>}
    <div className="controls"><button className="workflow-secondary" onClick={() => setEdit(!edit)}>{edit ? "Close editor" : "Edit action"}</button>
      <button className="workflow-secondary" onClick={() => { showHistory(!history); move(0); }}>{history ? "Hide history" : "View history"}</button></div>
    {edit && <form className="inset stack-sm" onSubmit={save}>
      <div className="form-grid">
        <label className="workflow-label">Implementation status<select className="workflow-input" name="implementation_status" defaultValue={action.implementation_status}>
          {[action.implementation_status, ...transitions[action.implementation_status]].map((status) => <option key={status}>{status}</option>)}
        </select></label>
        <label className="workflow-label">Responsible owner<input className="workflow-input" name="responsible_owner" maxLength={1200} defaultValue={action.responsible_owner ?? ""}/></label>
        <label className="workflow-label">Actual action description<input className="workflow-input" name="actual_action_description" maxLength={1200} defaultValue={action.actual_action_description ?? ""}/></label>
        {dates.map(([name, title]) => <label className="workflow-label" key={name}>{title}<input className="workflow-input" name={name} type="date" defaultValue={action[name] ?? ""}/></label>)}
        <label className="workflow-label">Implementation notes<textarea name="implementation_notes" className="workflow-input" maxLength={1200} defaultValue={action.implementation_notes ?? ""}/></label>
        <label className="workflow-label">Implementation evidence, one item per line<textarea name="implementation_evidence" className="workflow-input" defaultValue={action.implementation_evidence.join("\n")}/></label>
        <label className="workflow-label">Evaluation KPI<input name="evaluation_kpi" className="workflow-input" required maxLength={1200} defaultValue={action.evaluation_kpi}/></label>
      </div>
      <button className="workflow-primary" disabled={work.busy}>Save action</button>
    </form>}
    <Feedback error={work.error} notice={work.notice} />
    {history && <div className="inset"><h3>Action history</h3><Feedback {...events}/>
      {events.data?.map((event, index) => <details key={`${event.created_at}:${index}`} className="mt-2">
        <summary>{new Date(event.created_at).toLocaleString()} · {event.event_type.replaceAll("_", " ")} · {event.snapshot.implementation_status}</summary>
        {!!event.changed_fields.length && <p className="muted">Changed: {event.changed_fields.join(", ")}</p>}
        <p>{event.snapshot.actual_action_description ?? "No actual work recorded."}</p>
        <p>Owner: {event.snapshot.responsible_owner ?? "Unassigned"}</p>
        <List items={dates.flatMap(([name, title]) => event.snapshot[name] ? [`${title}: ${event.snapshot[name]}`] : [])} />
        {event.snapshot.implementation_notes && <p>{event.snapshot.implementation_notes}</p>}
        {!!event.snapshot.implementation_evidence.length && <List items={event.snapshot.implementation_evidence}/>}
        {event.evaluation_result && <p>Evaluation: {event.evaluation_result.outcome}</p>}
      </details>)}
      {(offset > 0 || (events.data?.length ?? 0) >= 25) && <Pager offset={offset} move={move} next={(events.data?.length ?? 0) >= 25} />}
    </div>}
  </Panel>;
}

export function ActionsPage({restaurant, revision, refresh}: {restaurant: string; revision: number; refresh: () => void}) {
  const [status, filter] = useState("");
  const [offset, move] = useState(0);
  const [decisionOffset, moveDecisions] = useState(0);
  const [selected, setSelected] = useState("");
  const work = useWork();
  const decisions = useLoad(`${restaurant}:${revision}:${decisionOffset}`, (signal) => restaurant ? management.decisions(restaurant, signal, decisionOffset) : Promise.resolve([]));
  const actions = useLoad(`${restaurant}:${status}:${revision}:${offset}`, (signal) => restaurant ? management.actions(restaurant, status, signal, offset) : Promise.resolve([]));
  if (!restaurant) return <Panel title="Action tracking"><p className="empty">Select a restaurant profile to manage actions.</p></Panel>;
  const latest = (decisions.data ?? []).filter((item, index, list) => list.findIndex((other) => other.recommendation_id === item.recommendation_id) === index);
  return <div className="stack">
    <Panel title="Manager decisions">
      <Feedback {...decisions} />
      {latest.map((item) => <div className="split inset" key={item.decision_id}>
        <div><strong>{item.issue_id.replaceAll("-", " ")}</strong><p>{item.modified_action ?? item.decision_reason}</p><small className="muted">{item.decision_date} · {item.decision_status}</small></div>
        {(item.decision_status === "Accepted" || item.decision_status === "Modified") &&
          <button className="workflow-primary" disabled={work.busy} onClick={() => {
            setSelected(item.decision_id);
            void work.perform(async () => { await management.createAction(restaurant, item.decision_id); move(0); filter(""); refresh(); }, "Planned action created.");
          }}>{work.busy && selected === item.decision_id ? "Creating…" : "Create planned action"}</button>}
      </div>)}
      {decisions.data?.length === 0 && <p className="empty">No manager decisions on this page.</p>}
      {(decisionOffset > 0 || (decisions.data?.length ?? 0) >= 25) && <Pager offset={decisionOffset} move={moveDecisions} next={(decisions.data?.length ?? 0) >= 25} />}
      <Feedback error={work.error} notice={work.notice} />
    </Panel>
    <div className="split"><h2>Implementation records</h2><label className="workflow-label">Filter by status<select className="workflow-input" value={status}
      onChange={(e) => {filter(e.target.value); move(0);}}><option value="">All statuses</option>{statuses.map((item) => <option key={item}>{item}</option>)}</select></label></div>
    <Feedback {...actions} />
    {actions.data?.length === 0 && <p className="empty">No actions match this view.</p>}
    {actions.data?.map((item) => <ActionCard key={item.action_id} restaurant={restaurant} action={item} refresh={refresh} />)}
    {(offset > 0 || (actions.data?.length ?? 0) >= 25) && <Pager offset={offset} move={move} next={(actions.data?.length ?? 0) >= 25} />}
  </div>;
}
