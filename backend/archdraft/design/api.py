"""Independent endpoints for the functional architecture-design screen."""

import asyncio
import contextlib
import json
import os
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from archdraft.config import ConfigError
from archdraft.design import engine
from archdraft.design.contracts import DesignRequest, DesignResult
from archdraft.design.providers import configurations

router = APIRouter(prefix="/api/design", tags=["Functional architecture design"])


@router.get("/health")
def health() -> dict[str, Any]:
    return {
        "branches": [
            {
                "branch": letter,
                "provider": cfg.provider,
                "model": cfg.model,
                "configured": bool(os.getenv(cfg.key_env)),
                "fallbacks": cfg.fallbacks,
            }
            for letter, cfg in configurations().items()
        ]
    }


@router.get("/runs")
def runs() -> list[dict[str, Any]]:
    return engine.history()


@router.get("/runs/{run_id}")
def run(run_id: str) -> DesignResult:
    result = engine.load(run_id)
    if result is None:
        raise HTTPException(404, "Design run not found.")
    return result


@router.post("/generate")
async def generate(request: DesignRequest) -> DesignResult:
    try:
        return await engine.generate(request)
    except (ValueError, ConfigError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/generate/stream")
async def stream(request: DesignRequest) -> StreamingResponse:
    try:
        engine.prepare(request)
        from archdraft.design.providers import check_configuration

        check_configuration(configurations())
    except (ValueError, ConfigError) as exc:
        raise HTTPException(422, str(exc)) from exc
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def progress(item: dict[str, Any]) -> None:
        await queue.put(item)

    async def worker() -> None:
        try:
            result = await engine.generate(request, progress)
            await queue.put({"type": "result", "result": result.model_dump(mode="json")})
        except Exception:
            await queue.put(
                {
                    "type": "error",
                    "detail": "The design run failed unexpectedly. Check the backend log.",
                }
            )
        finally:
            await queue.put(None)

    async def lines() -> AsyncIterator[str]:
        task = asyncio.create_task(worker())
        try:
            while (item := await queue.get()) is not None:
                yield json.dumps(item) + "\n"
        finally:
            if not task.done():
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    return StreamingResponse(lines(), media_type="application/x-ndjson")
