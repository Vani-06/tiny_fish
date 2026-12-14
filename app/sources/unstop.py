"""Unstop: listing is behind a cookie/JS gate, so a TinyAgent (stealth browser) reads it."""
from __future__ import annotations

from app.models import RawEvent, ScanRequest
from app.sources.agent_schema import EVENT_LIST_SCHEMA, listing_goal
from app.sources.base import Emit, SourceFailure, now_iso
from app.tinyfish.client import TinyFish, TinyFishError

LISTING = "https://unstop.com/hackathons"


def to_raw(platform: str, src: str, items: list[dict], base: str) -> list[RawEvent]:
    out: list[RawEvent] = []
    for it in items:
        name = (it.get("name") or "").strip()
        url = (it.get("event_url") or "").strip()
        if not name:
            continue
        if url.startswith("/"):
            url = base.rstrip("/") + url
        if not url.startswith("http"):
            url = ""
        status_txt = (it.get("registration_status") or "").lower()
        hint = ""
        if any(k in status_txt for k in ("closed", "ended", "expired")):
            hint = "closed"
        elif any(k in status_txt for k in ("open", "left", "register", "apply", "live")):
            hint = "agent_open"
        out.append(RawEvent(
            platform=platform, source_url=src, name=name[:150], organiser=it.get("organiser") or "not stated",
            start=it.get("start_date") or "", end=it.get("end_date") or "", deadline=it.get("registration_deadline") or "",
            mode=it.get("mode") or "", venue=it.get("location") or "", prize=it.get("prize") or "",
            eligibility_text=it.get("eligibility") or "", team_size=it.get("team_size") or "", fee=it.get("fee") or "",
            themes=[t for t in (it.get("themes") or []) if isinstance(t, str)], event_url=url, registration_url=url,
            page_text=" ".join(str(v) for v in it.values() if isinstance(v, str)), status_hint=hint,
            retrieved_at=now_iso()))
    return out


async def collect(tf: TinyFish, req: ScanRequest, emit: Emit) -> list[RawEvent]:
    goal = listing_goal("This page lists hackathons on Unstop. If there is a filter for open/live registrations, apply it.",
                        15, req.interests)
    await emit({"type": "source_info", "source": "unstop", "msg": "TinyAgent (stealth browser) reading listing…"})
    try:
        res = await tf.agent(LISTING, goal, output_schema=EVENT_LIST_SCHEMA, stealth=True, label="Unstop")
    except TinyFishError as e:
        raise SourceFailure(f"TinyAgent failed: {e.code} {e.message[:120]}")
    items = res.get("events") if isinstance(res, dict) else None
    if not items:
        raise SourceFailure("agent returned no events (page may be blocked)")
    return to_raw("Unstop", LISTING, items, "https://unstop.com")
