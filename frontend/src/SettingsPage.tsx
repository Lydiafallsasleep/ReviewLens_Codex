import { type FormEvent } from "react";
import { management, type Workspace } from "./managementApi";
import { OperatingProfile } from "./OperatingProfile";
import { PolicyForm } from "./PolicyForm";
import { type Profile } from "./operationsApi";
import { Feedback, Panel, useLoad, useWork } from "./ui";

export function SettingsPage({profile, setProfile, workspace, store, revision, refresh}: {
  profile?: Profile; setProfile: (profile?: Profile) => void; workspace?: Workspace; store: string; revision: number; refresh: () => void;
}) {
  const restaurant = profile?.profile_id ?? "";
  const policy = useLoad(`${restaurant}:${revision}`, (signal) => restaurant ? management.preferences(restaurant, signal) : Promise.resolve(undefined));
  const clock = useWork();
  function updateClock(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = String(new FormData(event.currentTarget).get("date") ?? "");
    return clock.perform(async () => { await management.clock(value || null); refresh(); }, "Demo clock updated.");
  }
  return <div className="stack">
    <OperatingProfile profile={profile} onChange={setProfile}/>
    <Panel title="Follow-up preferences">
      <Feedback {...policy}/>
      {!policy.loading && !policy.error && <PolicyForm restaurant={restaurant} policy={policy.data} store={store} refresh={refresh}/>}
    </Panel>
    <Panel title="Connection and data mode">
      <p>Backend · {workspace ? "Connected" : "Unavailable"}</p>
      {workspace && <><p>Model · {workspace.model} ({workspace.mode})</p><p>Database · {workspace.synthetic_demo ? "Synthetic demo" : "Normal operation"}</p></>}
      {workspace?.synthetic_demo && <form className="controls" onSubmit={updateClock} key={workspace.simulated_date}>
        <label className="workflow-label">Simulated date<input className="workflow-input" name="date" type="date" defaultValue={workspace.simulated_date ?? ""}/></label>
        <button className="workflow-primary self-end" disabled={clock.busy}>Save demo date</button><p className="muted">An empty date uses the actual local date.</p>
      </form>}
      <Feedback error={clock.error} notice={clock.notice}/>
    </Panel>
  </div>;
}
