"""Devfolio: TinyFetch the public listing (server-rendered) and each hackathon microsite."""
from __future__ import annotations

import re

from app import config
from app.models import RawEvent, ScanRequest
from app.pipeline import extract as X
from app.sources.base import Emit, SourceFailure, now_iso, raw_from_page
from app.tinyfish.client import TinyFish

LISTING = "https://devfolio.co/hackathons"
SKIP_SUB = {"www", "api", "assets", "guide", "status", "blog", "org", "docs"}


def _site(slug: str) -> str:
    return f"https://{slug}.devfolio.co/"


def parse_listing_json(raw_html: str) -> list[dict]:
    nd = X.next_data(raw_html)
    if not nd:
        return []
    out: list[dict] = []
    try:
        queries = nd["props"]["pageProps"]["dehydratedState"]["queries"]
    except (KeyError, TypeError):
        return []
    for q in queries:
        data = (q.get("state") or {}).get("data") or {}
        if not isinstance(data, dict):
            continue
        for bucket in ("open_hackathons", "upcoming_hackathons"):
            for h in data.get(bucket) or []:
                h = dict(h)
                h["_bucket"] = bucket
                out.append(h)
    return out


def _hint_from_json(h: dict) -> dict:
    st = h.get("settings") or {}
    themes = [t.get("theme", {}).get("name", "") for t in h.get("themes") or [] if isinstance(t, dict)]
    return {
        "name": h.get("name", ""),
        "start": h.get("starts_at", "") or "",
        "end": h.get("ends_at", "") or "",
        "deadline": st.get("reg_ends_at") or "",
        "mode": "online" if h.get("is_online") else ("on-site" if h.get("is_online") is False else ""),
        "registration_url": st.get("external_apply_url") or _site(h["slug"]),
        "themes": [t for t in themes if t],
        "status_hint": "open" if h.get("_bucket") == "open_hackathons" else "upcoming",
        "reg_starts_at": st.get("reg_starts_at") or "",
    }


def _detail_from_json(raw_html: str) -> dict:
    """Pull venue/prizes/description from a microsite's embedded data, when present."""
    nd = X.next_data(raw_html)
    out: dict = {}
    if not nd:
        return out
    try:
        for q in nd["props"]["pageProps"]["dehydratedState"]["queries"]:
            data = (q.get("state") or {}).get("data")
            items = data if isinstance(data, list) else [data]
            for it in items:
                hs = it.get("hackathons") if isinstance(it, dict) else None
                if isinstance(hs, list) and hs:
                    h = hs[0]
                    loc = ", ".join(x for x in [h.get("location"), h.get("city"), h.get("country")] if x)
                    if loc:
                        out["venue"] = loc
                    desc = (h.get("desc") or "") + "\n" + (h.get("tagline") or "")
                    out["desc"] = desc
                    prizes = h.get("prizes") or []
                    if prizes:
                        out["prize_text"] = "; ".join(
                            f"{p.get('name', '')} {p.get('amount', '') or ''} {p.get('currency', '') or ''}".strip()
                            for p in prizes if isinstance(p, dict))
                    return out
    except (KeyError, TypeError, AttributeError):
        pass
    return out


async def collect(tf: TinyFish, req: ScanRequest, emit: Emit) -> list[RawEvent]:
    res, errs = await tf.fetch([LISTING], fmt="html")
    if not res:
        raise SourceFailure(f"listing unreadable: {errs[0].get('error') if errs else 'no content'}")
    raw = res[0].get("text") or ""
    hints = [_hint_from_json(h) for h in parse_listing_json(raw)]
    urls: list[str]
    if hints:
        urls = [h["registration_url"] if "devfolio.co" in h["registration_url"] else None for h in hints]
        urls = [u for u in urls if u]
    else:
        # fallback: markdown + links, find microsites
        res, errs = await tf.fetch([LISTING], fmt="markdown", links=True)
        links = (res[0].get("links") or []) if res else []
        text = (res[0].get("text") or "") if res else ""
        cand = set(links) | set(re.findall(r"https://[a-z0-9-]+\.devfolio\.co/?", text))
        urls = []
        for u in cand:
            m = re.match(r"https://([a-z0-9-]+)\.devfolio\.co/?$", u)
            if m and m.group(1) not in SKIP_SUB:
                urls.append(_site(m.group(1)))
    await emit({"type": "source_info", "source": "devfolio", "msg": f"{len(urls)} hackathons on listing"})
    urls = urls[: config.MAX_DETAIL_PAGES_PER_SOURCE]
    by_url = {h["registration_url"]: h for h in hints}

    details, derrs = await tf.fetch(urls, fmt="html")
    got = set()
    events: list[RawEvent] = []
    for d in details:
        url = d.get("url") or d.get("final_url")
        html = d.get("text") or ""
        text = X.html_to_text(html) if "<" in html[:2000] else html
        extra = _detail_from_json(html)
        hint = dict(by_url.get(url) or by_url.get(url.rstrip("/") + "/") or {})
        if extra.get("venue"):
            hint["venue"] = extra["venue"]
        if extra.get("prize_text"):
            hint["prize"] = extra["prize_text"]
        ev = raw_from_page("Devfolio", url, (extra.get("desc", "") + "\n" + text), title=d.get("title") or "",
                           html=html, listing_hint=hint)
        ev.organiser = ev.organiser if ev.organiser != "not stated" else ev.name
        ev.source_url = LISTING
        events.append(ev)
        got.add(url)
    # listing-only fallback for microsites that failed to fetch (still real listing data)
    for h in hints:
        if h["registration_url"] not in got and h["registration_url"] in urls:
            ev = RawEvent(platform="Devfolio", source_url=LISTING, name=h["name"], start=h["start"], end=h["end"],
                          deadline=h["deadline"], mode=h["mode"], themes=h["themes"], event_url=h["registration_url"],
                          registration_url=h["registration_url"], status_hint=h["status_hint"], retrieved_at=now_iso())
            events.append(ev)
    return events
