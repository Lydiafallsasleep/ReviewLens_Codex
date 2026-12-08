# ReviewLens · Codex implementation

ReviewLens provides a review browser, FastAPI ingestion, aspect analysis, operational diagnosis and improvement recommendations for the synthetic dataset. See [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md) for the remaining workflow.

## Local development

Use Python 3.12 or newer and Node.js 20.19+ or 22.12+. From the repository root, install and start the API in one terminal:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
.venv/bin/python -m uvicorn backend.app.main:create_app --factory --reload --port 8010
```

Start the frontend in a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open the Vite URL printed in the terminal (normally `http://localhost:5173`). Vite forwards `/api` to port 8010. The API reference is at `http://localhost:8010/docs`. For a frontend production build use `npm run build`; serve the build with a same-origin `/api` proxy when deploying.

Use **Sync baseline**, then **Sync updated snapshot**, to import the synthetic data into a fresh database. To try validation, upload `demo_reviews.csv`. Results show added, duplicate and invalid records and reveal invalid row diagnostics.

The API starts with an empty `backend/data/reviewlens.sqlite3`. To select a different application database, copy `.env.example` to `.env` and set `REVIEWLENS_DB_PATH`. A process environment variable takes precedence. The prebuilt root database is a read-only fixture by convention and the API rejects it as an application database. The tests use temporary databases.

### API

| Method and route | Behavior |
| --- | --- |
| `GET /api/health` | Process readiness after database initialization. |
| `GET /api/reviews` | Returns `items`, `total`, `limit`, `offset`. Query options: `limit` (1–200), `offset` (zero-based), optional exact `source` and `store_id` filters. Newest review dates appear first, with ties sorted by review ID. |
| `POST /api/reviews/upload` | Multipart `file` field, UTF-8 CSV (optional BOM), max 5 MiB. Requires `source,store_id,source_review_id,review_date,review_text` headers. |
| `POST /api/reviews/sync` | JSON `{"snapshot":"baseline"}` or `{"snapshot":"updated"}` imports a bundled synthetic snapshot. |

Both write routes return `added`, `duplicates`, `invalid`, `total` and `invalid_rows`. Diagnostics identify the physical line on which an invalid record ends. Row-level validation skips rejected rows. An unreadable CSV or invalid header fails the upload and leaves the database unchanged. Duplicate identities preserve the first stored record, including when later snapshots contain edited text.

Run the backend suite from the root with `.venv/bin/python -m pytest -q`. Run frontend type checks and bundling with `cd frontend && npm run build`. Use synthetic or authorized data in local development. This Phase 1 service has no authentication.

## Phase 2 review analysis

Start the same FastAPI server on port 8010. The Phase 2 endpoints are available in Swagger at `http://localhost:8010/docs`. The React review browser continues to handle uploads and imports.

1. Import the baseline using **Sync baseline** in the UI or `POST /api/reviews/sync` with `{"snapshot":"baseline"}`.
2. Start a run with `POST /api/analysis-runs` and body `{}` for all reviews. Optionally provide `store_id`, `start_date`, and `end_date` (inclusive dates in YYYY-MM-DD).
3. Follow the response's `Location` header until the run reaches `completed`, `completed_with_errors`, or `failed`. `cached` counts reused successes. `succeeded` and `failed` count new attempts recorded in this run.
4. Read the summary and rankings with the same scope as query parameters. An import performed after a run increases the scope denominator immediately and may make rates provisional until the next run.

| Method and route | Behavior |
| --- | --- |
| `POST /api/analysis-runs` | Accepts work with HTTP 202. Returns 409 during another active run or 503 when live configuration is incomplete. |
| `GET /api/analysis-runs/{run_id}` | Returns mode, model, prompt version, scope, counts, timestamps and errors. Unknown run IDs return 404. |
| `GET /api/classified-reviews` | Lists scoped reviews with pagination, analysis status and aspect labels, including pending or failed items. Supports `limit` and `offset`. |
| `GET /api/analysis/summary` | Returns valid, analyzed, pending and failed counts, coverage, overall negative and positive rates, and unique positive review counts by category. Mixed reviews can count toward both rates. |
| `GET /api/analysis/issues` | Ranks negative issues by unique review count, includes supporting review IDs/quotes, flags safety reports and returns monthly trends if at least two months have analyzed reviews. |
| `GET /api/review-evidence/{review_id}` | Returns the original review and current classification status/labels. URL-encode the stable review ID as needed. Unknown IDs return 404. |

