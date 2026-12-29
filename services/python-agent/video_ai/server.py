import asyncio
import hmac
import logging
import os
from pathlib import Path
import tempfile

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from .language import respond
from .pipeline import analyze, inspect_frame


def authorize(authorization: str = Header(default="")):
    key = os.getenv("VIDEO_AI_TOKEN")
    if not key or not hmac.compare_digest(authorization.encode(), ("Bearer " + key).encode()):
        raise HTTPException(403)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(authorize)])
slots = asyncio.Semaphore(1)
queries = asyncio.Semaphore(4)


@app.post("/analyze")
async def process(request: Request):
    if slots.locked():
        raise HTTPException(429)
    async with slots, asyncio.timeout(3500):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "video.mp4"
            with path.open("wb") as out:
                async for part in request.stream():
                    if out.tell() + len(part) > 768 * 1024 * 1024:
                        raise HTTPException(413)
                    out.write(part)
            try:
                return await asyncio.to_thread(analyze, path)
            except Exception as exc:
                logging.warning("Video analysis failed (%s)", type(exc).__name__)
                raise HTTPException(422, "Analysis failed") from None


@app.post("/frame")
async def frame(request: Request, offset: float):
    if queries.locked():
        raise HTTPException(429)
    async with queries:
        data = bytearray()
        async for part in request.stream():
            data.extend(part)
            if len(data) > 4 * 1024 * 1024:
                raise HTTPException(413)
        try:
            return {"text": await asyncio.to_thread(inspect_frame, data, offset)}
        except (ValueError, OSError):
            raise HTTPException(422) from None


class Query(BaseModel):
    analysis: dict
    question: str = Field(min_length=1, max_length=500)
    at: float | None = Field(None, ge=0, le=7201)
    article: bool = False


@app.post("/respond")
async def answer(body: Query):
    if queries.locked():
        raise HTTPException(429)
    async with queries:
        return await asyncio.to_thread(respond, body.analysis, body.question, body.at, body.article)
