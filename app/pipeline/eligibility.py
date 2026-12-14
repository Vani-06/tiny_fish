"""Stage 5a: eligibility reasoning. Transparent rules; when the source text does not settle it -> 'unclear'."""
from __future__ import annotations

import re

from app.models import NOT_STATED, Event, Profile

OPEN_ALL = re.compile(r"(open to all|open for all|anyone can|all (?:college )?students|students (?:from|of) any|"
                      r"any (?:college|university|institution)|across (?:india|the globe)|no restrictions on "
                      r"(?:who|participants)|students (?:and|&) professionals|open to everyone|everyone is welcome|"
                      r"pan[- ]india|worldwide|global participants|all are welcome|anywhere in india|from anywhere|across india)", re.I)
STUDENTS = re.compile(r"\b(students?|college students?|university students?|undergrad(?:uate)?s?|b\.?tech|b\.?e\.?|college|university|engineering)\b", re.I)
WOMEN_ONLY = re.compile(r"(women[- ]only|only (?:for )?women|female[- ]only|girls only|exclusively for (?:women|female|girls)|"
                        r"for women in tech|all[- ]women|women participants only)", re.I)
INVITE = re.compile(r"(invite[- ]only|by invitation only|invitation[- ]only)", re.I)
FINAL_YEAR = re.compile(r"(final[- ]year students only|only final[- ]year|final year (?:students )?only)", re.I)
FIRST_YEAR = re.compile(r"(first[- ]year students only|only (?:first|1st)[- ]year|freshers only)", re.I)
HIGH_SCHOOL = re.compile(r"(high school students only|only high school|school students only|classes? (?:9|10|11|12) only)", re.I)
INSTITUTE_ONLY = re.compile(r"(only (?:for )?(?:students|members) (?:of|from) ([A-Z][\w .&,-]{2,60})|"
                            r"(?:exclusive(?:ly)? for|restricted to|open only to) (?:the )?(?:students (?:of|from) )?([A-Z][\w .&,-]{2,60}))")
INTERNAL = re.compile(r"\b(internal hackathon|intra[- ]college|intra[- ]university|internal round)\b", re.I)
RESIDENTS = re.compile(r"(?:residents?|citizens?) of ([A-Z][\w ]{2,40}) only|only (?:open to )?(?:residents?|citizens?) of ([A-Z][\w ]{2,40})", re.I)
TEAM = re.compile(r"(\d{1,2})\s*-\s*(\d{1,2})")


def _quote(m: re.Match, text: str) -> str:
    s = max(0, m.start() - 30)
    return "“" + text[s:m.end() + 30].strip().replace("\n", " ") + "”"


def classify(ev: Event, p: Profile) -> tuple[str, str]:
    elig = "" if ev.eligibility_text == NOT_STATED else ev.eligibility_text
    text = (elig + "\n" + ev.page_text[:8000]).strip()
    inst = p.institution.lower()

    # --- hard "not eligible" rules (each quotes the phrase it found) ---
    if m := INVITE.search(text):
        return "not eligible", f"Invite-only: {_quote(m, text)}"
    if (m := WOMEN_ONLY.search(text)) and p.gender != "female":
        return ("not eligible" if p.gender in ("male",) else "unclear",
                f"Restricted to women participants: {_quote(m, text)}")
    if (m := FINAL_YEAR.search(text)) and p.year_of_study < 4:
        return "not eligible", f"Final-year only, you are in year {p.year_of_study}: {_quote(m, text)}"
    if (m := FIRST_YEAR.search(text)) and p.year_of_study != 1:
        return "not eligible", f"First-year only: {_quote(m, text)}"
    if m := HIGH_SCHOOL.search(text):
        return "not eligible", f"School students only: {_quote(m, text)}"
    if elig and re.search(r"\bschool students?\b", elig, re.I) and not re.search(
            r"college|universit|under ?grad|engineering|b\.?tech|graduate|professional|everyone|all\b", elig, re.I):
        return "not eligible", f"Listing names school students as the eligible group: “{elig[:120]}”."
    if m := INSTITUTE_ONLY.search(text):
        named = (m.group(2) or m.group(3) or "").strip()
        if named and not any(k in named.lower() for k in (inst, "vit", "vellore", "any", "all")):
            return "not eligible", f"Restricted to {named[:60]}: {_quote(m, text)}"
    if (m := INTERNAL.search(text)) and "vit" not in (ev.organiser + ev.event_name).lower():
        return "not eligible", f"Internal / intra-college event: {_quote(m, text)}"
    if m := RESIDENTS.search(text):
        country = (m.group(1) or m.group(2) or "").strip()
        if country and p.country.lower() not in country.lower():
            return "not eligible", f"Residency restriction ({country}): {_quote(m, text)}"

    # team size vs profile
    team_note = ""
    if ev.team_size != NOT_STATED and (t := TEAM.search(ev.team_size)):
        lo, hi = int(t.group(1)), int(t.group(2))
        if not lo <= p.team_size <= hi:
            return "not eligible", f"Team size must be {lo}-{hi}; your team is {p.team_size}."
        team_note = f" Team of {p.team_size} fits {lo}-{hi}."

    # --- positive evidence ---
    if m := OPEN_ALL.search(text):
        return "eligible", f"Open to all: {_quote(m, text)}.{team_note}"
    if elig and STUDENTS.search(elig):
        return "likely eligible", f"Open to students and no restriction found that excludes you: “{elig[:140]}”.{team_note}"
    if ev.sources and all(s.platform == "MLH" for s in ev.sources):
        return "likely eligible", ("MLH member events are generally open to students of any college, "
                                   "but this listing does not state eligibility — confirm on the event page.")
    return "unclear", "The source does not state eligibility; confirm on the event page." + team_note


def apply(events: list[Event], p: Profile) -> None:
    for ev in events:
        ev.eligibility_label, ev.eligibility_reason = classify(ev, p)  # type: ignore[assignment]