Rates are fractions. For each complaint, the denominator is every valid review in the scope. Its aspect-negative denominator counts unique analyzed reviews mentioning that issue at any sentiment. With incomplete coverage, `rate` is null and `provisional_rate` is populated when there is usable data. Provisional values can underestimate actual rates. Empty scopes and zero denominators yield null rates.

### LLM configuration

Default `LLM_MODE=mock` works offline and uses deterministic English keyword rules. It is for demonstrations and automated tests. To use a real provider, set `LLM_MODE=live`, `LLM_API_KEY`, `LLM_BASE_URL` (API base including any version path), and `LLM_MODEL` in the server environment or ignored `.env`. The provider must return structured JSON on `/chat/completions`. See the HKUST setup below. Defaults are `LLM_TIMEOUT=30` seconds, `LLM_MAX_RETRIES=2` additional attempts for timeouts, transport failures, HTTP 408/429 and server errors, and `LLM_BATCH_SIZE=10`. Restart the API after editing settings.

Phase 2 runs with a single Uvicorn worker and one active analysis job per database. Completed batches survive restart. Start another run to retry unfinished or failed reviews. Data preparation masks common email and phone formats and filters obvious injected instructions. It is not comprehensive PII detection or a guarantee against adversarial model output. Use synthetic data for this local, unauthenticated demo. Unsupported or invalid responses are tracked as failures rather than assigned sentiment.

## Phase 3 operational diagnosis and recommendations

1. Import the baseline and run Phase 2 analysis.
2. Create an operating profile with `POST /api/restaurant-profiles`. Unknown fields can be omitted. A budget has a currency, and a known order volume has a daily or weekly period. If you authorize consideration of a small paid pilot, supply `pilot_budget_threshold` in the same currency. This is your planning threshold, not a cost estimate.
3. Create a diagnosis with `POST /api/diagnoses` and body `{"store_id":"store-01"}`. Use its `diagnosis_id` and an issue's `issue_id` below. The report keeps customer observations, hypotheses, alternatives and investigation steps separate.
4. Generate options with `POST /api/recommendations` and body `{"diagnosis_id":"…","profile_id":"…","issue_id":"…"}`. Omit `issue_id` to request all diagnosed issues. Profile ID is optional. Pass optional `previous_actions` as objects with `action` and `observed_outcome` to give the generator historical context. These are manager notes, not executed actions.
5. Generate again to test versioning, then compare `/api/recommendations` and `/api/recommendations/history`. Previous options retain their original profile and quote snapshots.

| Route | Behavior |
| --- | --- |
| `POST /api/restaurant-profiles` | Creates a profile and returns its ID. |
| `GET /api/restaurant-profiles/{profile_id}` | Reads the current profile. |
| `PUT /api/restaurant-profiles/{profile_id}` | Replaces profile fields. Omitted values become unknown. |
| `GET /api/safety-alerts` | Lists potential safety incidents from stored reviews and Phase 2 classifications. Accepts store and inclusive date filters. |
| `POST /api/diagnoses` | Saves a scoped report with coverage, priority issues and safety alerts. `max_regular_issues` defaults to 5 and excludes immediate safety issues from the cap. |
| `GET /api/diagnoses/{diagnosis_id}` | Returns an immutable report. |
| `POST /api/recommendations` | Generates and saves two or three options per selected issue. Invalid model output returns 502 without saving partial options. With no diagnosed issues, returns an empty list. |
| `GET /api/recommendations` | Lists latest option versions, filterable by `issue_id`, `profile_id` and `diagnosis_id`. Supports `limit` and `offset`. |
| `GET /api/recommendations/history` | Lists all option versions with the same filters. |
| `GET /api/recommendations/{recommendation_id}` | Reads a single saved option. |
| `GET /api/recommendations/{recommendation_id}/evidence` | Returns the option's saved evidence quotes and stable review IDs. |

