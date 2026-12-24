import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter, FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import insights, system_overview
from app.api import system
from app.assistant import routes as assistant
from app.background import BackgroundRunner, Kind
from app.connectors import routes as connectors
from app.core.database import Database
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestLayer
from app.core.ratelimit import RateLimiter
from app.core.settings import Settings, get_settings
from app.embedding.client import RemoteEmbedder
from app.evaluation import routes as evaluation
from app.evaluation.service import Evaluator
from app.identity import accounts, organizations
from app.knowledge import bases, documents, uploads
from app.knowledge.storage import LocalStorage
from app.llm.client import LocalModel
from app.llm.models import CHAT_MODELS
from app.research import routes as research
from app.research.service import Researcher
from app.retrieval import routes as retrieval
from app.version import VERSION

MIGRATIONS = Path(__file__).parents[1] / "migrations"


def newest_revision() -> str:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    head = ScriptDirectory.from_config(config).get_current_head()
    if head is None:
        raise RuntimeError("No migrations found")
    return head


def background_runner(app: FastAPI) -> BackgroundRunner:
    s = app.state
    return BackgroundRunner(
        app,
        [  # in this order: somebody may be waiting for a report
            Kind("agent_runs", "claim_research", lambda run: Researcher(s.database, s.embedder, s.model).run(run)),
            Kind("eval_runs", "claim_evaluation", lambda run: Evaluator(s.database, s.embedder, s.model).run(run)),
        ],
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database: Database = app.state.database
        await database.verify_role()
        runner = asyncio.create_task(background_runner(app).run()) if settings.run_research else None
        yield
        if runner:
            runner.cancel()  # hands an unfinished run back, so the next start continues it
            await asyncio.gather(runner, return_exceptions=True)
        await asyncio.gather(*app.state.saving, return_exceptions=True)
        await app.state.model.close()
        await app.state.embedder.close()
        await app.state.limiter.close()
        await database.close()

    app = FastAPI(
        title="Colophon API",
        version=VERSION,
        lifespan=lifespan,
        openapi_url="/api/v1/openapi.json" if settings.docs_enabled else None,
        docs_url="/api/v1/docs" if settings.docs_enabled else None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.database = Database(settings)
    app.state.limiter = RateLimiter(settings.redis_url.get_secret_value())
    app.state.storage = LocalStorage(settings.storage_dir)
    app.state.embedder = RemoteEmbedder(settings.embedding_url, settings.embedding_model)
    app.state.model = LocalModel(
        settings.llm_url,
        CHAT_MODELS[settings.llm_model].name,
        settings.llm_key.get_secret_value() if settings.llm_key else "",
    )
    app.state.saving = set()  # answers that are being stored after their reader has left
    app.state.work_waiting = asyncio.Event()
    app.state.log = logging.getLogger("app.assistant")
    app.state.expected_revision = newest_revision()
    install_error_handlers(app)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(RequestLayer, max_body_bytes=settings.max_body_bytes, max_upload_bytes=settings.max_upload_bytes)
    app.include_router(system.router)
    v1 = APIRouter(prefix="/api/v1")
    for module in (
        accounts,
        organizations,
        bases,
        uploads,
        documents,
        retrieval,
        assistant,
        research,
        evaluation,
        insights,
        connectors,
        system_overview,
    ):
        v1.include_router(module.router)
    app.include_router(v1)
    return app
