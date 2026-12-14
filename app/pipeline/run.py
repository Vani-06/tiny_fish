"""Orchestrates the seven stages and streams progress events."""
from __future__ import annotations

import asyncio
import re
import time
import uuid
from collections import Counter
from datetime import date, datetime, timezone
from typing import Awaitable, Callable

from app import config
from app.models import Event, ScanRequest
from app.pipeline import dedup, eligibility, normalize, rank, verify
from app.sources import colleges, devfolio, hack2skill, luma, mlh, unstop
from app.sources.base import SourceFailure
from app.tinyfish.client import TinyFish, TinyFishError

SOURCES = {
    "devfolio": ("Devfolio", devfolio.collect),
    "unstop": ("Unstop", unstop.collect),
    "luma": ("Luma", luma.collect),
    "mlh": ("MLH", mlh.collect),
    "hack2skill": ("Hack2skill", hack2skill.collect),
    "colleges": ("College/fest sites", colleges.collect),
}

SCANS: dict[str, dict] = {}  # scan_id -> result (session memory, used for exports)

Emit = Callable[[dict], Awaitable[None]]


async def run_scan(req: ScanRequest, emit: Emit) -> dict:
    t0 = time.time()
    scan_id = uuid.uuid4().hex[:10]
    today = date.today()
    tf = TinyFish(progress=emit)
    await emit({"type": "stage", "stage": 1, "msg": "Profile validated", "scan_id": scan_id})

    coverage: dict[str, dict] = {}

    async def one(key: str):
        label, fn = SOURCES[key]
        coverage[key] = {"label": label, "status": "running", "found": 0, "reason": ""}
        await emit({"type": "source_start", "source": key, "label": label})
        s = time.time()
        try:
            raws = await asyncio.wait_for(fn(tf, req, emit), timeout=config.SOURCE_TIMEOUT_S)
            coverage[key].update(status="ok", found=len(raws), seconds=round(time.time() - s, 1))
            await emit({"type": "source_done", "source": key, "found": len(raws), "seconds": round(time.time() - s, 1)})
            return raws
        except asyncio.TimeoutError:
            reason = f"timed out after {config.SOURCE_TIMEOUT_S}s"
        except (SourceFailure, TinyFishError) as e:
            reason = str(e)
        except Exception as e:  # one bad source must never stop the scan
            reason = f"{type(e).__name__}: {e}"[:200]
        coverage[key].update(status="failed", reason=reason, seconds=round(time.time() - s, 1))
        await emit({"type": "source_failed", "source": key, "reason": reason})
        return []

    await emit({"type": "stage", "stage": 2, "msg": "Discovering & extracting from live sources"})
    keys = [k for k in req.sources if k in SOURCES]
    batches = await asyncio.gather(*(one(k) for k in keys))
    raws = [r for b in batches for r in b]

    await emit({"type": "stage", "stage": 4, "msg": f"Normalising {len(raws)} raw listings"})
    events: list[Event] = []
    for r in raws:
        try:
            events.append(normalize.normalise(r, today))
        except Exception:
            continue
    events = [e for e in events if normalize.in_window(e, req.window_start, req.window_end)
              and not re.search(r"sample listing|test event|dummy event", e.event_name, re.I)]
    events, merged = dedup.dedupe(events)
    await emit({"type": "stage", "stage": 4, "msg": f"{len(events)} distinct events after merging {merged} duplicates"})

    await emit({"type": "stage", "stage": 6, "msg": f"Verifying {len(events)} registration links live"})
    try:
        await verify.verify(tf, events, today)
    except TinyFishError as e:
        await emit({"type": "warn", "msg": f"verification partially failed: {e}"})
    events = [e for e in events if normalize.in_window(e, req.window_start, req.window_end)]
    events, merged2 = dedup.dedupe(events)
    verify.assert_no_stale_open(events, today)

    await emit({"type": "stage", "stage": 5, "msg": "Eligibility reasoning and ranking"})
    eligibility.apply(events, req.profile)
    events = rank.rank(events, req)
    if not req.include_closed:
        events = [e for e in events if e.status not in ("closed", "cancelled")]

    src_counts = Counter(s.platform for e in events for s in e.sources)
    open_n = sum(1 for e in events if e.status == "open")
    explanation = ""
    if len(events) < 15:
        failed = [f"{c['label']} ({c['reason']})" for c in coverage.values() if c["status"] == "failed"]
        explanation = (f"Only {len(events)} distinct events matched the {req.window_start}–{req.window_end} window. "
                       + (f"Sources that failed: {'; '.join(failed)}." if failed else "All sources were read; fewer events are listed right now."))
    result = {
        "scan_id": scan_id,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "request": req.model_dump(mode="json"),
        "events": [e.model_dump(mode="json") for e in events],
        "coverage": coverage,
        "source_counts": dict(src_counts),
        "stats": {"total": len(events), "open": open_n, "merged_duplicates": merged + merged2,
                  "raw_listings": len(raws), "seconds": round(time.time() - t0, 1),
                  "tinyfish": vars(tf.usage) | {"log": []}},
        "explanation": explanation,
    }
    SCANS[scan_id] = result
    return result
