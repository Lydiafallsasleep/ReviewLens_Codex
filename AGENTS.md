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
