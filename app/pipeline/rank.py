"""Stage 5b: rank by interest match, deadline urgency, prize pool, effort fit and eligibility — with an explanation."""
from __future__ import annotations

import math

from app.models import NOT_STATED, Event, ScanRequest
from app.pipeline.extract import prize_value_inr
from app.pipeline.taxonomy import keyword_hits

ELIG_PTS = {"eligible": 15, "likely eligible": 10, "unclear": 5, "not eligible": 0}
STATUS_ORDER = {"open": 0, "unverified": 1, "closed": 2, "cancelled": 3}


def score(ev: Event, req: ScanRequest) -> None:
    hay = " ".join([ev.event_name, " ".join(ev.themes), ev.page_text[:5000]])
    matched: list[str] = []
    for i in req.interests:
        if i in ev.themes or keyword_hits(i, hay):
            matched.append(i)
    extra = [k.strip().lower() for k in req.extra_keywords.split(",") if k.strip()]
    extra_hit = [k for k in extra if k in hay.lower()]
    interest = 40 * min(1.0, (len(matched) / max(1, len(req.interests))) * 1.5 + 0.15 * len(extra_hit))
    if not matched and not extra_hit and ("No Restrictions" in " ".join(ev.themes) or not ev.themes):
        interest = 8  # open-theme events still fit any interest a little

    d = ev.days_left
    if d is None:
        urgency = 5
    elif d < 0:
        urgency = 0
    elif d <= 3:
        urgency = 20
    elif d <= 7:
        urgency = 17
    elif d <= 14:
        urgency = 13
    elif d <= 30:
        urgency = 9
    else:
        urgency = 6

    pv = prize_value_inr(ev.prize_pool) if ev.prize_pool != NOT_STATED else 0
    prize = min(15.0, 15 * math.log10(1 + pv) / 6) if pv else 0  # ₹10 lakh ≈ full marks

    effort = 5.0
    if req.mode != "any":
        effort = 10 if ev.mode == req.mode else (6 if ev.mode == NOT_STATED else 1)
    elif ev.mode == "online":
        effort = 8
    if req.region and req.region.lower() in (ev.venue + " " + ev.region).lower():
        effort = min(10, effort + 4)

    elig = ELIG_PTS[ev.eligibility_label]
    total = interest + urgency + prize + effort + elig
    ev.score = round(total, 1)
    ev.score_breakdown = {"interest": round(interest, 1), "urgency": urgency, "prize": round(prize, 1),
                          "effort_fit": round(effort, 1), "eligibility": elig}
    why = []
    why.append(f"matches {', '.join(matched + extra_hit)}" if matched or extra_hit else "no direct interest match")
    if d is not None and d >= 0:
        why.append(f"{d} day{'s' if d != 1 else ''} left")
    if pv:
        why.append(f"prize {ev.prize_pool}")
    if ev.mode != NOT_STATED:
        why.append(ev.mode)
    why.append(ev.eligibility_label)
    ev.rank_reason = "; ".join(why)


def rank(events: list[Event], req: ScanRequest) -> list[Event]:
    for ev in events:
        score(ev, req)
    return sorted(events, key=lambda e: (STATUS_ORDER[e.status], e.eligibility_label == "not eligible", -e.score))
