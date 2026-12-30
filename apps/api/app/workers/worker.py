import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi import status as http_status

from app.services.ingestion import process_ingestion_job, record_ingestion_failure
from app.workers.queue import cancel_consumer, is_consumer_ready, run_ingestion_consumer


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    consumer = asyncio.create_task(
        run_ingestion_consumer(process_ingestion_job, record_ingestion_failure)
    )
    try:
        yield
    finally:
        await cancel_consumer(consumer)


app = FastAPI(title="codebase-intelligence-worker", version="0.1.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "worker"}


@app.get("/ready")
async def ready() -> dict[str, str]:
    if not is_consumer_ready():
        raise HTTPException(
            status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ingestion queue consumer is not connected",
        )
    return {"status": "ready", "service": "worker"}


@app.get("/status")
async def status() -> dict[str, str]:
    return {
        "status": "listening" if is_consumer_ready() else "connecting",
        "service": "worker",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.workers.worker:app", host="0.0.0.0", port=8001, reload=False)