Safety triage runs on stored review text as soon as alerts are fetched, even before model analysis. The React review page checks after import and while the page is open. Alerts are unverified leads, are not complete safety detection, and do not send external notifications. Diagnosis gives safety issues priority regardless of count and uses verified-coverage periods for trend comparisons. It does not confirm a root cause from customer reviews. Recommendations require a manager decision. Estimated cost range stays null because this phase has no verified supplier quotes. Unknown or limited budget/staffing defaults to minimal-cost work with existing staff. No action is executed by the system.

### HKUST GenAI setup

The backend uses the OpenAI Python SDK with HKUST's `api-key` header for live classification, aspect sentiment, diagnosis investigation ordering, and recommendation generation. All live calls use `LLM_MODEL`, with `gpt-5.6-luna` as the default. The app does not switch models if a request fails.

1. If you do not already have a local `.env`, copy `.env.example` to `.env` in the project root. Keep this file local. The repository ignores it.
2. Set `LLM_MODE=live`, provide your institution-issued `LLM_API_KEY` and enter the exact HTTPS `LLM_BASE_URL` from HKUST. The SDK adds `/chat/completions`. Set `LLM_MODEL=gpt-5.6-luna` explicitly if upgrading an older `.env`. The client sets the `api-key` header itself.
3. Use `LLM_TIMEOUT` for the SDK request timeout and `LLM_MAX_RETRIES` for the number of additional attempts. If HKUST explicitly rejects the JSON-mode request parameter, set `LLM_JSON_MODE=false`. The application will still validate structured JSON responses. An existing `LLM_CHAT_URL` overrides the base URL. Clear it if you want to use only `LLM_BASE_URL`.
4. Install the updated backend dependencies, then run the connection test from the repository root:

   ```powershell
   python -m pip install -r backend/requirements-dev.txt
   python test_llm_connection.py
   ```

   Success prints `HKUST GenAI live connection successful` and the configured model. The test sends one synthetic prompt, uses no restaurant data, and prints neither credentials nor raw provider output. In mock mode it exits without a provider request. Process environment variables override `.env`; in PowerShell, `Remove-Item Env:LLM_MODE -ErrorAction SilentlyContinue` clears a previous mock override.

5. Restart FastAPI and use Swagger to run a small scoped analysis, diagnosis, then recommendations for a non-safety issue. Inspect `mode` and `model` on runs and recommendations, and `diagnosis_mode` and `diagnosis_model` on reports. Immediate safety triage and safety options stay available through local rules. Mock results and deterministic rules are labeled separately from live output.

Follow-up interpretation and next-round recommendation generation are later-phase work. Their AI prompts should use this same backend SDK adapter and configured model.

## Phase 4 manager decisions and action tracking

Use the **Manager actions** group at `http://localhost:8010/docs`. All these routes use `/api/restaurants/{restaurant_id}` as their prefix. The restaurant ID is the `profile_id` returned when you create an operating profile. For a recommendation generated with a profile, use that same profile. These routes enforce record scope and assume a controlled local demo with trusted users.

| Method and suffix | Purpose |
| --- | --- |
| `POST /decisions` | Append an Accepted, Modified, Rejected or Deferred decision. Supply `recommendation_id`, `decision_status`, and `decision_reason`. Include `modified_action` for Modified. |
| `GET /decisions`, `GET /decisions/{decision_id}` | Read prior decisions. List filters include `issue_id` and `recommendation_id`. |
| `POST /actions` | Create a Planned action using `decision_id` for the latest Accepted or Modified decision. Multiple actions can share an issue. |
| `GET /actions`, `GET /actions/{action_id}` | Read action records. The list accepts `issue_id` and `status`, including `In Progress` and `Completed`. |
| `PATCH /actions/{action_id}` | Update actual action, owner, dates, status, notes, evidence or KPI fields. Omitted fields keep their current values. |
| `GET /actions/{action_id}/history` | Read immutable action snapshots in event order. |
| `GET /actions/eligible`, `GET /actions/{action_id}/eligibility` | List eligible actions or inspect this action's eligibility and blocking reasons. |

