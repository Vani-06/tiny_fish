"""MLH (community source): TinyFetch the season events page; event links carry the name in utm_content."""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import parse_qs, urlparse

from app.models import RawEvent, ScanRequest
from app.pipeline import extract as X
from app.sources.base import Emit, SourceFailure, now_iso
from app.tinyfish.client import TinyFish


def season_url(today: date) -> str:
    # MLH seasons run Jul -> Jun; season "2027" covers Jul 2026 - Jun 2027.
    season = today.year + 1 if today.month >= 7 else today.year
    return f"https://www.mlh.com/seasons/{season}/events"


def link_map(links: list[str]) -> dict[str, str]:
    out = {}
    for u in links:
        q = parse_qs(urlparse(u).query)
        name = (q.get("utm_content") or [""])[0]
        if name and q.get("utm_campaign", [""])[0] == "events":
            out[name.strip().lower()] = u.split("?")[0]
    return out


def parse_events(md: str, today: date) -> list[dict]:
    cut = re.search(r"^##\s+Past", md, re.M)
    md = md[: cut.start()] if cut else md
    out = []
    for block in re.split(r"^(?=#### )", md, flags=re.M)[1:]:
        lines = [l.strip() for l in block.split("\n") if l.strip()]
        name = lines[0][5:].strip()
        rest = lines[1:5]
        ds = X.find_dates(" ".join(rest[:1]), today) if rest else []
        loc = rest[1] if len(rest) > 1 else ""
        fmt = rest[2] if len(rest) > 2 else ""
        mode = ("online" if re.search(r"digital|online", fmt, re.I) else
                "hybrid" if re.search(r"hybrid", fmt, re.I) else "on-site" if re.search(r"in-?person", fmt, re.I) else "")
        tags = re.sub(r"^(In-Person|Digital|Hybrid|Online)", "", fmt).strip()
        out.append({"name": name, "start": ds[0][0] if ds else None, "end": ds[0][1] if ds else None,
                    "loc": loc, "mode": mode, "tags": tags})
    return out


async def collect(tf: TinyFish, req: ScanRequest, emit: Emit) -> list[RawEvent]:
    url = season_url(req.window_start)
    res, errs = await tf.fetch([url], fmt="markdown", links=True)
    if not res or not res[0].get("text"):
        raise SourceFailure(f"MLH unreadable: {errs[0].get('error') if errs else 'no content'}")
    links = link_map(res[0].get("links") or [])
    events: list[RawEvent] = []
    for e in parse_events(res[0]["text"], req.window_start):
        if not e["start"]:
            continue
        link = links.get(e["name"].lower(), "")
        events.append(RawEvent(
            platform="MLH", source_url=url, name=e["name"], organiser="MLH member event",
            start=e["start"].isoformat(), end=e["end"].isoformat() if e["end"] else "", mode=e["mode"], venue=e["loc"],
            themes=[t for t in re.findall(r"[A-Z][a-z]+(?: School)?", e["tags"]) if t],
            event_url=link or url, registration_url=link, page_text=f"{e['name']} {e['loc']} {e['tags']}",
            eligibility_text=("High school students only (MLH 'High School' event tag)" if "High School" in e["tags"] else ""),
            retrieved_at=now_iso()))
    await emit({"type": "source_info", "source": "mlh", "msg": f"{len(events)} upcoming events in season table"})
    if not events:
        raise SourceFailure("no upcoming events parsed from season page")
    return events
