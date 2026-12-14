"""Stage 6: verification. Re-open every registration link live (TinyFetch, ttl=0) and decide the status.

Guarantee (FR-3.4): an event is 'open' only if (a) its dates/deadline have not passed AND (b) its registration page was
confirmed live at run time (or, for sites a plain fetch cannot read, a live TinyAgent browser saw registration open).
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from app.models import NOT_STATED, Event, RawEvent
from app.pipeline import extract as X
from app.sources.base import fill_from_text
from app.tinyfish.client import TinyFish

import re
GATE = re.compile(r"enable cookies|cookies disabled|enable javascript|checking your browser|verify you are human|"
                  r"access denied|just a moment", re.I)
DEAD = {"page_not_found", "target_http_error", "invalid_url", "invalid_redirect_url", "target_unreachable"}
BLOCKED = {"bot_blocked", "login_required", "timeout", "proxy_error", "empty_content", "TIMEOUT", "NETWORK"}


def _d(s: str) -> Optional[date]:
    return date.fromisoformat(s) if s and s != NOT_STATED else None


def date_status(ev: Event, today: date) -> Optional[tuple[str, str]]:
    """Status decided purely from dates (None if dates don't decide it)."""
    s, e, d = _d(ev.start_date), _d(ev.end_date), _d(ev.registration_deadline)
    if e and e < today:
        return "closed", f"Event ended on {e.isoformat()}."
    if not e and s and s < today and not d:
        return "closed", f"Event started on {s.isoformat()} and no later registration date is stated."
    if d and d < today:
        return "closed", f"Registration deadline {d.isoformat()} has passed."
    return None


def compute_days_left(ev: Event, today: date) -> Optional[int]:
    d = _d(ev.registration_deadline) or _d(ev.start_date)
    return (d - today).days if d else None


def decide(ev: Event, fetch_ok: bool, fetch_err: str, page_text: str, today: date) -> tuple[str, str]:
    ds = date_status(ev, today)
    if ds:
        return ds
    if ev.status_hint == "cancelled":
        return "cancelled", "Source marks the event as cancelled/postponed."
    if fetch_ok:
        sig = X.page_status_signals(page_text)
        if sig["cancelled"] and not sig["open_cta"]:
            return "cancelled", f"Registration page says “{sig['cancel_phrase']}”."
        if sig["closed"]:
            return "closed", f"Registration page says “{sig['closed_phrase']}”."
        if ev.status_hint == "closed":
            return "closed", "Listing shows registration closed."
        if ev.start_date == NOT_STATED and ev.registration_deadline == NOT_STATED:
            return "unverified", "Page is live but no dates are published yet (coming soon)."
        return "open", "Registration page is live and shows no closed notice."
    if fetch_err in DEAD:
        return "unverified", f"Registration link did not load ({fetch_err})."
    if ev.status_hint == "agent_open":
        return "open", "Plain fetch is blocked on this site, but a live TinyAgent browser saw registration open on the listing."
    if ev.status_hint == "closed":
        return "closed", "Listing shows registration closed."
    return "unverified", f"Could not re-open the registration page ({fetch_err or 'not checked'}); confirm manually."


async def verify(tf: TinyFish, events: list[Event], today: Optional[date] = None) -> None:
    today = today or date.today()
    # skip network for events already closed by their dates (saves calls)
    to_check = [ev for ev in events if not date_status(ev, today) and ev.registration_url]
    urls = [ev.registration_url for ev in to_check]
    results, errors = await tf.fetch(urls, fmt="markdown", live=True) if urls else ([], [])
    by_url: dict[str, dict] = {}
    for r in results:
        for k in (r.get("url"), r.get("final_url")):
            if k:
                by_url[k] = r
    err_by_url = {e.get("url"): e.get("error", "error") for e in errors}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for ev in events:
        r = by_url.get(ev.registration_url)
        text = (r.get("text") or "") if r else ""
        if text and GATE.search(text[:3000]) and len(text) < 3000:
            # cookie / JS / bot interstitial: the page did not really load
            err_by_url[ev.registration_url] = "bot_blocked"
            r, text = None, ""
        if r and text:
            # enrich empty fields from the live registration page (never overwrite source values)
            tmp = RawEvent(platform="", source_url="", name=ev.event_name,
                           start="" if ev.start_date == NOT_STATED else ev.start_date,
                           end="" if ev.end_date == NOT_STATED else ev.end_date,
                           deadline="" if ev.registration_deadline == NOT_STATED else ev.registration_deadline,
                           mode="" if ev.mode == NOT_STATED else ev.mode,
                           prize="" if ev.prize_pool == NOT_STATED else ev.prize_pool,
                           team_size="" if ev.team_size == NOT_STATED else ev.team_size,
                           fee="" if ev.fee == NOT_STATED else ev.fee,
                           eligibility_text="" if ev.eligibility_text == NOT_STATED else ev.eligibility_text)
            fill_from_text(tmp, text)
            from app.pipeline.normalize import norm_mode, parse_date
            if ev.start_date == NOT_STATED and tmp.start:
                ev.start_date = (parse_date(tmp.start, today) or today).isoformat()
            if ev.end_date == NOT_STATED and tmp.end:
                pe = parse_date(tmp.end, today)
                ev.end_date = pe.isoformat() if pe else NOT_STATED
            if ev.registration_deadline == NOT_STATED and tmp.deadline:
                pd = parse_date(tmp.deadline, today)
                ev.registration_deadline = pd.isoformat() if pd else NOT_STATED
            if ev.mode == NOT_STATED and tmp.mode:
                ev.mode = norm_mode(tmp.mode)
            for f_ev, f_tmp in (("prize_pool", "prize"), ("team_size", "team_size"), ("fee", "fee"),
                                ("eligibility_text", "eligibility_text")):
                if getattr(ev, f_ev) == NOT_STATED and getattr(tmp, f_tmp):
                    setattr(ev, f_ev, getattr(tmp, f_tmp)[:800])
            ev.page_text = (ev.page_text + "\n" + text)[:30000]
        checked = ev in to_check
        ev.status, ev.status_reason = decide(ev, bool(r and text), err_by_url.get(ev.registration_url, "" if checked else ""),
                                             text, today)  # type: ignore[assignment]
        ev.verified_at = now if checked else ""
        ev.days_left = compute_days_left(ev, today)


def assert_no_stale_open(events: list[Event], today: Optional[date] = None) -> None:
    """Final guard for FR-3.4: nothing past can be shown as open."""
    today = today or date.today()
    for ev in events:
        if ev.status == "open" and date_status(ev, today):
            ev.status, ev.status_reason = date_status(ev, today)  # type: ignore[assignment,misc]
