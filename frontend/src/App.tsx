import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { ActionsPage } from "./ActionsPage";
import { DiagnosisPage } from "./DiagnosisPage";
import { ReviewsPage } from "./ReviewsPage";
import { SettingsPage } from "./SettingsPage";
import { SuggestionsPage } from "./SuggestionsPage";
import { management } from "./managementApi";
import { operations, type Diagnosis, type Profile } from "./operationsApi";
import { Feedback, useLoad } from "./ui";

const OverviewPage = lazy(() => import("./OverviewPage").then((module) => ({default: module.OverviewPage})));
const FollowUpPage = lazy(() => import("./FollowUpPage").then((module) => ({default: module.FollowUpPage})));

const pages = {
  overview: ["Overview", "▦"], reviews: ["Reviews", "▤"], diagnosis: ["Diagnosis", "◉"],
  suggestions: ["Suggestions", "✦"], actions: ["Actions", "✓"], "follow-up": ["Follow-up", "↻"], settings: ["Settings", "⚙"],
} as const;
type Page = keyof typeof pages;
function readPage(): Page {
  const candidate = window.location.hash.slice(1);
  return Object.hasOwn(pages, candidate) ? candidate as Page : "overview";
}

export function App() {
  const [page, setPage] = useState(readPage);
  const [revision, bump] = useState(0);
  const refresh = useCallback(() => bump((value) => value + 1), []);
  const [profileId, choose] = useState(() => localStorage.getItem("reviewlens:restaurant"));
  const [profileSnapshot, remember] = useState<Profile>();
  const [storeChoice, setStore] = useState<string>();
  const [report, setReport] = useState<Diagnosis>();
  const [chosenIssue, setChosenIssue] = useState("");
  const workspace = useLoad(String(revision), management.workspace);
  const profiles = useLoad(String(revision), operations.profiles);
  const profile = profileSnapshot?.profile_id === profileId ? profileSnapshot
    : profiles.data?.find((item) => item.profile_id === profileId);
  const restaurant = profileId ?? "";
  const prefs = useLoad(`${restaurant}:${revision}`, (signal) =>
    restaurant ? management.preferences(restaurant, signal) : Promise.resolve(undefined));
  const stores = workspace.data?.stores ?? [];
  const store = storeChoice ?? prefs.data?.store_id ?? (stores.length === 1 ? stores[0] : "");
  const scopeReport = !store || report?.scope.store_id === store ? report : undefined;
  const go = (target: Page) => { if (readPage() !== target) window.location.hash = target; };

  useEffect(() => {
    const change = () => setPage(readPage());
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    if (profileId === null && profiles.data?.length === 1) {
      choose(profiles.data[0].profile_id);
      localStorage.setItem("reviewlens:restaurant", profiles.data[0].profile_id);
    }
  }, [profileId, profiles.data]);
  function pick(id: string) {
    localStorage.setItem("reviewlens:restaurant", id);
    choose(id);
    setStore(undefined);
    setReport(undefined);
    setChosenIssue("");
  }
  function saveProfile(next?: Profile) {
    if (next?.profile_id !== profileId) pick(next?.profile_id ?? "");
    remember(next);
    refresh();
  }
  function changeReport(next: Diagnosis) { setReport(next); setChosenIssue(""); }

  return <div className="shell">
    <a className="skip-link" href="#workspace-main" onClick={(event) => { event.preventDefault(); document.getElementById("workspace-main")?.focus(); }}>Skip to content</a>
    <aside className="sidebar">
      <a className="brand" href="#overview"><span className="brand-mark" aria-hidden>◈</span>ReviewLens</a>
      <label className="workspace-label">Restaurant
        <select aria-label="Current restaurant" value={restaurant} onChange={(e) => pick(e.target.value)}>
          <option value="">Select restaurant</option>
          {profiles.data?.map((item) => <option key={item.profile_id} value={item.profile_id}>{item.restaurant_name ?? item.profile_id.slice(0, 8)}</option>)}
          {restaurant && !profiles.data?.some((item) => item.profile_id === restaurant) && <option value={restaurant}>{profile?.restaurant_name ?? restaurant.slice(0, 8)}</option>}
        </select>
      </label>
      <nav className="navigation" aria-label="Main navigation">{Object.entries(pages).map(([key, [title, icon]]) =>
        <a href={`#${key}`} key={key} aria-current={page === key ? "page" : undefined}><span aria-hidden>{icon}</span>{title}</a>)}</nav>
      <div className="sidebar-status">
        <span className={workspace.error ? "offline" : "online"} aria-hidden />
        {workspace.error ? "Backend unavailable" : workspace.data ? "Backend connected" : "Connecting…"}
        {workspace.data && <p>{workspace.data.synthetic_demo ? "Synthetic demo" : "Normal database"} · {workspace.data.mode === "live" ? "Live AI" : "Mock AI"}</p>}
      </div>
    </aside>
    <main id="workspace-main" tabIndex={-1} className="main">
      <header className="page-header">
        <div><p className="eyebrow">Restaurant workspace</p><h1>{pages[page][0]}</h1></div>
        <div className="header-state"><span className="tag">{profile?.restaurant_name ?? "No restaurant profile selected"}</span>
          {workspace.data?.synthetic_demo && <span className="tag">Synthetic demo{workspace.data.simulated_date ? ` · ${workspace.data.simulated_date}` : ""}</span>}</div>
      </header>
      <Feedback error={workspace.error || profiles.error || prefs.error} retry={() => { workspace.retry(); profiles.retry(); prefs.retry(); }}/>
      <Suspense fallback={<p role="status">Loading page…</p>}>
      {page === "overview" && <OverviewPage store={store} restaurant={restaurant} today={workspace.data?.simulated_date} revision={revision} go={go}/>}
      {page === "reviews" && <ReviewsPage store={store} stores={stores} setStore={setStore} revision={revision} refresh={refresh}/>}
      {page === "diagnosis" && <DiagnosisPage store={store} report={scopeReport} onReport={changeReport} suggest={(issue) => {setChosenIssue(issue); go("suggestions");}}/>}
      {page === "suggestions" && <SuggestionsPage key={restaurant} profile={profile} setProfile={saveProfile} store={store} report={scopeReport}
        onReport={changeReport} chosenIssue={chosenIssue} revision={revision} refresh={refresh}/>}
      {page === "actions" && <ActionsPage key={restaurant} restaurant={restaurant} revision={revision} refresh={refresh}/>}
      {page === "follow-up" && <FollowUpPage key={restaurant} restaurant={restaurant} store={store} revision={revision} refresh={refresh}/>}
      {page === "settings" && <SettingsPage profile={profile} setProfile={saveProfile} workspace={workspace.data} store={store} revision={revision} refresh={refresh}/>}
      </Suspense>
    </main>
  </div>;
}
