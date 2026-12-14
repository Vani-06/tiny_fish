"""Heuristic field extraction from page text/HTML. Never invents values: if a field is not found it stays ''."""
from __future__ import annotations

import html as htmlmod
import json
import re
from datetime import date, datetime, timedelta
from typing import Optional

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MON = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_ORD = r"(?:st|nd|rd|th)?"
_DASH = r"\s*(?:-|–|—|to|till|until)\s*"

# "Dec 16 - 19, 2026", "January 8, 2027", "Jan 30 – Feb 1, 2027"
RE_MDY = re.compile(
    rf"\b{_MON}\s+(\d{{1,2}})(?!\d){_ORD}(?:{_DASH}(?:{_MON}\s+)?(\d{{1,2}})(?!\d){_ORD})?,?\s*(\d{{4}})?", re.I)
# "16th - 18th January 2027", "8 Jan 2027", "30 Jan - 1 Feb 2027"
RE_DMY = re.compile(
    rf"\b(\d{{1,2}})(?!\d){_ORD}\s*(?:{_MON})?(?:{_DASH}(\d{{1,2}})(?!\d){_ORD})?\s+{_MON},?\s*(\d{{4}})?", re.I)
RE_ISO = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})")
RE_NUM = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})\b")

DEADLINE_KW = re.compile(
    r"(deadline|last date|registrations? (?:close|closes|ends|end)|applications? (?:close|closes|due)|apply by|"
    r"register by|registration ends|closes on|submission(?:s)? (?:due|deadline))", re.I)
EVENT_KW = re.compile(r"(event date|dates?:|when:|starts|happening|hackathon (?:on|date)|runs from|schedule|day 1)", re.I)


def _mon(tok: str) -> int:
    return MONTHS[tok.lower()[:3]]


def _infer_year(month: int, day: int, today: date) -> int:
    y = today.year
    try:
        if date(y, month, day) < today - timedelta(days=120):
            return y + 1
    except ValueError:
        pass
    return y


