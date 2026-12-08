# ReviewLens · Codex implementation

Phase 1 provides a review browser and FastAPI ingestion API for the synthetic dataset. See [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md) for the remaining workflow.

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
