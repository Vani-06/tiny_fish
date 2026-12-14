"""Stage 4b: merge cross-listed events (fuzzy name + dates within ±3 days, or same link). Keeps every source."""
from __future__ import annotations

import re
from datetime import date

from rapidfuzz import fuzz

from app.models import NOT_STATED, Event

STOP = re.compile(r"\b(hackathon|hack|the|20\d\d|2k\d\d|edition|season|by|at|presents|'?\d{2})\b", re.I)
PLATFORM_PRIORITY = {"College site": 0, "Devfolio": 1, "Unstop": 2, "Hack2skill": 3, "Luma": 4, "MLH": 5}


def norm_name(n: str) -> str:
    n = re.sub(r"[^a-z0-9 ]", " ", (n or "").lower())
    core = STOP.sub(" ", n)
    core = re.sub(r"\s+", " ", core).strip()
    return core or re.sub(r"\s+", " ", n).strip()


def compact(n: str) -> str:
    """'Hack VIT '27 Hackathon' -> 'hackvit' (spacing-insensitive comparison)."""
    n = re.sub(r"hackathon|2k\d\d|20\d\d|edition|season", "", (n or "").lower())
    return re.sub(r"[^a-z]", "", n)


def _url_key(u: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", (u or "").split("?")[0]).rstrip("/").lower()


def _d(s: str):
    return date.fromisoformat(s) if s and s != NOT_STATED else None


def same_event(a: Event, b: Event) -> bool:
    if a.registration_url and _url_key(a.registration_url) == _url_key(b.registration_url):
        return True
    na, nb = norm_name(a.event_name), norm_name(b.event_name)
    if not na or not nb:
        return False
    score = max(fuzz.token_set_ratio(na, nb), fuzz.ratio(compact(a.event_name), compact(b.event_name)))
    if score < 88:
        return False
    sa, sb = _d(a.start_date), _d(b.start_date)
    if sa and sb:
        return abs((sa - sb).days) <= 3
    return score >= 95  # no dates to compare: require near-identical names


def _better(cur: str, new: str) -> str:
    if cur == NOT_STATED or not cur:
        return new
    return cur


def merge(a: Event, b: Event) -> Event:
    """a absorbs b. Field values from the more authoritative platform win; gaps are filled from the other."""
    pa = min(PLATFORM_PRIORITY.get(s.platform, 9) for s in a.sources)
    pb = min(PLATFORM_PRIORITY.get(s.platform, 9) for s in b.sources)
    first, second = (a, b) if pa <= pb else (b, a)
    m = first.model_copy(deep=True)
    for f in ("organiser", "start_date", "end_date", "registration_deadline", "mode", "venue", "region",
              "eligibility_text", "team_size", "fee", "prize_pool"):
        setattr(m, f, _better(getattr(m, f), getattr(second, f)))
    m.themes = list(dict.fromkeys(first.themes + second.themes))
    seen = {(s.platform, s.url) for s in m.sources}
    for s in second.sources:
        if (s.platform, s.url) not in seen:
            m.sources.append(s)
    m.page_text = (first.page_text + "\n" + second.page_text)[:30000]
    m.status_hint = first.status_hint or second.status_hint
    m.retrieved_at = max(first.retrieved_at, second.retrieved_at)
    return m


def dedupe(events: list[Event]) -> tuple[list[Event], int]:
    out: list[Event] = []
    merged = 0
    for ev in events:
        for i, kept in enumerate(out):
            if same_event(kept, ev):
                out[i] = merge(kept, ev)
                merged += 1
                break
        else:
            out.append(ev)
    return out, merged
