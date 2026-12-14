"""Devfolio: TinyFetch the public listing (cards + microsite links) and each hackathon microsite."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from rapidfuzz import fuzz

from app import config
from app.models import RawEvent, ScanRequest
from app.sources.base import Emit, SourceFailure, fill_from_text, now_iso
from app.tinyfish.client import TinyFish

LISTING = "https://devfolio.co/hackathons"
SKIP_SUB = {"www", "api", "assets", "guide", "status", "blog", "org", "docs"}
RE_SITE = re.compile(r"^https://([a-z0-9-]+)\.devfolio\.co/?$")
RE_COUNTDOWN = re.compile(r"close[sd]?\s+in\s*(\d+)\s*d\s*:\s*(\d+)\s*h\s*:\s*(\d+)\s*m", re.I)


def parse_cards(md: str) -> list[dict]:
    """Cards under '## Open' and '## Upcoming' (stops at '## Past')."""
    cut = re.search(r"^##\s+Past", md, re.M)
    md = md[: cut.start()] if cut else md
    cards = []
    section = ""
    for block in re.split(r"^(?=##+ )", md, flags=re.M):
        head = block.split("\n", 1)[0]
        if head.startswith("## "):
            section = head[3:].strip().lower()
            continue
        if not head.startswith("### "):
            continue
        name = head[4:].strip()
        lines = [l.strip() for l in block.split("\n")[1:] if l.strip()]
        themes, in_theme = [], False
        mode, status, starts = "", "", ""
        for l in lines:
            if l == "Theme":
                in_theme = True
                continue
            if in_theme and l.startswith("+"):
                in_theme = False
            elif in_theme:
                themes.append(l)
                continue
            if l in ("Online", "Offline", "Hybrid"):
                mode = {"Online": "online", "Offline": "on-site", "Hybrid": "hybrid"}[l]
            elif l in ("Open", "Upcoming", "Ended", "Closed"):
                status = l.lower()
            elif m := re.match(r"(Starts|Opens|Started|Ends)\s+(\d{1,2}/\d{1,2}/\d{2,4})", l):
                starts = m.group(2) if m.group(1) in ("Starts", "Started") else starts
        cards.append({"name": name, "themes": themes, "mode": mode, "status": status or section, "starts": starts})
    return cards


def match_links(cards: list[dict], links: list[str]) -> None:
    sites = []
    for u in links:
        m = RE_SITE.match(u)
        if m and m.group(1) not in SKIP_SUB:
            sites.append((m.group(1), f"https://{m.group(1)}.devfolio.co/"))
    sites = list(dict.fromkeys(sites))
    used = set()
    for i, c in enumerate(cards):
        key = re.sub(r"[^a-z0-9]", "", c["name"].lower())
        best, best_s = None, 0
        for slug, url in sites:
            if url in used:
                continue
            s = fuzz.partial_ratio(re.sub(r"[^a-z0-9]", "", slug), key)
            if s > best_s:
                best, best_s = url, s
        if best and best_s >= 70:
            c["url"] = best
            used.add(best)
    # order fallback for unmatched cards (listing and links share order)
    rest = [u for _, u in sites if u not in used]
    for c in cards:
        if "url" not in c and rest:
            c["url"] = rest.pop(0)


def deadline_from_countdown(text: str) -> str:
    m = RE_COUNTDOWN.search(text)
    if not m:
        return ""
    d, h, mi = (int(x) for x in m.groups())
    dt = datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(days=d, hours=h, minutes=mi)
    return dt.date().isoformat()


async def collect(tf: TinyFish, req: ScanRequest, emit: Emit) -> list[RawEvent]:
    res, errs = await tf.fetch([LISTING], fmt="markdown", links=True)
    if not res or not res[0].get("text"):
        raise SourceFailure(f"listing unreadable: {errs[0].get('error') if errs else 'no content'}")
    cards = parse_cards(res[0]["text"])
    match_links(cards, res[0].get("links") or [])
    cards = [c for c in cards if c.get("url")][: config.MAX_DETAIL_PAGES_PER_SOURCE]
    await emit({"type": "source_info", "source": "devfolio", "msg": f"{len(cards)} open/upcoming hackathons on listing"})
    if not cards:
        raise SourceFailure("no hackathon cards found on listing")

    details, _ = await tf.fetch([c["url"] for c in cards], fmt="markdown")
    by_url = {d.get("url"): d for d in details}
    events: list[RawEvent] = []
    for c in cards:
        d = by_url.get(c["url"]) or {}
        text = d.get("text") or ""
        ev = RawEvent(platform="Devfolio", source_url=LISTING, name=c["name"], themes=c["themes"], mode=c["mode"],
                      event_url=c["url"], registration_url=c["url"], status_hint="open" if c["status"] == "open" else "",
                      page_text=text[:20000], retrieved_at=now_iso())
        if text:
            ev.deadline = deadline_from_countdown(text)
            m = re.search(r"Hosted by\s+(.{2,80}?)\s+Organizer", text, re.S)
            if m:
                ev.organiser = re.sub(r"\s+", " ", m.group(1)).strip()
            if ev.mode == "on-site":
                m = re.search(r"Happening\s*\n+\s*([^\n]{3,120})", text)
                if m and m.group(1).strip().lower() not in ("online", "offline"):
                    ev.venue = m.group(1).strip()
            fill_from_text(ev, text)
        if not ev.start and c["starts"]:
            ev.start = c["starts"]
        events.append(ev)
    return events