Lists support `limit` and `offset`. Action creation preserves the original recommendation and the authorizing decision. To start implementation, send `implementation_status: "In Progress"`, `actual_start_date`, `actual_action_description`, and `responsible_owner`. In Progress actions can be Paused, Completed, or Cancelled. Paused actions can resume or be cancelled. Completing requires `actual_completion_date`. Completed and Cancelled statuses are terminal. Notes and date corrections can still be recorded with history. Conflicting transitions return 409 and invalid date or field combinations return 422.

The follow-up handoff marks In Progress and Completed actions with a recorded actual start date as eligible to consider. It does not run evaluations or establish that review data is sufficient. The browser Actions and Suggestions pages provide forms for these operations.

### Optional synthetic action demo

Use a new SQLite path. The seeder uses mock analysis and creates three labeled synthetic actions for packaging, order verification and delivery handoff. It refuses the normal database path or any existing target file.

```powershell
python seed_action_demo.py --db backend/data/phase4-demo.sqlite3
$env:REVIEWLENS_DB_PATH = "backend/data/phase4-demo.sqlite3"
$env:LLM_MODE = "mock"
python -m uvicorn backend.app.main:create_app --factory --port 8010
```

Use the restaurant ID printed by the seeder in the **Manager actions** routes. To return to the normal database, stop the server, clear the shell overrides with `Remove-Item Env:REVIEWLENS_DB_PATH, Env:LLM_MODE`, and restart.

## Phase 5 continuous improvement

Use **Continuous improvement** in Swagger. Routes below are relative to `/api/restaurants/{restaurant_id}`. The restaurant ID is the profile ID returned by Phase 3. Follow-up preferences require one explicit review `store_id` per restaurant. A store can only be assigned to one follow-up stream. This is scope filtering for a controlled demo; it does not authenticate callers.

| Method and route | Purpose |
| --- | --- |
| `GET /follow-up/preferences`, `PUT /follow-up/preferences` | Read or save the store, frequency, timezone, enabled flag and comparison thresholds. |
| `GET /follow-up/status`, `GET /follow-up/readiness` | Refresh trigger progress, classification counts, eligible action IDs and blockers. Trigger readiness and data sufficiency are separate. |
| `POST /follow-up/evaluate` | Run a due scheduled evaluation. An optional `request_id` makes client retries return the same evaluation. |
| `POST /follow-up/manual` | Evaluate available scoped data without consuming the scheduled queue. Optionally set `action_id` to select one action and `request_id` for retry safety. |
| `GET /evaluations`, `GET /evaluations/{evaluation_id}` | Inspect stored cycles. A cycle records checkpoints, mode, model, actions, periods and limitations. |
| `GET /evaluations/{evaluation_id}/metrics`, `GET /evaluations/{evaluation_id}/recommendations` | Read deterministic comparison metrics or the saved next-round interpretation. |
| `GET /actions/{action_id}/evaluations` | Inspect the stored results for a single action. |

### Trigger and evaluation policy

- Accepted frequencies are `reviews_100`, `reviews_200`, `weekly` and `monthly`. Configure after importing baseline data and before importing updates. The initial checkpoint is the last existing review for that store. Frequency changes preserve the checkpoint and history. Changing cadence or timezone reanchors the next calendar date.
- A SQLite trigger logs only successful new inserts in the same transaction as review import. Review-frequency cycles process a FIFO prefix, normally 100 or 200. If that prefix has too few post-action reviews, it extends just enough to reach the minimum for every eligible action when possible. Reviews outside each action's post window are excluded from its metrics. Surplus reports stay queued. A future-dated entry blocks checkpoint advancement past that entry until its date arrives.
- Weekly cycles use seven-day intervals. Monthly cycles retain the configured day where possible, clamping to the last valid day in shorter months. A successful overdue calendar run consumes currently available new reviews and advances to the first future due date. Missed intervals are coalesced into this run. Status is computed on request against current imports, analysis results and the local date. This release has no autonomous scheduler.
- Defaults are a 14-day baseline ending before actual implementation, 30 valid reviews per comparison window, and a 3 percentage-point meaningful-change threshold. They are configurable demo assumptions and do not establish statistical significance. Each period needs complete classification coverage for a reported complaint rate. Store and issue scopes are enforced. A custom action evaluation date scope can narrow the windows; inherited diagnosis dates still identify the source report and do not cap post-implementation reviews. Product-level scope cannot be reliably inferred.
- Python computes complaint rate as distinct reviews with a negative mention of the issue divided by all valid reviews in the window, plus percentage-point and relative changes. A zero baseline leaves relative change null. Historical results preserve the original baseline and the latest comparable post-window comparison. When action outcomes disagree, the aggregate can be Mixed. With insufficient data for any selected action, the run cannot advance the checkpoint.
- Successful scheduled cycles save metrics, recommendation and action audit history atomically before advancing the checkpoint. Insufficient results are saved without advancement. Provider failures return HTTP 502 and preserve pending work. Use a stable `request_id` when retrying a successful or blocked submission. If conditions have changed after a saved insufficient-data result, use a new request ID. A model may suggest another frequency, but only the preferences API can change the schedule.

