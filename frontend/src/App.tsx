import { useEffect, useState, type FormEvent } from "react";
import { getReviews, getSafetyAlerts, syncReviews, uploadReviews, type ImportResult, type ReviewPage, type SafetyAlert } from "./api";

const primaryButton = "bg-[#195743] text-white enabled:hover:bg-[#123f33]";
const secondaryButton = "border border-[#cbd8cf] bg-white enabled:hover:bg-[#e8f0eb]";
const panel = "rounded-2xl border border-[#dce5df] bg-white p-5 sm:p-6";

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "The request failed.";
}

export function App() {
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [alerts, setAlerts] = useState<SafetyAlert[]>([]);
  const [safetyError, setSafetyError] = useState(false);
  const [page, setPage] = useState<ReviewPage>();
  const [loadError, setLoadError] = useState("");
  const [file, setFile] = useState<File>();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ImportResult>();
  const [importError, setImportError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    getReviews(offset, controller.signal)
      .then(setPage)
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setLoadError(errorMessage(error));
      });
    return () => controller.abort();
  }, [offset, revision]);

  useEffect(() => {
    const controller = new AbortController();
    async function refreshSafety() {
      try {
        setAlerts(await getSafetyAlerts(controller.signal));
        setSafetyError(false);
      } catch {
        if (!controller.signal.aborted) setSafetyError(true);
      }
    }
    void refreshSafety();
    const timer = window.setInterval(() => void refreshSafety(), 30_000);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [revision]);

  function refresh(nextOffset: number) {
    setPage(undefined);
    setLoadError("");
    setOffset(nextOffset);
    setRevision((value) => value + 1);
  }

  async function runImport(operation: () => Promise<ImportResult>) {
    setBusy(true);
    setResult(undefined);
    setImportError("");
    try {
      setResult(await operation());
      refresh(0);
    } catch (error) {
      setImportError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  function handleUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (file) void runImport(() => uploadReviews(file));
  }

  return (
    <>
      <header className="bg-[#173a30] text-white">
        <div className="mx-auto max-w-6xl px-5 py-7 sm:px-8">
          <span className="text-xl font-bold tracking-tight">ReviewLens</span>
        </div>
      </header>
      <main className="mx-auto max-w-6xl space-y-6 px-5 py-8 sm:px-8">
        <h1 className="text-3xl font-semibold tracking-tight">Reviews</h1>
        {safetyError && <p role="status" className="text-sm text-red-800">Safety alerts are temporarily unavailable.</p>}
        {alerts.length > 0 && (
          <section className="rounded-2xl border border-amber-300 bg-amber-50 p-5 text-amber-950" aria-labelledby="safety-heading" aria-live="polite">
            <h2 id="safety-heading" className="text-lg font-semibold">Immediate manager attention</h2>
            <p className="mt-1 text-sm">Potential food safety reports. Verify promptly using your incident procedure.</p>
            <ul className="mt-3 list-disc space-y-2 pl-5 text-sm">
              {alerts.map((alert) => (
                <li key={`${alert.issue_id}:${alert.review_id}`}>
                  <strong>{alert.issue_name}</strong> · “{alert.evidence_quote}” · {alert.review_id}
                </li>
              ))}
            </ul>
          </section>
        )}
        <div className="grid gap-4 md:grid-cols-2">
          <section className={panel} aria-labelledby="upload-heading">
            <h2 id="upload-heading" className="text-lg font-semibold">Upload CSV</h2>
            <p className="my-2 text-sm text-slate-600">Choose an authorized UTF-8 review snapshot up to 5 MiB.</p>
            <form onSubmit={handleUpload} className="mt-4 flex flex-wrap items-center gap-3">
              <input aria-label="Review CSV" type="file" accept=".csv,text/csv" disabled={busy}
                className="max-w-full text-sm file:mr-2 file:rounded-lg file:border-0 file:bg-[#edf3ee] file:px-3 file:py-2"
                onChange={(event) => setFile(event.target.files?.[0])} />
              <button className={primaryButton} disabled={busy || !file}>Upload reviews</button>
            </form>
          </section>
          <section className={panel} aria-labelledby="demo-heading">
            <h2 id="demo-heading" className="text-lg font-semibold">Demo synchronization</h2>
            <p className="my-2 text-sm text-slate-600">Load the baseline first, then the updated synthetic snapshot.</p>
            <div className="mt-4 flex flex-wrap gap-3">
              <button className={secondaryButton} disabled={busy} onClick={() => void runImport(() => syncReviews("baseline"))}>Sync baseline</button>
              <button className={secondaryButton} disabled={busy} onClick={() => void runImport(() => syncReviews("updated"))}>Sync updated snapshot</button>
            </div>
          </section>
        </div>
        <div role="status" aria-live="polite">
          {busy && <p>Importing reviews…</p>}
          {result && (
            <div className={panel}>
              <p><strong>{result.added} added</strong> · {result.duplicates} duplicates · {result.invalid} invalid · {result.total} total</p>
              {result.invalid_rows.length > 0 && (
                <details className="mt-3">
                  <summary className="cursor-pointer font-medium">Skipped rows</summary>
                  <ul className="mt-2 list-disc pl-5 text-sm">
                    {result.invalid_rows.map(({ line, reason }) => <li key={line}>Line {line}: {reason}</li>)}
                  </ul>
                </details>
              )}
            </div>
          )}
        </div>
        {importError && <p role="alert" className="text-red-800">{importError}</p>}
        <section className={panel} aria-labelledby="stored-heading">
          <div className="flex items-baseline justify-between gap-3">
            <h2 id="stored-heading" className="text-lg font-semibold">Stored reviews</h2>
            {page && <span className="text-sm text-slate-600">{page.total} total</span>}
          </div>
          {loadError && (
            <div className="mt-4 flex items-center gap-4">
              <p role="alert" className="text-red-800">{loadError}</p>
              <button className={secondaryButton} onClick={() => refresh(offset)}>Retry</button>
            </div>
          )}
          {!page && !loadError && <p className="mt-4 text-sm text-slate-600" role="status">Loading reviews…</p>}
          {page && page.total === 0 && <p className="mt-4 text-sm text-slate-600">Upload a CSV or sync a demo snapshot to see reviews here.</p>}
          {page && page.total > 0 && (
            <>
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="bg-[#edf3ee]">
                    <tr><th scope="col" className="p-3">Date</th><th scope="col" className="p-3">Source / store</th><th scope="col" className="p-3">Review</th></tr>
                  </thead>
                  <tbody>
                    {page.items.map((review) => (
                      <tr key={review.review_id} className="border-b border-[#e7ede9] align-top">
                        <td className="whitespace-nowrap p-3"><time dateTime={review.review_date}>{review.review_date}</time></td>
                        <td className="p-3">{review.source}<br /><span className="text-slate-600">{review.store_id}</span></td>
                        <td className="min-w-48 p-3 break-words">{review.review_text}<br /><span className="text-xs text-slate-600">{review.review_id}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <nav className="mt-4 flex flex-wrap items-center gap-3" aria-label="Review pages">
                <button className={secondaryButton} disabled={offset === 0} onClick={() => refresh(Math.max(0, offset - page.limit))}>Previous</button>
                <span className="text-sm">{offset + 1}–{offset + page.items.length} of {page.total}</span>
                <button className={secondaryButton} disabled={offset + page.limit >= page.total} onClick={() => refresh(offset + page.limit)}>Next</button>
              </nav>
            </>
          )}
        </section>
      </main>
    </>
  );
}
