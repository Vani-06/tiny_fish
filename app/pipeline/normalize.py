"""Stage 4a: normalise dates (ISO, IST), mode, type, region; 'not stated' for anything missing."""
from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta
from typing import Optional

import dateparser

from app.models import NOT_STATED, Event, RawEvent, SourceRef
from app.pipeline import extract as X
from app.pipeline.taxonomy import tag_themes


def parse_date(s: str, today: Optional[date] = None) -> Optional[date]:
    s = (s or "").strip()
    if not s or s.lower() == NOT_STATED:
        return None
    rel = re.search(r"(\d+|an?|one)\s*(hour|day|week|month)s?\s*(?:left|to go|remaining)", s, re.I)
    if rel:
        n = 1 if rel.group(1).lower() in ("a", "an", "one") else int(rel.group(1))
        unit = rel.group(2).lower()
        days = {"hour": 0, "day": n, "week": 7 * n, "month": 30 * n}[unit]
        return (today or date.today()) + timedelta(days=days)
    if re.match(r"^\d{4}-\d{2}-\d{2}T", s):
        return X.iso_to_ist_date(s)
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        try:
            return date.fromisoformat(s)
        except ValueError:
            return None
    found = X.find_dates(s, today)
    if found:
        return found[0][0]
    try:
        dt = dateparser.parse(s, settings={"DATE_ORDER": "DMY", "TIMEZONE": "Asia/Kolkata",
                                           "TO_TIMEZONE": "Asia/Kolkata", "PREFER_DATES_FROM": "future"})
    except Exception:
        dt = None
    return dt.date() if dt else None


def norm_mode(s: str) -> str:
    t = (s or "").lower()
    if "hybrid" in t:
        return "hybrid"
    if re.search(r"online|virtual|remote|digital", t):
        return "online"
    if re.search(r"offline|in[- ]?person|on[- ]?site|onsite|venue|campus", t):
        return "on-site"
    return NOT_STATED


def classify_type(name: str, text: str) -> str:
    n = (name or "").lower()
    t = (text or "")[:3000].lower()
    for kind, pat in (("hackathon", r"hack|buildathon|ideathon|makeathon|codathon|datathon|designathon|game jam"),
                      ("competition", r"contest|competition|challenge|ctf|olympiad"),
                      ("workshop", r"workshop|bootcamp|masterclass|study jam"),
                      ("conference", r"conference|summit|devfest|meetup|conclave|expo|io extended")):
        if re.search(pat, n):
            return kind
    for kind, pat in (("hackathon", r"hackathon"), ("competition", r"competition|contest"),
                      ("workshop", r"workshop"), ("conference", r"conference|summit|meetup")):
        if re.search(pat, t):
            return kind
    return "other"


def clean_name(s: str) -> str:
    s = re.sub(r"\s*[|·–-]\s*(luma|hack2skill|devfolio|unstop|home)\s*$", "", (s or "").strip(), flags=re.I)
    s = re.sub(r"[*_#`]+", "", s)
    return s.strip(" |·–-:\t")


def clean(s: str) -> str:
    s = re.sub(r"\s+", " ", (s or "")).strip()
    return s if s else NOT_STATED


def event_id(name: str, start: str) -> str:
    return hashlib.sha1(f"{name.lower()}|{start}".encode()).hexdigest()[:12]


def normalise(raw: RawEvent, today: Optional[date] = None) -> Event:
    today = today or date.today()
    s = parse_date(raw.start, today)
    e = parse_date(raw.end, today)
    d = parse_date(raw.deadline, today)
    if s and e and e < s:
        e = None
    mode = norm_mode(raw.mode)
    venue = clean(raw.venue)
    if mode == "online":
        region = "Online"
    elif venue != NOT_STATED:
        region = venue.split(",")[-1].strip() or venue
    else:
        region = NOT_STATED
    themes = list(dict.fromkeys([t for t in raw.themes if t and t.lower() != "no restrictions"] +
                                tag_themes(raw.name, " ".join(raw.themes), raw.page_text[:4000])))
    name = clean(clean_name(raw.name))
    return Event(
        id=event_id(name, s.isoformat() if s else ""),
        event_name=name,
        organiser=clean(raw.organiser),
        type=classify_type(raw.name, raw.page_text),  # type: ignore[arg-type]
        start_date=s.isoformat() if s else NOT_STATED,
        end_date=e.isoformat() if e else (s.isoformat() if s and not raw.end else NOT_STATED),
        registration_deadline=d.isoformat() if d else NOT_STATED,
        mode=mode, venue=venue, region=region,
        eligibility_text=clean(raw.eligibility_text)[:800],
        team_size=clean(raw.team_size), fee=clean(raw.fee), prize_pool=clean(raw.prize)[:200],
        themes=themes,
        event_url=raw.event_url or raw.registration_url,
        registration_url=raw.registration_url or raw.event_url,
        sources=[SourceRef(platform=raw.platform, url=raw.event_url or raw.source_url)],
        retrieved_at=raw.retrieved_at,
        page_text=raw.page_text, status_hint=raw.status_hint,
    )


def in_window(ev: Event, start: date, end: date) -> bool:
    """Keep events that overlap the window, or whose registration is still in the window. Undated events are kept
    (shown as 'coming soon / unverified')."""
    s = date.fromisoformat(ev.start_date) if ev.start_date != NOT_STATED else None
    e = date.fromisoformat(ev.end_date) if ev.end_date != NOT_STATED else s
    d = date.fromisoformat(ev.registration_deadline) if ev.registration_deadline != NOT_STATED else None
    if s is None and d is None:
        return True
    if s and s > end:
        return False
    if e and e >= start:
        return True
    if d and start <= d <= end:
        return True
    return False
