import { useState, type FormEvent } from "react";
import { message, operations, type Profile, type ProfileInput } from "./operationsApi";

const fields = [
  ["restaurant_name", "Restaurant name", "text"],
  ["number_of_outlets", "Number of outlets", "number", "1"],
  ["number_of_employees", "Number of employees", "number", "0"],
  ["improvement_budget", "Improvement budget", "number", "0", ".01"],
  ["currency", "Currency code", "text"],
  ["pilot_budget_threshold", "Paid pilot threshold", "number", ".01", ".01"],
  ["order_volume", "Order volume", "number", "0"],
  ["delivery_model", "Delivery model", "text"],
  ["cuisine_or_product_type", "Cuisine or product type", "text"],
] as const;

export function OperatingProfile({ profile, onChange }: { profile?: Profile; onChange: (profile?: Profile) => void }) {
  const [id, setId] = useState(profile?.profile_id ?? "");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    setBusy(true);
    setError("");
    try {
      const loaded = await operations.profile(id.trim());
      onChange(loaded);
    } catch (err) { setError(message(err)); }
    finally { setBusy(false); }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const read = (name: string) => String(data.get(name) ?? "").trim() || null;
    const number = (name: string) => read(name) === null ? null : Number(read(name));
    const input: ProfileInput = {
      restaurant_name: read("restaurant_name"),
      number_of_outlets: number("number_of_outlets"), number_of_employees: number("number_of_employees"),
      improvement_budget: read("improvement_budget"), currency: read("currency")?.toUpperCase() ?? null,
      pilot_budget_threshold: read("pilot_budget_threshold"),
      order_volume: number("order_volume"), order_volume_period: read("order_volume_period"),
      delivery_model: read("delivery_model"), cuisine_or_product_type: read("cuisine_or_product_type"),
      operational_constraints: (read("operational_constraints") ?? "").split("\n").map((line) => line.trim()).filter(Boolean),
      manager_instructions: read("manager_instructions"),
    };
    setBusy(true);
    setError("");
    try {
      const saved = await operations.saveProfile(input, profile?.profile_id);
      onChange(saved);
      setId(saved.profile_id);
    } catch (err) { setError(message(err)); }
    finally { setBusy(false); }
  }

  return (
    <details className="rounded-xl border border-[#dce5df] bg-[#f8faf8] p-4">
      <summary className="cursor-pointer font-semibold">Operating profile{profile ? ` · ${profile.restaurant_name ?? "Saved profile"}` : ""}</summary>
      <div className="mt-4 flex flex-wrap items-end gap-2">
        <label className="workflow-label">Existing profile ID
          <input value={id} onChange={(event) => setId(event.target.value)} className="workflow-input" />
        </label>
        <button type="button" className="workflow-secondary" disabled={busy || !id.trim()} onClick={() => void load()}>Load profile</button>
        {profile && <button type="button" className="workflow-secondary" disabled={busy} onClick={() => { setId(""); onChange(); setError(""); }}>Clear selection</button>}
      </div>
      <p className="mt-3 text-sm text-slate-600">Leave unknown values blank. Budget and currency go together. Set a period if you enter order volume.</p>
      <form key={profile ? JSON.stringify(profile) : "new"} onSubmit={save} className="mt-4 space-y-4">
        <fieldset disabled={busy} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {fields.map(([name, label, type, min, step]) => (
            <label key={name} className="workflow-label">{label}
              <input className="workflow-input" name={name} type={type} min={min} step={step}
                maxLength={name === "currency" ? 3 : 1200} defaultValue={profile?.[name] ?? ""} />
            </label>
          ))}
          <label className="workflow-label">Order volume period
            <select className="workflow-input" name="order_volume_period" defaultValue={profile?.order_volume_period ?? ""}>
              <option value="">Unknown</option><option value="daily">Daily</option><option value="weekly">Weekly</option>
            </select>
          </label>
          <label className="workflow-label">Operating constraints, one per line
            <textarea className="workflow-input" name="operational_constraints" defaultValue={profile?.operational_constraints.join("\n")} />
          </label>
          <label className="workflow-label">Manager instructions
            <textarea className="workflow-input" name="manager_instructions" maxLength={1200} defaultValue={profile?.manager_instructions ?? ""} />
          </label>
        </fieldset>
        <button className="workflow-primary" disabled={busy}>{busy ? "Working…" : profile ? "Update profile" : "Save new profile"}</button>
        {profile && <p role="status" className="break-all text-sm text-slate-600">Active profile {profile.profile_id}</p>}
        {error && <p role="alert" className="text-sm text-red-800">{error}</p>}
      </form>
    </details>
  );
}
