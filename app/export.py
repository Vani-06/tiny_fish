"""Stage 7 exports: CSV, JSON, iCalendar (.ics) and a shareable text digest."""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, timedelta, timezone

from app.models import NOT_STATED

CSV_FIELDS = ["event_name", "organiser", "type", "start_date", "end_date", "registration_deadline", "days_left", "mode",
              "venue", "region", "eligibility_label", "eligibility_reason", "eligibility_text", "team_size", "fee",
              "prize_pool", "themes", "event_url", "registration_url", "sources", "status", "status_reason",
              "retrieved_at", "verified_at", "score", "rank_reason"]


def to_csv(result: dict) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_FIELDS, extrasaction="ignore")
    w.writeheader()
    for e in result["events"]:
        row = dict(e)
        row["themes"] = "; ".join(e.get("themes") or [])
        row["sources"] = " | ".join(f"{s['platform']}: {s['url']}" for s in e.get("sources") or [])
        w.writerow(row)
    return buf.getvalue()


def to_json(result: dict) -> str:
    return json.dumps({k: result[k] for k in ("scan_id", "generated_at", "request", "stats", "coverage", "events")},
                      indent=2, ensure_ascii=False)


def _esc(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    out, b = [], line.encode()
    while len(b) > 74:
        cut = 74
        while cut > 0 and (b[cut] & 0xC0) == 0x80:
            cut -= 1
        out.append(b[:cut].decode())
        b = b" " + b[cut:]
    out.append(b.decode())
    return "\r\n".join(out)


def to_ics(result: dict, include_closed: bool = False) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Hackathon Radar//TinyFish GDG//EN", "CALSCALE:GREGORIAN",
             "X-WR-CALNAME:Hackathon Radar", "X-WR-TIMEZONE:Asia/Kolkata"]
    for e in result["events"]:
        if not include_closed and e["status"] in ("closed", "cancelled"):
            continue
        desc = (f"Status: {e['status']} ({e['status_reason']})\nEligibility: {e['eligibility_label']} — "
                f"{e['eligibility_reason']}\nPrize: {e['prize_pool']}\nRegister: {e['registration_url']}\n"
                f"Retrieved {e['retrieved_at']} — confirm on the official page before acting.")
        if e["start_date"] != NOT_STATED:
            s = date.fromisoformat(e["start_date"])
            end = date.fromisoformat(e["end_date"]) if e["end_date"] != NOT_STATED else s
            lines += ["BEGIN:VEVENT", f"UID:{e['id']}-event@hackathon-radar", f"DTSTAMP:{stamp}",
                      f"DTSTART;VALUE=DATE:{s:%Y%m%d}", f"DTEND;VALUE=DATE:{(end + timedelta(days=1)):%Y%m%d}",
                      _fold(f"SUMMARY:{_esc(e['event_name'])}"), _fold(f"DESCRIPTION:{_esc(desc)}"),
                      _fold(f"URL:{e['registration_url']}"), _fold(f"LOCATION:{_esc(e['venue'] if e['venue'] != NOT_STATED else e['mode'])}"),
                      "END:VEVENT"]
        if e["registration_deadline"] != NOT_STATED:
            d = date.fromisoformat(e["registration_deadline"])
            lines += ["BEGIN:VEVENT", f"UID:{e['id']}-deadline@hackathon-radar", f"DTSTAMP:{stamp}",
                      f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"DTEND;VALUE=DATE:{(d + timedelta(days=1)):%Y%m%d}",
                      _fold(f"SUMMARY:{_esc('Registration closes: ' + e['event_name'])}"), _fold(f"DESCRIPTION:{_esc(desc)}"),
                      _fold(f"URL:{e['registration_url']}"),
                      "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-P1D", _fold(f"DESCRIPTION:{_esc('Registration closes tomorrow: ' + e['event_name'])}"), "END:VALARM",
                      "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def to_digest(result: dict, top: int = 10) -> str:
    evs = [e for e in result["events"] if e["status"] == "open" and e["eligibility_label"] != "not eligible"][:top]
    req = result["request"]
    out = [f"🚀 Hackathon Radar — top picks for {', '.join(req['interests'])}",
           f"Window {req['window_start']} → {req['window_end']} · generated {result['generated_at']} (verify before registering)", ""]
    for i, e in enumerate(evs, 1):
        dl = f"{e['days_left']} days left" if e.get("days_left") is not None else "deadline not stated"
        out.append(f"{i}. {e['event_name']} — {e['start_date']} · {e['mode']} · {dl}")
        out.append(f"   {e['eligibility_label']} · prize: {e['prize_pool']} · {e['registration_url']}")
    if not evs:
        out.append("No open, eligible events found in this window.")
    return "\n".join(out)
