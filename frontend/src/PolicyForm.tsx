import { type FormEvent } from "react";
import { frequencies, management, type Frequency, type Policy } from "./managementApi";
import { Feedback, useWork } from "./ui";

export function PolicyForm({restaurant, policy, store, refresh}: {restaurant: string; policy?: Policy; store: string; refresh: () => void}) {
  const work = useWork();
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    return work.perform(async () => {
      await management.savePolicy(restaurant, {
        store_id: policy?.store_id ?? String(data.get("store_id")).trim(), frequency: String(data.get("frequency")) as Frequency,
        timezone: String(data.get("timezone")).trim(), enabled: data.has("enabled"), minimum_sample: Number(data.get("minimum_sample")),
        meaningful_change_pp: Number(data.get("meaningful_change_pp")), baseline_days: Number(data.get("baseline_days")),
      });
      refresh();
    }, "Follow-up settings saved.");
  }
  if (!restaurant) return <p className="empty">Select a restaurant profile to configure follow-up.</p>;
  return <form className="stack-sm" onSubmit={save} key={JSON.stringify([restaurant, policy, store])}>
    <fieldset className="form-grid" disabled={work.busy}>
      <label className="workflow-label">Follow-up store<input className="workflow-input" name="store_id" defaultValue={policy?.store_id ?? store} readOnly={!!policy} required /></label>
      <label className="workflow-label">Frequency<select className="workflow-input" name="frequency" defaultValue={policy?.frequency ?? "reviews_100"}>
        {Object.entries(frequencies).map(([value, title]) => <option key={value} value={value}>{title}</option>)}
      </select></label>
      <label className="workflow-label">Time zone<input className="workflow-input" name="timezone" required defaultValue={policy?.timezone ?? "Asia/Hong_Kong"}/></label>
      <label className="workflow-label">Minimum reviews per period<input type="number" className="workflow-input" name="minimum_sample" min={1} max={10000} required defaultValue={policy?.minimum_sample ?? 30}/></label>
      <label className="workflow-label">Meaningful change (pp)<input type="number" className="workflow-input" name="meaningful_change_pp" min={0.01} max={100} step="any" required defaultValue={policy?.meaningful_change_pp ?? 3}/></label>
      <label className="workflow-label">Baseline length (days)<input type="number" className="workflow-input" name="baseline_days" min={1} max={365} required defaultValue={policy?.baseline_days ?? 14}/></label>
      <label className="checkbox"><input type="checkbox" name="enabled" defaultChecked={policy?.enabled ?? true}/> Enable scheduled follow-up</label>
    </fieldset>
    <button className="workflow-primary self-start" disabled={work.busy}>Save follow-up settings</button>
    <Feedback error={work.error} notice={work.notice}/>
  </form>;
}
