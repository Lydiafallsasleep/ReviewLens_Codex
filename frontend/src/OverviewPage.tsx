import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { frequencies, management, type Action } from "./managementApi";
import { operations } from "./operationsApi";
import { Feedback, Panel, localDay, percent, rateLabel, useLoad } from "./ui";

async function allActions(restaurant: string, signal: AbortSignal) {
  const result: Action[] = [];
  for (let offset = 0; ; offset += 25) {
    const page = await management.actions(restaurant, "", signal, offset);
    result.push(...page);
    if (page.length < 25) return result;
  }
}

export function OverviewPage({store, restaurant, today, revision, go}: {
  store: string; restaurant: string; today?: string | null; revision: number; go: (page: "actions" | "follow-up" | "reviews" | "suggestions") => void;
}) {
  const scope = {store_id: store || undefined};
  const analytics = useLoad(`${store}:${revision}`, (signal) => Promise.all([operations.summary(scope, signal), operations.issues(scope, signal)]));
  const business = useLoad(`${restaurant}:${revision}`, (signal) => restaurant ? Promise.all([
    allActions(restaurant, signal), management.progress(restaurant, signal), management.suggestions(restaurant, signal),
  ]) : Promise.resolve(undefined));
  const summary = analytics.data?.[0];
  const rankings = analytics.data?.[1];
  const issues = rankings?.issues.slice(0, 6) ?? [];
  const chart = issues.map((item) => ({issue: item.subcategory, complaints: item.complaint_rate.numerator}));
  const top = issues[0];
  const trend = top ? rankings?.trends.map((point) => {
    const rate = point.issues.find((item) => item.category === top.category && item.subcategory === top.subcategory)?.complaint_rate;
    return {period: point.period, rate: rate?.rate == null ? null : rate.rate * 100};
  }) ?? [] : [];
  const active = (business.data?.[0] ?? []).filter((action) => ["Planned", "In Progress", "Paused"].includes(action.implementation_status));
  const progress = business.data?.[1];
  const due = active.filter((item) => item.planned_review_date && item.planned_review_date <= (progress?.as_of ?? today ?? localDay()));
  return <div className="stack">
    <Feedback {...analytics} />
    {summary && <>
      <div className="metrics">
        {[["Valid reviews", String(summary.valid_reviews)], ["Analysis coverage", percent(summary.coverage)],
          ["Negative-review rate", rateLabel(summary.negative_review_rate)], ["Positive feedback rate", rateLabel(summary.positive_feedback_rate)]]
          .map(([title, number]) => <div className="panel metric" key={title}><span>{title}</span><strong>{number}</strong></div>)}
      </div>
      {summary.valid_reviews === 0 && <p className="empty">No reviews in this scope. <button className="text-button" onClick={() => go("reviews")}>Import reviews</button></p>}
    </>}
    {analytics.data && <div className="two">
      <Panel title="Complaint distribution">
        {chart.length ? <>
          <div className="chart" role="img" aria-label="Complaint counts by issue"><ResponsiveContainer width="100%" height={235}>
            <BarChart data={chart} layout="vertical"><CartesianGrid horizontal={false} strokeDasharray="3 3"/>
              <XAxis type="number" allowDecimals={false}/><YAxis type="category" dataKey="issue" width={110} tick={{fontSize: 11}}/>
              <Tooltip /><Bar isAnimationActive={false} dataKey="complaints" fill="#18775d" radius={[0, 5, 5, 0]}/>
            </BarChart>
          </ResponsiveContainer></div>
          <ol className="ranking">{issues.map((item) => <li key={`${item.category}:${item.subcategory}`}><span>{item.subcategory}</span><strong>{rateLabel(item.complaint_rate)}</strong></li>)}</ol>
        </> : <p className="muted">No complaint rankings available.</p>}
      </Panel>
      <Panel title="Recent review trends">
        {trend.filter((point) => point.rate != null).length >= 2 ? <>
          <p className="muted">{top?.subcategory} · monthly complaint rate</p>
          <div className="chart" role="img" aria-label="Monthly complaint rate over time"><ResponsiveContainer width="100%" height={235}>
            <LineChart data={trend}><CartesianGrid vertical={false} strokeDasharray="3 3" /><XAxis dataKey="period"/><YAxis unit="%" width={45}/>
              <Tooltip formatter={(value) => `${Number(value).toFixed(1)}%`}/><Line isAnimationActive={false} dataKey="rate" stroke="#18775d" strokeWidth={2.5}/>
            </LineChart>
          </ResponsiveContainer></div>
        </> : <p className="muted">Trends need at least two periods with comparable analysis.</p>}
      </Panel>
    </div>}
    <Feedback {...business}/>
    {restaurant && business.data && <div className="three">
      <Panel title="Active improvement actions">
        <p><strong>{active.length}</strong> active · <strong>{due.length}</strong> due for review</p>
        {active.slice(0, 3).map((item) => <p key={item.action_id}>{item.original_recommendation.recommendation_title} · {item.implementation_status}</p>)}
        <button className="workflow-secondary" onClick={() => go("actions")}>View actions</button>
      </Panel>
      <Panel title="Follow-up status">
        <p>{progress?.status ?? "Follow-up not configured"}</p>
        {progress && <p className="muted">{frequencies[progress.policy.frequency]} · {progress.policy.next_evaluation_date ?? `${progress.accumulated_valid_reviews} new reviews`}</p>}
        <button className="workflow-secondary" onClick={() => go("follow-up")}>View follow-up</button>
      </Panel>
      <Panel title="Recent recommendations">
        {business.data?.[2].items.slice(0, 3).map((item) => <p key={item.recommendation_id}>{item.recommendation_title}</p>)}
        {business.data?.[2].items.length === 0 && <p className="muted">No saved recommendations.</p>}
        <button className="workflow-secondary" onClick={() => go("suggestions")}>View suggestions</button>
      </Panel>
    </div>}
  </div>;
}
