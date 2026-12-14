"""Shared helpers for source adapters (stage 2-3: discovery + extraction)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

from app.models import RawEvent
from app.pipeline import extract as X

Emit = Callable[[dict], Awaitable[None]]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SourceFailure(Exception):
    """Raised when a source cannot be read (blocked, login wall, timeout...). Reported, never bypassed."""


def raw_from_page(platform: str, url: str, text: str, title: str = "", html: str = "",
                  listing_hint: Optional[dict] = None) -> RawEvent:
    """Build a RawEvent from a detail page using JSON-LD when present, else text heuristics."""
    hint = listing_hint or {}
    ev = RawEvent(platform=platform, source_url=url, name=(hint.get("name") or title or "").strip(),
                  event_url=url, registration_url=hint.get("registration_url") or url,
                  page_text=text[:20000], retrieved_at=now_iso())
    for ld in X.jsonld_events(html):
        ev.name = ev.name or str(ld.get("name", ""))
        ev.start = ev.start or str(ld.get("startDate", ""))
        ev.end = ev.end or str(ld.get("endDate", ""))
        org = ld.get("organizer")
        if isinstance(org, list) and org:
            org = org[0]
        if isinstance(org, dict) and org.get("name"):
            ev.organiser = org["name"]
        loc = ld.get("location")
        if isinstance(loc, list) and loc:
            loc = loc[0]
        if isinstance(loc, dict):
            if "Virtual" in str(loc.get("@type", "")):
                ev.mode = "online"
            else:
                addr = loc.get("address")
                ev.venue = loc.get("name", "") + (f", {addr.get('addressLocality', '')}" if isinstance(addr, dict) else
                                                  (f", {addr}" if isinstance(addr, str) else ""))
        am = str(ld.get("eventAttendanceMode", ""))
        if "Online" in am:
            ev.mode = "online"
        elif "Mixed" in am:
            ev.mode = "hybrid"
        elif "Offline" in am:
            ev.mode = ev.mode or "on-site"
        status = str(ld.get("eventStatus", ""))
        if "Cancelled" in status or "Postponed" in status:
            ev.status_hint = "cancelled"
        break
    for k in ("start", "end", "deadline", "mode", "venue", "prize", "team_size", "fee", "eligibility_text", "organiser"):
        if hint.get(k) and (not getattr(ev, k, "") or getattr(ev, k) == "not stated"):
            setattr(ev, k, str(hint[k]))
    fill_from_text(ev, text)
    if hint.get("themes"):
        ev.themes = list(dict.fromkeys([*hint["themes"], *ev.themes]))
    if hint.get("status_hint"):
        ev.status_hint = hint["status_hint"]
    return ev


def fill_from_text(ev: RawEvent, text: str) -> None:
    """Fill only empty fields from page text. Never overwrites structured values."""
    if not text:
        return
    if not ev.start:
        s, e = X.find_event_dates(text)
        if s:
            ev.start = s.isoformat()
            if e and not ev.end:
                ev.end = e.isoformat()
    if not ev.deadline:
        d = X.find_deadline(text)
        if d:
            ev.deadline = d.isoformat()
    if not ev.mode:
        ev.mode = X.find_mode(text)
    if not ev.prize:
        ev.prize = X.find_prize(text)
    if not ev.team_size:
        ev.team_size = X.find_team_size(text)
    if not ev.fee:
        ev.fee = X.find_fee(text)
    if not ev.eligibility_text:
        ev.eligibility_text = X.find_eligibility(text)
    if not ev.page_text:
        ev.page_text = text[:20000]
