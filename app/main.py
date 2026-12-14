"""FastAPI app: serves the UI, streams scan progress (SSE over POST), and exports."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app import config, export
from app.models import INTEREST_TAGS, ScanRequest
from app.pipeline.run import SCANS, SOURCES, run_scan

STATIC = Path(__file__).resolve().parent.parent / "static"
app = FastAPI(title="Hackathon Radar")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/meta")
def meta():
    return {"interests": INTEREST_TAGS, "sources": {k: v[0] for k, v in SOURCES.items()},
            "api_key_configured": bool(config.api_key()), "max_agent_runs": config.MAX_AGENT_RUNS_PER_SCAN}


@app.post("/api/scan/stream")
async def scan_stream(req: ScanRequest):
    if not config.api_key():
        raise HTTPException(400, "TINYFISH_API_KEY is not set in .env")
    q: asyncio.Queue = asyncio.Queue()

    async def emit(ev: dict):
        await q.put(ev)

    async def worker():
        try:
            res = await run_scan(req, emit)
            await q.put({"type": "result", "result": res})
        except Exception as e:
            await q.put({"type": "error", "msg": f"{type(e).__name__}: {e}"})
        finally:
            await q.put(None)

    async def gen():
        task = asyncio.create_task(worker())
        try:
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if ev is None:
                    break
                yield f"data: {json.dumps(ev, default=str)}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/scan")
async def scan(req: ScanRequest):
    if not config.api_key():
        raise HTTPException(400, "TINYFISH_API_KEY is not set in .env")

    async def noop(_):
        return None
    return await run_scan(req, noop)


def _get(scan_id: str) -> dict:
    if scan_id not in SCANS:
        raise HTTPException(404, "scan not found (run a scan first)")
    return SCANS[scan_id]


@app.get("/api/export/{scan_id}.{fmt}")
def export_file(scan_id: str, fmt: str):
    res = _get(scan_id)
    name = f"hackathon-radar-{scan_id}"
    if fmt == "csv":
        return Response(export.to_csv(res), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
    if fmt == "json":
        return Response(export.to_json(res), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{name}.json"'})
    if fmt == "ics":
        return Response(export.to_ics(res), media_type="text/calendar",
                        headers={"Content-Disposition": f'attachment; filename="{name}.ics"'})
    if fmt == "txt":
        return PlainTextResponse(export.to_digest(res))
    raise HTTPException(400, "fmt must be csv, json, ics or txt")