### Windows synthetic acceptance run

Use a fresh path; the script refuses to overwrite any existing database.

```powershell
python seed_action_demo.py --db backend/data/phase5-demo.sqlite3 --group-baseline
$env:REVIEWLENS_DB_PATH = "backend/data/phase5-demo.sqlite3"
$env:LLM_MODE = "mock"
python -m uvicorn backend.app.main:create_app --factory --port 8010
```

1. Use the printed restaurant ID and save preferences with `{"store_id":"store-01","frequency":"reviews_100","timezone":"Asia/Hong_Kong"}`. The seeder imported and analyzed the 100 baseline reviews, created three completed synthetic actions and set the demo clock to November 30, 2026.
2. Import `{"snapshot":"updated"}` at `POST /api/reviews/sync`. Expect 100 new and 100 duplicate reviews. Advance `PUT /api/demo/clock` to `{"simulated_date":"2026-12-14"}` so the complete synthetic post-action window is available. The clock endpoint rejects writes in normal databases.
3. Run `POST /api/analysis-runs` with `{}`, wait for completion, then check follow-up status. Expect 100 newly imported, analyzed reviews available for the trigger and the status **Ready for Evaluation**.
4. Run `POST /follow-up/evaluate` with `{"request_id":"class-demo-1"}`. Inspect the saved action metrics, scope, next-round advice and action history. The advice is labeled mock. Do not expect fixed complaint rates.
5. Reimport the same snapshot and confirm zero new reviews. Rerun with the same request ID to retrieve the original cycle. A new scheduled run remains blocked until the next trigger is due. The full browser interface is Phase 6.

## Phase 6 browser workspace

The seven workspace pages share the selected restaurant. Reviews provides import, analysis and scoped search; Diagnosis links issues to review evidence; Suggestions saves manager decisions; Actions records execution and shows audit history; Follow-up runs and displays evaluations; Settings manages operating profiles, cadence and the synthetic clock. Overview shows real API metrics. No provider credentials are sent to the browser.

From PowerShell in the repository root, use two terminals. Install dependencies once, or after updating the branch.

```powershell
# Terminal 1, backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:create_app --factory --port 8010
```

```powershell
# Terminal 2, frontend
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open the printed Vite address, normally `http://localhost:5173`. To run a synthetic demonstration instead, first stop the backend and run the commands below in terminal 1. The seeder refuses existing database paths. Use a new filename to repeat the demonstration.

```powershell
.\.venv\Scripts\python.exe seed_action_demo.py --db backend/data/browser-demo.sqlite3 --empty
$env:REVIEWLENS_DB_PATH = "backend/data/browser-demo.sqlite3"
$env:LLM_MODE = "mock"
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:create_app --factory --port 8010
```

1. In **Settings**, save a restaurant profile and set the simulated date to November 30, 2026.
2. In **Reviews**, sync the baseline and run analysis. In **Diagnosis**, generate a report and select a non-safety issue. In **Suggestions**, generate options, then record a decision with November 30, 2026 as the decision date.
3. In **Actions**, create the planned action and set it In Progress with actual start December 1, an owner and a description. Then record a completion date, or leave it In Progress for evaluation.
4. In **Follow-up**, save preferences for store `store-01` and the 100-review frequency **before** importing the updated snapshot. In **Settings**, change the simulated date to December 14. In **Reviews**, sync the updated snapshot and run analysis again.
5. Back in **Follow-up**, run the eligible evaluation and inspect the saved history, before/after rates and next-round recommendation.

