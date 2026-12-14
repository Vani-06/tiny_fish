"""Hack2skill (community source): TinyFetch the listing; TinyAgent fallback if it is JS-only."""
from __future__ import annotations

import re

from app import config
from app.models import RawEvent, ScanRequest
from app.pipeline import extract as X
from app.sources.agent_schema import EVENT_LIST_SCHEMA, listing_goal
from app.sources.base import Emit, SourceFailure, raw_from_page
from app.sources.cards import cards_from_markdown
from app.sources.unstop import to_raw
from app.tinyfish.client import TinyFish, TinyFishError

LISTING = "https://hack2skill.com/hackathons-listing"


def _ok(u: str) -> bool:
    u = u.lower()
    if "hack2skill.com" not in u:
        return False
    if any(b in u for b in ("listing", "login", "signup", "/blog", "/about", "/contact", "privacy", "terms", ".png", ".jpg",
                            "/partner", "/careers", "/pricing", "/host", "cookie", "policy", "refund", "/faq")):
        return False
    return bool(re.search(r"hack2skill\.com/(hack/|event/|[a-z0-9-]{6,}/?$)", u)) or "vision.hack2skill.com" in u


async def collect(tf: TinyFish, req: ScanRequest, emit: Emit) -> list[RawEvent]:
    res, errs = await tf.fetch([LISTING], fmt="markdown", links=True)
    md = (res[0].get("text") or "") if res else ""
    cards = cards_from_markdown(md, _ok)
    extra = [u for u in ((res[0].get("links") or []) if res else []) if _ok(u)]
    urls = list(dict.fromkeys([c["url"] for c in cards] + extra))[: config.MAX_DETAIL_PAGES_PER_SOURCE]
    events: list[RawEvent] = []
    if urls:
        await emit({"type": "source_info", "source": "hack2skill", "msg": f"{len(urls)} event pages on listing"})
        pages, _ = await tf.fetch(urls, fmt="html")
        for d in pages:
            html = d.get("text") or ""
            text = X.html_to_text(html) if "<" in html[:2000] else html
            ev = raw_from_page("Hack2skill", d.get("url"), text, title=d.get("title") or "", html=html)
            ev.source_url = LISTING
            if ev.name:
                events.append(ev)
    if not events:
        await emit({"type": "source_info", "source": "hack2skill", "msg": "listing is script-rendered — TinyAgent reading it"})
        try:
            r = await tf.agent(LISTING, listing_goal("This page lists hackathons on Hack2skill.", 12, req.interests),
                               output_schema=EVENT_LIST_SCHEMA, label="Hack2skill")
        except TinyFishError as e:
            raise SourceFailure(f"listing unreadable ({errs[0].get('error') if errs else 'no cards'}); agent: {e.code}")
        events = to_raw("Hack2skill", LISTING, (r or {}).get("events") or [], "https://hack2skill.com")
    if not events:
        raise SourceFailure("no events found on listing")
    return events
