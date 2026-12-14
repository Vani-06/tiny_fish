"""Unit tests for every pipeline stage. Inputs are synthetic strings — no live data, no network."""
from datetime import date

from app.models import Event, Profile, RawEvent, ScanRequest, SourceRef
from app.pipeline import dedup, eligibility, extract as X, normalize, rank, verify
from app import export

TODAY = date(2026, 12, 14)


def ev(**kw) -> Event:
    base = dict(id="x", event_name="Test Hack", start_date="2027-01-10", end_date="2027-01-11",
                registration_url="https://example.org/h", event_url="https://example.org/h",
                sources=[SourceRef(platform="Devfolio", url="https://example.org/h")])
    base.update(kw)
    return Event(**base)


# ---------- extraction ----------
def test_date_formats():
    assert X.find_dates("Dec 16 - 19, 2026", TODAY)[0][:2] == (date(2026, 12, 16), date(2026, 12, 19))
    assert X.find_dates("16th - 18th January 2027", TODAY)[0][:2] == (date(2027, 1, 16), date(2027, 1, 18))
    assert X.find_dates("Jan 30 – Feb 1, 2027", TODAY)[0][:2] == (date(2027, 1, 30), date(2027, 2, 1))
    assert X.find_dates("Starts 16/12/26", TODAY)[0][0] == date(2026, 12, 16)  # DD/MM/YY


def test_deadline_vs_event_dates():
    txt = "Registration deadline: 20th December 2026\nHackathon on Jan 5-6, 2027"
    assert X.find_deadline(txt, TODAY) == date(2026, 12, 20)
    assert X.find_event_dates(txt, TODAY) == (date(2027, 1, 5), date(2027, 1, 6))


def test_prize_parsing():
    assert X.prize_value_inr("₹5,00,000") == 500000
    assert X.prize_value_inr("INR 2 Lakhs") == 200000
    assert X.prize_value_inr("$10k") == 850000
    assert X.find_prize("no money mentioned here") == ""


def test_missing_values_are_not_invented():
    raw = RawEvent(platform="X", source_url="u", name="Mystery Event", page_text="Coming soon. Stay tuned!")
    e = normalize.normalise(raw, TODAY)
    for f in ("start_date", "registration_deadline", "prize_pool", "team_size", "fee", "eligibility_text", "mode"):
        assert getattr(e, f) == "not stated"


# ---------- normalisation ----------
def test_iso_utc_to_ist():
    raw = RawEvent(platform="Devfolio", source_url="u", name="A", start="2026-12-15T19:15:00+00:00",
                   deadline="2026-12-14T18:30:00+00:00")
    e = normalize.normalise(raw, TODAY)
    assert e.start_date == "2026-12-16"           # 00:45 IST next day
    assert e.registration_deadline == "2026-12-15"


def test_window_filter():
    assert normalize.in_window(ev(start_date="2027-01-10"), TODAY, date(2027, 2, 12))
    assert not normalize.in_window(ev(start_date="2027-06-01", end_date="2027-06-02"), TODAY, date(2027, 2, 12))


# ---------- dedup ----------
def test_dedup_merges_cross_listing_and_keeps_links():
    a = ev(event_name="HackVIT 2027", registration_url="https://a.devfolio.co/",
           sources=[SourceRef(platform="Devfolio", url="https://a.devfolio.co/")])
    b = ev(event_name="Hack VIT '27 Hackathon", start_date="2027-01-11", registration_url="https://unstop.com/x",
           prize_pool="₹1,00,000", sources=[SourceRef(platform="Unstop", url="https://unstop.com/x")])
    c = ev(event_name="Completely Different Buildathon", registration_url="https://c.org")
    out, merged = dedup.dedupe([a, b, c])
    assert merged == 1 and len(out) == 2
    m = [e for e in out if "VIT" in e.event_name][0]
    assert {s.platform for s in m.sources} == {"Devfolio", "Unstop"}
    assert m.prize_pool == "₹1,00,000"  # gap filled from the other listing


def test_dedup_does_not_merge_different_dates():
    a = ev(event_name="CodeFest", start_date="2027-01-10", registration_url="https://a")
    b = ev(event_name="CodeFest", start_date="2027-02-20", end_date="2027-02-21", registration_url="https://b")
    assert len(dedup.dedupe([a, b])[0]) == 2


# ---------- eligibility ----------
P = Profile(institution="VIT Vellore", year_of_study=2, team_size=3, gender="male")


def test_eligibility_unclear_when_not_stated():
    assert eligibility.classify(ev(), P)[0] == "unclear"


