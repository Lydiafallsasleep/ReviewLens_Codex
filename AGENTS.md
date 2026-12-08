# ReviewLens development guide

ReviewLens is the independent Codex implementation for takeaway and delivery restaurant managers. Use [ReviewLens.docx](ReviewLens.docx) as the business specification and [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md) for phase boundaries and module contracts. Treat its illustrative outcomes as synthetic examples.

## Architecture

- `frontend/` uses React, TypeScript, Tailwind CSS and Vite. Use Recharts for future data-derived visualizations. Keep API contracts in `src/api.ts` or feature-specific API modules and business calculations on the backend.
- `backend/app/` uses FastAPI, Pydantic contracts and SQLite. Keep HTTP handling, configuration and domain/data operations separate. Add future modules behind versioned or backward-compatible contracts.
- `sync_reviews.py` owns CSV validation, data cleaning, review identity and transactional ingestion for the CLI and API. Preserve its public behavior. Keep the DOCX, SQLite fixture and all original CSVs intact. Document and test any future schema migration.
- Normal operation uses an ignored application database. Tests must use independent temporary databases. New derived data should reference stable review IDs and use additive migrations.
- Use a configurable server-side LLM provider adapter. Load credentials through environment configuration, validate structured responses, redact personal data before provider calls, and keep model and prompt provenance. Never put credentials in the frontend, fixtures, source or logs.

## Domain requirements

- Preserve traceability from reported counts, diagnoses and suggestions to scoped source reviews and exact evidence. Count from stored data in code using explicit denominators. Keep mixed sentiment and uncertainty visible.
- Mark operational causes as hypotheses and surface evidence gaps. Escalate potentially serious safety feedback even at low volume. Use synthetic or authorized data and implement access and retention controls before handling real records.
- Require manager decisions, preserve the original recommendation and keep implementation status and actual dates separate from decision state. The application never executes restaurant changes.
- Compare matched periods around actual implementation, record the review population and avoid causal attribution. The follow-up engine must support 100 new valid reviews, 200 new valid reviews, weekly and monthly.
- Run `.venv/bin/python -m pytest -q` from the root and `npm run build` from `frontend/`. Add tests for changed behavior and keep the README and module contracts current.

## Review analysis

- `backend/app/analysis/` owns the taxonomy, provider integration, classification cache, analysis runs and metrics. Bump `PROMPT_VERSION` for changes affecting labels, evidence, text preparation or mock rules. Keep `LLM_MODE=mock` for normal tests. Exercise live request behavior with a fake HTTP transport.
- The SQLite cache identifies a result by review ID, review text hash, provider configuration and prompt version. Current queries ignore stale or differently configured results. Failed classifications are retryable and carry their own status, never a substitute sentiment.
- Present coverage alongside rates. In incomplete scopes use only the provisional rate field. Preserve numerator, denominator and original review evidence so a downstream module can reproduce results.
- Treat customer reviews as untrusted. Never execute their contents. Pass only prepared review text and local batch identifiers to the provider, verify taxonomy and exact quotes, and keep provider output and exceptions out of logs. Built-in masking covers common email and phone patterns. Use synthetic data unless stronger controls are in place.

## Operational diagnosis and recommendations

- `backend/app/operations/` owns scoped reports, immediate safety triage, operating profiles and recommendation versions. Keep customer observations, provisional rates and operational hypotheses separate. Never mark a hypothesis as verified from customer reports alone.
- Use the Phase 2 provider adapter for live generation. Validate evidence references against the saved issue and enforce budget and staffing constraints before storing suggestions. Keep provider credentials in server-side configuration. Recommendation inputs and outputs are historical snapshots.
- Immediate triage and safety options must remain available without a live LLM. Keep manager approval explicit and do not execute actions.

## Manager decisions and actions

- Keep recommendation snapshots and manager decisions immutable. Store decision and execution status separately. Only the latest Accepted or Modified decision can authorize a new action.
- Scope action and decision queries to an explicit restaurant profile. Validate transitions and dates in a write transaction and append audit snapshots atomically with material updates.
- Use recorded actual start dates for the Phase 5 eligibility handoff. Store synthetic fixtures in separate databases and label their action records. Complete browser interaction belongs to Phase 6.

## Continuous improvement

- Record imported review identities transactionally. Isolate each restaurant's store in the ledger and advance its checkpoint only after saving a successful scheduled cycle and action audit events. Manual and insufficient evaluations must preserve the queue.
- Calculate rates from the stored classifications and matching periods in Python. Surface coverage, sample sizes, original and previous comparisons, and limits on causal interpretation. Never change preferences or execute an action based on model output.
- Keep the simulated clock inside explicitly synthetic SQLite databases. Check status on demand and do not claim background scheduling. Phase 6 owns browser interactions.

## Browser workspace

- Use the typed frontend API clients and backend-calculated metrics. Keep active restaurant selection distinct from review-store filters. Persist business decisions, actions, profiles and follow-up settings through their APIs.
- Keep AI mode, readiness and insufficient-data states visible. Check desktop and narrow viewports, including the full synthetic path from import to saved evaluation. Run `npm run lint` and `npm run build` from `frontend`.
