import { useRef, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { frequencies, management, type Evaluation, type Progress } from "./managementApi";
import { PolicyForm } from "./PolicyForm";
import { Feedback, List, Pager, Panel, label, percent, useLoad, useWork } from "./ui";

export function EvaluationCard({entry}: {entry: Evaluation}) {
  const data = entry.actions.filter((item) => item.baseline.complaint_rate != null && item.post.complaint_rate != null)
    .map((item) => ({name: label(item.issue_id), Before: item.baseline.complaint_rate! * 100, After: item.post.complaint_rate! * 100}));
  const points = (value: number | null) => value == null ? "Unavailable" : `${value > 0 ? "+" : ""}${value.toFixed(1)} pp`;
  return <Panel title={`${entry.outcome} · ${entry.as_of}`}>
    <p className="muted">{entry.trigger === "manual" ? "Manual evaluation" : "Scheduled evaluation"} · {entry.advice_mode ?? "No model interpretation"}</p>
    {data.length > 0 && <div className="chart" role="img" aria-label="Before and after complaint rates by issue">
      <ResponsiveContainer width="100%" height={250}><BarChart data={data} margin={{bottom: 8}}>
        <CartesianGrid vertical={false} strokeDasharray="3 4"/><XAxis dataKey="name" hide /><YAxis unit="%" width={44}/>
        <Tooltip formatter={(value) => `${Number(value).toFixed(1)}%`} /><Legend />
        <Bar isAnimationActive={false} dataKey="Before" fill="#82938a" radius={[5, 5, 0, 0]} /><Bar isAnimationActive={false} dataKey="After" fill="#18775d" radius={[5, 5, 0, 0]}/>
      </BarChart></ResponsiveContainer>
    </div>}
    {entry.actions.length > 0 && <div className="table-scroll"><table>
      <thead><tr><th>Issue and outcome</th><th>Baseline</th><th>After</th><th>Change</th></tr></thead>
      <tbody>{entry.actions.map((item) => <tr key={item.action_id}><td>{label(item.issue_id)}<br/><span className="muted">{item.outcome}</span></td>
        {[item.baseline, item.post].map((period, i) => <td key={i}>{percent(period.complaint_rate)} · {period.valid_reviews} reviews<br/><span className="muted">{period.start_date} to {period.end_date}<br/>Coverage {percent(period.coverage)}</span></td>)}
        <td>{points(item.change_pp)}<br/><span className="muted">{item.relative_change_percent == null ? "Relative change unavailable" : `${item.relative_change_percent.toFixed(1)}% relative`}</span></td>
      </tr>)}</tbody>
    </table></div>}
    {entry.advice && <div className="inset">
      <h3>Next-round recommendation</h3>
      <p>{entry.advice.evaluation_summary}</p><p><strong>{entry.advice.disposition}</strong> · {entry.advice.recommended_next_action}</p>
      <p>Updated KPI: {entry.advice.updated_evaluation_kpi}</p>
      <p>Suggested cadence for manager review: {frequencies[entry.advice.suggested_next_follow_up_frequency]}</p>
      <details><summary>Evidence, alternatives and uncertainty</summary>
        <h3>Observed improvements</h3><List items={entry.advice.observed_improvements} />
        <h3>Remaining and emerging problems</h3><List items={[...entry.advice.remaining_problems, ...entry.advice.newly_emerging_problems]} />
        <h3>Possible explanations</h3><List items={entry.advice.possible_explanations} />
        <h3>Alternatives</h3><List items={entry.advice.suggested_alternative_actions} />
        <h3>Limitations</h3><List items={entry.advice.limitations} />
      </details>
    </div>}
    <details><summary>Data and interpretation limits</summary><List items={[...new Set([...entry.limitations, ...entry.actions.flatMap((item) => item.limitations)])]} /></details>
  </Panel>;
}

function ProgressDetails({progress}: {progress: Progress}) {
  const threshold = progress.policy.review_threshold;
  return <>
    <div className="split"><strong>{progress.status}</strong><span className="tag">{frequencies[progress.policy.frequency]}</span></div>
    {threshold != null && <>
      <progress value={Math.min(progress.accumulated_valid_reviews, threshold)} max={threshold} aria-label="Review threshold progress"/>
      <p>{progress.accumulated_valid_reviews} / {threshold} new reviews · {progress.remaining_review_count} remaining</p>
    </>}
    <div className="detail-grid">
      <p><strong>{progress.accumulated_valid_reviews}</strong> valid new reviews · {progress.analyzed_new_reviews} analyzed</p>
      <p>New-review coverage · {progress.accumulated_valid_reviews > 0 ? percent(progress.analyzed_new_reviews / progress.accumulated_valid_reviews) : "Unavailable"}</p>
      <p>Next date · {progress.policy.next_evaluation_date ?? "Review-triggered"}</p>
      <p>Last success · {progress.policy.last_successful_evaluation_at ? new Date(progress.policy.last_successful_evaluation_at).toLocaleString() : "None yet"}</p>
      <p>Trigger · {progress.trigger_due ? "Due" : "Waiting"}</p><p>Comparison data · {progress.sufficient_data ? "Sufficient" : "Insufficient"}</p>
    </div>
    <details><summary>Eligible actions ({progress.eligible_action_ids.length})</summary><List items={progress.eligible_action_ids}/></details>
    {progress.reasons.length > 0 && <List items={progress.reasons}/>}
  </>;
}

export function FollowUpPage({restaurant, store, revision, refresh}: {restaurant: string; store: string; revision: number; refresh: () => void}) {
  const progress = useLoad(`${restaurant}:${revision}`, (signal) => restaurant ? management.progress(restaurant, signal) : Promise.resolve(undefined));
  const [offset, move] = useState(0);
  const entries = useLoad(`${restaurant}:${revision}:${offset}`, (signal) => restaurant ? management.evaluations(restaurant, signal, offset) : Promise.resolve([]));
  const work = useWork();
  const requests = useRef<Partial<Record<"manual" | "evaluate", string>>>({});
  const [opened, open] = useState<Evaluation>();
  const [manualAction, setManualAction] = useState("");
  function run(mode: "evaluate" | "manual") {
    if (mode === "manual" && !window.confirm("Run a manual evaluation? This preserves the scheduled review queue.")) return;
    return work.perform(async () => {
      const id = requests.current[mode] ?? crypto.randomUUID();
      requests.current[mode] = id;
      const result = await management.evaluate(restaurant, mode, id, mode === "manual" ? manualAction || undefined : undefined);
      delete requests.current[mode];
      open(result);
      move(0);
      refresh();
    }, "Evaluation saved.");
  }
  return <div className="stack">
    <Panel title="Follow-up readiness"><Feedback {...progress} />
      {progress.data && <ProgressDetails progress={progress.data}/>}
      {!progress.loading && !progress.data && !progress.error && <p className="empty">Configure follow-up to see readiness.</p>}
      <div className="controls">
        <button className="workflow-secondary" disabled={!restaurant || progress.loading} onClick={progress.retry}>Refresh status</button>
        <button className="workflow-primary" disabled={work.busy || !progress.data?.trigger_due || !progress.data?.sufficient_data} onClick={() => void run("evaluate")}>Run eligible evaluation</button>
        <label className="workflow-label">Manual evaluation scope<select className="workflow-input" value={manualAction} onChange={(e) => { setManualAction(e.target.value); delete requests.current.manual; }}>
          <option value="">All eligible actions</option>{progress.data?.eligible_action_ids.map((id) => <option key={id} value={id}>{id.slice(0, 8)}</option>)}
        </select></label>
        <button className="workflow-secondary" disabled={work.busy || !progress.data} onClick={() => void run("manual")}>Run manual evaluation</button>
      </div>
      <Feedback error={work.error} notice={work.notice} loading={work.busy}/>
    </Panel>
    <Panel title="Follow-up settings">{!progress.loading && !progress.error && <PolicyForm restaurant={restaurant} policy={progress.data?.policy} store={store} refresh={refresh} />}</Panel>
    <Panel title="Evaluation history"><Feedback {...entries} />
      {entries.data?.length === 0 && <p className="empty">No evaluations have been saved.</p>}
      {entries.data?.map((entry) => <div key={entry.evaluation_id} className="split inset">
        <span>{entry.as_of} · {entry.trigger} · {entry.outcome}</span>
        <button className="workflow-secondary" onClick={() => open(entry)}>View evaluation</button>
      </div>)}
      {(offset > 0 || (entries.data?.length ?? 0) >= 25) && <Pager offset={offset} move={move} next={(entries.data?.length ?? 0) >= 25} />}
    </Panel>
    {opened && <EvaluationCard entry={opened} />}
  </div>;
}