def _safe(y: int, m: int, d: int) -> Optional[date]:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_dates(text: str, today: Optional[date] = None) -> list[tuple[date, Optional[date], int]]:
    """Return list of (start, end|None, position) found in text."""
    today = today or date.today()
    out: list[tuple[date, Optional[date], int]] = []
    for m in RE_MDY.finditer(text):
        m1, d1, m2, d2, y = m.group(1), int(m.group(2)), m.group(3), m.group(4), m.group(5)
        mo1 = _mon(m1)
        yr = int(y) if y else _infer_year(mo1, d1, today)
        s = _safe(yr, mo1, d1)
        if not s:
            continue
        e = None
        if d2:
            mo2 = _mon(m2) if m2 else mo1
            e = _safe(yr + (1 if mo2 < mo1 else 0), mo2, int(d2))
        out.append((s, e, m.start()))
    for m in RE_DMY.finditer(text):
        d1, m1, d2, m2, y = int(m.group(1)), m.group(2), m.group(3), m.group(4), m.group(5)
        mo2 = _mon(m2)
        mo1 = _mon(m1) if m1 else mo2
        yr = int(y) if y else _infer_year(mo1, d1, today)
        s = _safe(yr - (1 if mo1 > mo2 else 0), mo1, d1)
        if not s:
            continue
        e = _safe(yr, mo2, int(d2)) if d2 else None
        out.append((s, e, m.start()))
    for m in RE_ISO.finditer(text):
        s = _safe(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if s:
            out.append((s, None, m.start()))
    for m in RE_NUM.finditer(text):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 100 else y
        s = _safe(y, mo, d)  # Indian sites use DD/MM
        if s:
            out.append((s, None, m.start()))
    # keep plausible years only
    out = [o for o in out if today.year - 1 <= o[0].year <= today.year + 2]
    # prefer ranges, drop matches starting inside an earlier match
    out.sort(key=lambda o: (o[2], o[1] is None))
    dedup: list[tuple[date, Optional[date], int]] = []
    for o in out:
        if dedup and o[2] - dedup[-1][2] < 18 and (o[0] == dedup[-1][0] or dedup[-1][1] is not None or o[0] > dedup[-1][0]):
            continue
        dedup.append(o)
    return dedup


def _lines(text: str) -> list[str]:
    return [l.strip() for l in re.split(r"[\n\r]+", text) if l.strip()]


def find_deadline(text: str, today: Optional[date] = None) -> Optional[date]:
    lines = _lines(text)
    for i, line in enumerate(lines):
        if DEADLINE_KW.search(line):
            window = line + " " + (lines[i + 1] if i + 1 < len(lines) else "")
            ds = find_dates(window, today)
            if ds:
                return ds[0][0]
    return None


def find_event_dates(text: str, today: Optional[date] = None) -> tuple[Optional[date], Optional[date]]:
    lines = _lines(text)
    for i, line in enumerate(lines):
        if EVENT_KW.search(line) and not DEADLINE_KW.search(line):
            window = line + " " + (lines[i + 1] if i + 1 < len(lines) else "")
            ds = find_dates(window, today)
            if ds:
                return ds[0][0], ds[0][1]
    # fallback: first date range (start+end) in text, else first date not in a deadline line
    all_d = find_dates(text, today)
    for s, e, _ in all_d:
        if e:
            return s, e
    for line in lines:
        if DEADLINE_KW.search(line):
            continue
        ds = find_dates(line, today)
        if ds:
            return ds[0][0], ds[0][1]
    return None, None


RE_MONEY = re.compile(
    r"(₹|\brs\.?|\binr|\$|\busd|us\$)\s?(\d[\d,]*(?:\.\d+)?)\s*(k\b|lakhs?|lacs?|l\b|cr(?:ores?)?|million|m\b)?"
    r"|(\d[\d,]*(?:\.\d+)?)\s*(k|lakhs?|lacs?|cr(?:ores?)?)\b\s*(?:inr|rupees|₹)?", re.I)


def money_to_inr(cur: str, num: str, unit: str) -> float:
    try:
        v = float(num.replace(",", ""))
    except ValueError:
        return 0.0
    u = (unit or "").lower()
    if u.startswith("k"):
        v *= 1e3
    elif u.startswith("la") or u == "l":
        v *= 1e5
    elif u.startswith("cr"):
        v *= 1e7
    elif u.startswith("m"):
        v *= 1e6
    if cur and ("$" in cur or "usd" in cur.lower()):
        v *= 85
    return v


def find_prize(text: str) -> str:
    """Returns the prize phrase exactly as written near the word 'prize', or ''."""
    for line in _lines(text):
        if re.search(r"prize|reward|worth|bounty|cash", line, re.I):
            m = RE_MONEY.search(line)
            if m:
                return m.group(0).strip()
    return ""


def prize_value_inr(prize: str) -> float:
    m = RE_MONEY.search(prize or "")
    if not m:
        return 0.0
    if m.group(2):
        return money_to_inr(m.group(1) or "", m.group(2), m.group(3) or "")
    return money_to_inr("₹", m.group(4), m.group(5) or "")


def find_mode(text: str) -> str:
    t = text.lower()
    on = len(re.findall(r"\b(online|virtual|remote|digital)\b", t))
    off = len(re.findall(r"\b(offline|in[- ]person|on[- ]?site|venue|campus)\b", t))
    if re.search(r"\bhybrid\b", t):
        return "hybrid"
    if on and off:
        return "hybrid" if min(on, off) >= 2 else ("online" if on > off else "on-site")
    if on:
        return "online"
    if off:
        return "on-site"
    return ""


def find_team_size(text: str) -> str:
    m = re.search(r"team[s]?\s*(?:size|of|members?)?\s*[:\-]?\s*(?:of\s*)?(\d{1,2})\s*(?:-|–|to)\s*(\d{1,2})", text, re.I)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.search(r"(\d{1,2})\s*(?:-|–|to)\s*(\d{1,2})\s*(?:members|participants per team|people)", text, re.I)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.search(r"(?:max(?:imum)?|up to)\s*(\d{1,2})\s*members", text, re.I)
    if m:
        return f"1-{m.group(1)}"
    if re.search(r"\b(individual participation|solo only|individuals only)\b", text, re.I):
        return "1"
    return ""


def find_fee(text: str) -> str:
    m = re.search(r"registration costs?\??\s*\n*\s*([^\n]{1,60})", text, re.I)
    if m:
        v = m.group(1).strip()
        return "Free" if re.match(r"(nada|free|nothing|zero|none|no\b|₹ ?0\b)", v, re.I) else v
    for m in re.finditer(r"(registration|entry|participation)\s*fee[^.\n]{0,60}", text, re.I):
        v = re.sub(r"[*_`]+", "", m.group(0)).strip()
        if re.search(r"₹|\brs\.?\s?\d|\binr\b|\$\s?\d|\d+\s*/-|\bfree\b|\bno\b", v, re.I):
            return v
    if re.search(r"\b(free (?:registration|to (?:join|participate|register))|no (?:registration|entry) fee|free of cost)\b", text, re.I):
        return "Free"
    return ""


ELIG_KW = re.compile(
    r"(eligib|open to|who can (?:participate|apply|join)|students (?:from|of|in|currently)|only for|restricted to|"
    r"exclusively|women|female|girls|final[- ]year|undergraduate|postgraduate|invite[- ]only|by invitation|"
    r"must be (?:a|an|enrolled)|any college|all colleges|anyone can|no restrictions|high school|age (?:limit|between)|"
    r"residents? of|citizens? of)", re.I)


def find_eligibility(text: str, limit: int = 3) -> str:
    sents = re.split(r"(?<=[.!?])\s+|\n+", text)
    hits: list[str] = []
    for s in sents:
        s = s.strip(" -*#|>\t")
        if 8 < len(s) < 300 and ELIG_KW.search(s) and s not in hits:
            hits.append(s)
        if len(hits) >= limit:
            break
    return " | ".join(hits)


CLOSED_RE = re.compile(  # multiline so 'Past Event' on its own line counts

    r"(?im)(registrations? (?:are |is |have |has )?(?:now )?(?:closed|over|ended)|applications? (?:are |have |is )?(?:now )?closed|"
    r"registration has ended|this event has ended|event has ended|hackathon has ended|event (?:is )?over|"
    r"no longer accepting|submissions? closed|applications? have ended|sold out|event ended|^\s*past event\s*$)", re.I)
CANCEL_RE = re.compile(r"\b(cancell?ed|postponed|called off)\b", re.I)
OPEN_RE = re.compile(r"(register now|apply now|registrations? (?:are )?open|applications? (?:are )?open|apply with|"
                     r"register here|sign up|get tickets|request to join|days? left|closes in)", re.I)


def page_status_signals(text: str) -> dict:
    head = text[:6000]
    return {
        "closed": bool(CLOSED_RE.search(head)),
        "cancelled": bool(CANCEL_RE.search(head[:2500])),
        "open_cta": bool(OPEN_RE.search(head)),
        "closed_phrase": (CLOSED_RE.search(head).group(0) if CLOSED_RE.search(head) else ""),
        "cancel_phrase": (CANCEL_RE.search(head[:2500]).group(0) if CANCEL_RE.search(head[:2500]) else ""),
    }


# ---------- HTML helpers ----------

def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw or "")
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr|section|article)>", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = htmlmod.unescape(raw)
    raw = re.sub(r"[ \t\xa0]+", " ", raw)
    return re.sub(r"\n\s*\n+", "\n", raw).strip()


def next_data(raw: str) -> Optional[dict]:
    m = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', raw or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except Exception:
        return None


def jsonld_events(raw: str) -> list[dict]:
    out: list[dict] = []
    for m in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', raw or "", re.S):
        try:
            d = json.loads(m.group(1).strip())
        except Exception:
            continue
        items = d if isinstance(d, list) else d.get("@graph", [d]) if isinstance(d, dict) else []
        for it in items:
            if isinstance(it, dict) and "Event" in str(it.get("@type", "")):
                out.append(it)
    return out


def iso_to_ist_date(s: str) -> Optional[date]:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        from zoneinfo import ZoneInfo
        dt = dt.astimezone(ZoneInfo("Asia/Kolkata"))
    return dt.date()
