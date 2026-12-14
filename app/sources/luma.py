"""Luma: TinySearch discovers event pages on luma.com / lu.ma, TinyFetch reads each (JSON-LD Event).
Falls back to a TinyAgent on the Luma tech discovery page if search finds too little."""
from __future__ import annotations

import asyncio
import re
from urllib.parse import urlparse

from app import config
from app.models import RawEvent, ScanRequest
from app.pipeline import extract as X
from app.sources.agent_schema import EVENT_LIST_SCHEMA, listing_goal
from app.sources.base import Emit, SourceFailure, raw_from_page
from app.sources.unstop import to_raw
from app.tinyfish.client import TinyFish, TinyFishError

RESERVED = {"discover", "home", "signin", "login", "create", "pricing", "explore", "calendar", "user", "help",
            "legal", "privacy", "terms", "ios", "android", "download", "about", "careers", "blog", "tech", "ai",
            "crypto", "bengaluru", "mumbai", "delhi", "new-delhi", "chennai", "hyderabad", "pune", "india",
            "singapore", "tokyo", "dubai", "bangkok", "sf", "nyc", "london"}
TECHY = re.compile(r"hack|build|devfest|ai\b|developer|dev\b|code|coding|web3|startup|tech|gdg|ml\b|agent|llm|cloud|"
                   r"security|ctf|design|data|blockchain|open source|summit|meetup|workshop", re.I)


def is_event_url(u: str) -> bool:
    p = urlparse(u)
    if p.netloc.replace("www.", "") not in ("luma.com", "lu.ma"):
        return False
    parts = [x for x in p.path.split("/") if x]
    return len(parts) == 1 and parts[0].lower() not in RESERVED


async def collect(tf: TinyFish, req: ScanRequest, emit: Emit) -> list[RawEvent]:
    queries = [f"{i} hackathon India" for i in req.interests[:3]] + ["hackathon Bengaluru", "developer hackathon Chennai"]
    results = await asyncio.gather(*(tf.search(q, include_domains="luma.com,lu.ma", location="IN")
                                     for q in queries), return_exceptions=True)
    urls: list[str] = []
    for r in results:
        if isinstance(r, Exception):
            continue
        for item in r:
            u = (item.get("url") or "").split("?")[0]
            if is_event_url(u) and TECHY.search((item.get("title") or "") + " " + (item.get("snippet") or "")):
                urls.append(u)
    urls = list(dict.fromkeys(urls))[: config.MAX_DETAIL_PAGES_PER_SOURCE]
    await emit({"type": "source_info", "source": "luma", "msg": f"TinySearch found {len(urls)} Luma event pages"})
    events: list[RawEvent] = []
    if urls:
        pages, _ = await tf.fetch(urls, fmt="html")
        for d in pages:
            html = d.get("text") or ""
            text = X.html_to_text(html) if "<" in html[:2000] else html
            ev = raw_from_page("Luma", d.get("url"), text, title=(d.get("title") or "").replace(" · Luma", ""), html=html)
            if ev.start or X.jsonld_events(html):
                ev.source_url = "TinySearch: luma.com"
                events.append(ev)
    if len(events) < 3:
        try:
            await emit({"type": "source_info", "source": "luma", "msg": "few results — TinyAgent reading luma.com/tech"})
            res = await tf.agent("https://luma.com/tech",
                                 listing_goal("This is Luma's tech events discovery page. Focus on hackathons and "
                                              "developer events in India or online.", 12, req.interests),
                                 output_schema=EVENT_LIST_SCHEMA, label="Luma")
            events += to_raw("Luma", "https://luma.com/tech", (res or {}).get("events") or [], "https://luma.com")
        except TinyFishError as e:
            if not events:
                raise SourceFailure(f"search found nothing and agent failed: {e.code}")
    if not events:
        raise SourceFailure("no Luma events found for these interests")
    return events