The application is a local demonstration with scoped records and no authentication. Follow-up runs when requested by a manager. The website does not delete or reset databases. Use a separate empty demo database for a fresh start. For verification, run `python -m pytest -q` from the root and `npm.cmd run lint` and `npm.cmd run build` from `frontend`.

## ReviewLens · Member 2 数据交接

这份交付包含模拟评论同步脚本、可直接读取的 SQLite 数据库，以及供三个版本使用的测试数据。评论及前后期变化均为课堂模拟数据。

### 文件清单

| 文件 | 用途 |
|---|---|
| `sync_reviews.py` | 读取模拟平台 CSV，检查必填项和日期，清理首尾空白，按平台、门店和原评论 ID 去重，把新评论写入 SQLite。可通过 `--export` 导出清洗后的评论。 |
| `reviewlens.db` | 已填充的 SQLite 数据库。`reviews` 表有 200 条有效评论，改善前和改善后各 100 条。适合 Streamlit 直接读取。 |
| `clean_reviews.csv` | 从交付数据库导出的 200 条评论，包含相同的 6 个字段。Dify、Streamlit 和 AI Harness 可用它作为共同测试输入，也可以用 Excel 或 Numbers 查看。 |
| `reviews_before.csv` | 第一次模拟同步输入，包含改善前的 100 条评论。 |
| `reviews_updated_snapshot.csv` | 第二次模拟同步输入，包含平台再次返回的旧 100 条和新增的 100 条。 |
| `demo_reviews.csv` | 9 条边界测试记录，覆盖重复 ID、空白评论、无效日期、文字相同但 ID 不同、含糊评论和混合反馈。首次导入后保留 6 条。 |
| `README.md` | 这份交接和演示说明。 |

### 组员如何接入

- **Member 3 · Dify**：用 `clean_reviews.csv` 作为评论分类输入。输出保留 `review_id`，便于回查原文。
- **Member 4 · Streamlit**：用 Python 的 `sqlite3` 读取 `reviewlens.db` 中的 `reviews` 表，可按 `review_date` 或 `store_id` 筛选。
- **Member 5 · AI Harness & Testing**：用 `clean_reviews.csv` 运行同一批评论，比较三个版本的分类、计数和引用。用 `demo_reviews.csv` 单独检查清洗和去重。

数据库和 `clean_reviews.csv` 的字段为 `review_id`（内部稳定 ID）、`source`（来源）、`store_id`（门店）、`source_review_id`（平台原 ID）、`review_date`（评论日期）和 `review_text`（评论正文）。输入 CSV 由后五个字段组成，导入时生成 `review_id`。

| 模拟观察期 | 日期（含起止日） | 有效评论 |
|---|---|---:|
| 改善前 | 2026-11-17 至 2026-11-30 | 100 |
| 改善后 | 2026-12-01 至 2026-12-14 | 100 |

### 演示两次同步

解压后在该目录运行。脚本仅使用 Python 标准库，建议使用 Python 3.9 或更新版本。如果系统命令是 `python3`，将下面的 `python` 换成 `python3`。

演示从一个尚未创建的数据库 `sync_demo.db` 开始。每次重新演示可以换一个新的数据库文件名。

```bash
python sync_reviews.py reviews_before.csv --db sync_demo.db
python sync_reviews.py reviews_updated_snapshot.csv --db sync_demo.db --export sync_demo_export.csv
python sync_reviews.py reviews_updated_snapshot.csv --db sync_demo.db
```

| 运行 | 新增 | 重复 | 无效 | 库内总数 |
|---|---:|---:|---:|---:|
| 第一次同步 | 100 | 0 | 0 | 100 |
| 第二次同步 | 100 | 100 | 0 | 200 |
| 再跑一次第二批 | 0 | 200 | 0 | 200 |

验证边界情况时，使用单独的数据库，例如 `python sync_reviews.py demo_reviews.csv --db edge_cases.db`。首次运行应显示新增 6、重复 1、无效 2。