def test_eligibility_open_to_all():
    assert eligibility.classify(ev(eligibility_text="Open to all college students across India"), P)[0] == "eligible"


def test_eligibility_women_only_and_final_year():
    assert eligibility.classify(ev(eligibility_text="This is a women-only hackathon"), P)[0] == "not eligible"
    assert eligibility.classify(ev(eligibility_text="Final year students only"), P)[0] == "not eligible"
    lab, reason = eligibility.classify(ev(eligibility_text="This is a women-only hackathon"),
                                       Profile(gender="female"))
    assert lab != "not eligible"


def test_eligibility_team_size():
    lab, reason = eligibility.classify(ev(team_size="1-2"), P)
    assert lab == "not eligible" and "Team size" in reason


def test_eligibility_invite_only():
    assert eligibility.classify(ev(eligibility_text="Participation is by invitation only."), P)[0] == "not eligible"


# ---------- verification (FR-3.4) ----------
def test_past_event_never_open():
    past = ev(start_date="2026-12-01", end_date="2026-12-02")
    assert verify.decide(past, True, "", "Register now!", TODAY)[0] == "closed"
    dl = ev(registration_deadline="2026-12-10")
    assert verify.decide(dl, True, "", "Register now", TODAY)[0] == "closed"


def test_closed_and_cancelled_text():
    assert verify.decide(ev(), True, "", "Registrations are closed for this event", TODAY)[0] == "closed"
    assert verify.decide(ev(), True, "", "This event has been postponed", TODAY)[0] == "cancelled"


def test_unreadable_link_is_not_open():
    assert verify.decide(ev(), False, "bot_blocked", "", TODAY)[0] == "unverified"
    assert verify.decide(ev(), False, "page_not_found", "", TODAY)[0] == "unverified"


def test_live_page_open_and_guard():
    assert verify.decide(ev(), True, "", "Apply now with Devfolio", TODAY)[0] == "open"
    stale = ev(status="open", end_date="2026-12-01", start_date="2026-12-01")
    verify.assert_no_stale_open([stale], TODAY)
    assert stale.status == "closed"


# ---------- ranking (FR-3.5) ----------
def test_different_profiles_rank_differently():
    ai = ev(event_name="GenAI Agents Hackathon", themes=["AI/ML"], status="open", days_left=10, id="1")
    w3 = ev(event_name="Solana Web3 Buildathon", themes=["Web3"], status="open", days_left=10, id="2")
    for e in (ai, w3):
        e.eligibility_label = "eligible"
    r1 = rank.rank([ai.model_copy(), w3.model_copy()], ScanRequest(interests=["AI/ML"]))
    r2 = rank.rank([ai.model_copy(), w3.model_copy()], ScanRequest(interests=["Web3"]))
    assert r1[0].id == "1" and r2[0].id == "2"
    assert "matches AI/ML" in r1[0].rank_reason


# ---------- export ----------
def test_ics_and_csv():
    res = {"events": [ev(status="open", registration_deadline="2027-01-05").model_dump(mode="json")],
           "request": {"interests": ["AI/ML"], "window_start": "2026-12-14", "window_end": "2027-02-12"},
           "generated_at": "now"}
    ics = export.to_ics(res)
    assert ics.startswith("BEGIN:VCALENDAR") and "DTSTART;VALUE=DATE:20270110" in ics and "Registration closes" in ics
    csv = export.to_csv(res)
    assert "event_name" in csv.splitlines()[0] and "Test Hack" in csv
    assert "Test Hack" in export.to_digest(res)


def test_relative_deadline_from_listing():
    assert normalize.parse_date("6 days left", TODAY) == date(2026, 12, 20)
    assert normalize.parse_date("1 month left", TODAY) == date(2027, 1, 13)


def test_cookie_gate_is_not_a_live_page():
    from app.pipeline.verify import GATE
    assert GATE.search("Error: Cookies Disabled ... please enable cookies and Refresh the page.")


def test_mode_preference_penalises_mismatch():
    on = ev(event_name="Online CTF", themes=["Security"], status="open", days_left=10, id="on", mode="online")
    off = ev(event_name="Onsite CTF", themes=["Security"], status="open", days_left=10, id="off", mode="on-site")
    r = rank.rank([on, off], ScanRequest(interests=["Security"], mode="online"))
    assert r[0].id == "on" and "not online" in r[1].rank_reason


def test_school_students_only_listing():
    assert eligibility.classify(ev(eligibility_text="School Students"), P)[0] == "not eligible"
    assert eligibility.classify(ev(eligibility_text="Engineering Students, School Students"), P)[0] == "likely eligible"
