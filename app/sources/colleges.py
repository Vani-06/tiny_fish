"""College / tech-fest sites, discovered at run time with TinySearch (no hardcoded event URLs), read with TinyFetch."""
from __future__ import annotations

import asyncio
import re
from urllib.parse import urlparse

from app.models import RawEvent, ScanRequest
from app.pipeline import extract as X
from app.sources.base import Emit, SourceFailure, raw_from_page
from app.tinyfish.client import TinyFish

AGGREGATORS = ("devfolio.co", "unstop.com", "luma.com", "lu.ma", "mlh.com", "mlh.io", "hack2skill.com", "devpost.com",
               "linkedin.com", "instagram.com", "facebook.com", "x.com", "twitter.com", "youtube.com", "medium.com",
               "reddit.com", "quora.com", "wikipedia.org", "knowafest.com", "collegedunia", "shiksha.com")
COLLEGE_HOST = re.compile(r"(\.ac\.in|\.edu\.in|\.edu|\.nic\.in|iit|nit|iiit|bits|vit|fest|techfest|hackathon)", re.I)


async def collect(tf: TinyFish, req: ScanRequest, emit: Emit) -> list[RawEvent]:
    yr = req.window_start.year
    months = sorted({req.window_start.strftime("%B"), req.window_end.strftime("%B")})
    qs = [f"college hackathon {yr} registration open site:ac.in",
          f"techfest hackathon {' '.join(months)} {yr} registration IIT NIT",
          f"{req.interests[0]} hackathon {yr} college India register"]
    res = await asyncio.gather(*(tf.search(q, location="IN") for q in qs), return_exceptions=True)
    urls: list[str] = []
    for r in res:
        if isinstance(r, Exception):
            continue
        for it in r:
            u = it.get("url") or ""
            host = urlparse(u).netloc.lower()
            if not host or any(a in host for a in AGGREGATORS):
                continue
            if COLLEGE_HOST.search(host) or COLLEGE_HOST.search(u):
                urls.append(u)
    urls = list(dict.fromkeys(urls))[:12]
    await emit({"type": "source_info", "source": "colleges", "msg": f"TinySearch found {len(urls)} college/fest pages"})
    if not urls:
        raise SourceFailure("search returned no college pages")
    pages, errs = await tf.fetch(urls, fmt="markdown")
    events: list[RawEvent] = []
    for d in pages:
        text = d.get("text") or ""
        if not re.search(r"hackathon|hack|ideathon|codathon|buildathon|coding (?:contest|competition)", text, re.I):
            continue
        title = (d.get("title") or "").strip()
        ev = raw_from_page("College site", d.get("url"), text, title=title)
        ev.organiser = urlparse(d.get("url") or "").netloc
        ev.source_url = "TinySearch: college/fest sites"
        if ev.start or ev.deadline:  # must carry at least one real date to count as an event listing
            events.append(ev)
    if not events:
        raise SourceFailure(f"{len(pages)} pages read, none had a dated hackathon ({len(errs)} fetch errors)")
    return events
