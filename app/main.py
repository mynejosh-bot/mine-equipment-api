from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import Base, engine
from app.routers import auth, equipment, maintenance


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Fine for a demo. A production service would run Alembic migrations instead; see README.
    Base.metadata.create_all(engine)
    yield


app = FastAPI(
    title="Mine Equipment API",
    description="Equipment register, maintenance and reliability metrics for an open-pit mine. "
    "All times are UTC.",
    version="0.1.0",
    lifespan=lifespan,
)
app.include_router(auth.router)
app.include_router(equipment.router)
app.include_router(maintenance.router)


@app.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    return {"status": "ok"}
