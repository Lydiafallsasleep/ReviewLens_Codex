import csv
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, Query, UploadFile

from .actions.routes import action_router
from .actions.store import ActionStore
from .analysis.classifier import Classifier
from .analysis.llm import LLMSettings, OpenAIClient, load_settings
from .analysis.routes import router_for
from .analysis.store import AnalysisStore
from .followups.engine import FollowUpEngine
from .followups.routes import follow_up_router
from .followups.store import FollowUpStore
from .operations.routes import operations_router
from .operations.store import OperationsStore
from .reviews import import_reviews, initialize_database, list_reviews
from .schemas import ImportResult, ReviewPage, SyncRequest
from .settings import DEMO_SNAPSHOTS, database_path

MAX_CSV_BYTES = 5 * 1024 * 1024
CHUNK_BYTES = 64 * 1024


def create_app(
    db_path: Path | None = None, *, llm_settings: LLMSettings | None = None,
    classifier: Classifier | None = None, synthetic_actions: bool = False,
) -> FastAPI:
    path = database_path(db_path)
    settings, api_key = load_settings() if llm_settings is None else (llm_settings, "")
    store = AnalysisStore(path, settings)
    operations = OperationsStore(path)
    actions = ActionStore(path, synthetic=synthetic_actions)
    followups = FollowUpStore(actions)
    followup_engine = FollowUpEngine(followups, store, OpenAIClient(settings, api_key) if settings.mode == "live" else None)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        initialize_database(path)
        store.initialize()
        operations.initialize()
        actions.initialize()
        followups.initialize()
        yield

    app = FastAPI(title="ReviewLens API", version="0.6.0", lifespan=lifespan)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/workspace")
    def workspace() -> dict:
        with actions.connect() as db:
            stores = [row[0] for row in db.execute("SELECT DISTINCT store_id FROM reviews ORDER BY store_id")]
            synthetic = bool(db.execute("SELECT synthetic FROM action_tracking_settings WHERE singleton = 1").fetchone()[0])
            clock = db.execute("SELECT simulated_date FROM follow_up_demo_clock WHERE singleton = 1").fetchone()
        return {
            "stores": stores, "synthetic_demo": synthetic, "simulated_date": clock[0] if synthetic and clock else None,
            "mode": settings.mode, "model": settings.model_name,
        }

    @app.get("/api/reviews", response_model=ReviewPage)
    def get_reviews(
        limit: Annotated[int, Query(ge=1, le=200)] = 25,
        offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
        source: str | None = None,
        store_id: str | None = None,
    ) -> ReviewPage:
        return list_reviews(path, limit, offset, source, store_id)

    @app.post("/api/reviews/upload", response_model=ImportResult)
    def upload_reviews(file: Annotated[UploadFile, File()]) -> ImportResult:
        try:
            with TemporaryDirectory(prefix="reviewlens-upload-") as directory:
                incoming = Path(directory) / "reviews.csv"
                size = 0
                with incoming.open("wb") as output:
                    while chunk := file.file.read(CHUNK_BYTES):
                        size += len(chunk)
                        if size > MAX_CSV_BYTES:
                            raise HTTPException(status_code=413, detail="CSV exceeds 5 MiB.")
                        output.write(chunk)
                return import_reviews(incoming, path)
        except UnicodeError as error:
            raise HTTPException(status_code=422, detail="CSV must use UTF-8 encoding.") from error
        except (csv.Error, ValueError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.post("/api/reviews/sync", response_model=ImportResult)
    def sync_demo(request: SyncRequest) -> ImportResult:
        return import_reviews(DEMO_SNAPSHOTS[request.snapshot.value], path)

    app.include_router(router_for(store, settings, api_key, classifier))
    app.include_router(operations_router(operations, store, settings, api_key))
    app.include_router(action_router(actions))
    app.include_router(follow_up_router(followup_engine))
    return app
