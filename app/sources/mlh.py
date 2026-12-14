"""MLH (community source): TinyFetch the season events page (server-rendered table)."""
from __future__ import annotations

import re
from datetime import date

from app.models import RawEvent, ScanRequest
from app.pipeline import extract as X
from app.sources.base import Emit, SourceFailure, now_iso
from app.sources.cards import cards_from_markdown
from app.tinyfish.client import TinyFish


def season_urls(today: date) -> list[str]:
    # MLH seasons run Jul -> Jun; season "2027" covers Jul 2026 - Jun 2027.
    season = today.year + 1 if today.month >= 7 else today.year
    return [f"https://www.mlh.com/seasons/{season}/events"]


def _ok(url: str) -> bool:
    u = url.lower()
    if "mlh.com/seasons" in u or "mlh.io/seasons" in u:
        return False
    bad = ("mlh.com/about", "mlh.com/code-of-conduct", "twitter.com", "x.com/", "facebook.com", "instagram.com",
           "linkedin.com", "youtube.com", "github.com/mlh", "mlh.com/sponsor", "mlh.com/privacy", "mlh.com/terms",
           "static.mlh", "s3.amazonaws", ".png", ".jpg", ".svg", "mlh.com/fellowship", "mlh.com/store", "mailto:")
    return not any(b in u for b in bad) and ("/events/" in u or "mlh" not in u)


async def collect(tf: TinyFish, req: ScanRequest, emit: Emit) -> list[RawEvent]:
    res, errs = await tf.fetch(season_urls(req.window_start), fmt="markdown")
    if not res:
        raise SourceFailure(f"MLH unreadable: {errs[0].get('error') if errs else 'no content'}")
    md = res[0].get("text") or ""
    src = res[0].get("url") or season_urls(req.window_start)[0]
    # only the upcoming section
    cut = re.search(r"past events", md, re.I)
    upcoming = md[: cut.start()] if cut and cut.start() > 200 else md
    events: list[RawEvent] = []
    for c in cards_from_markdown(upcoming, _ok, max_ctx=250):
        if not c["title"]:
            continue
        ds = X.find_dates(c["ctx"], req.window_start)
        if not ds:
            continue
        s, e, _ = ds[0]
        ctx = c["ctx"]
        mode = "online" if re.search(r"digital|online", ctx, re.I) else (
            "hybrid" if re.search(r"hybrid", ctx, re.I) else ("on-site" if re.search(r"in[- ]person", ctx, re.I) else ""))
        loc = ""
        m = re.search(r"\|\s*([A-Z][\w .'-]+,\s*[A-Z][\w .'-]+)\s*\|", ctx)
        if m:
            loc = m.group(1).strip()
        events.append(RawEvent(platform="MLH", source_url=src, name=c["title"][:150], organiser="MLH member event",
                               start=s.isoformat(), end=e.isoformat() if e else "", mode=mode, venue=loc,
                               event_url=c["url"], registration_url=c["url"], page_text=ctx[:1500],
                               retrieved_at=now_iso()))
    await emit({"type": "source_info", "source": "mlh", "msg": f"{len(events)} upcoming events in season table"})
    return events
