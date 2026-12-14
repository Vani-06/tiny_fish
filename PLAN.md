# Hackathon Radar — Build Plan (TinyFish × GDG, Bounty #3)

Deadline: **14:00 today**. Every bounty requirement is mapped to code below (§9). Build in phases, so a working, demoable app exists by 13:00 and the last hour is polish, tests and the demo.

---

## 1. Verified facts this plan relies on (checked 14 Dec 2026)

**TinyFish API** (auth header `X-API-Key`, key read from env `TINYFISH_API_KEY`)

| Tool | Call | Notes |
|---|---|---|
| TinySearch | `GET https://api.search.tinyfish.ai?query=…&location=IN&include_domains=…&after_date=YYYY-MM-DD` | Free (12k/day), 30 req/min on Hobby. Results: `position, title, snippet, url, site_name, date` |
| TinyFetch | `POST https://api.fetch.tinyfish.ai` `{urls:[≤10], format:"markdown", links:true, ttl:0, per_url_timeout_ms}` | Free up to 1,000 URLs/day. Per-URL failures come back in `errors[]` with HTTP 200: `bot_blocked, login_required, page_not_found, timeout…`. Client timeout ≥150 s |
| TinyAgent | `POST https://agent.tinyfish.ai/v1/automation/run-sse` `{url, goal, browser_profile:"lite"\|"stealth", output_schema, agent_config:{max_steps, max_duration_seconds}}` | **Paid from the wallet.** SSE events: `STARTED, PROGRESS, HEARTBEAT, COMPLETE{status, result, error}`. A `FAILED` status can arrive with HTTP 200, so always check `status`. `output_schema` = JSON Schema, which gives structured output with no extra LLM |

**Sources** (what a plain fetch returns today)

| Source | Plain fetch? | Strategy |
|---|---|---|
| Devfolio `devfolio.co/hackathons` | ✅ about 24 open/upcoming cards | TinyFetch listing → TinyFetch each `*.devfolio.co` detail page. (`/hackathons/open` is an empty shell, so don't use it) |
| Unstop `unstop.com/hackathons` | ❌ cookie/JS gate | **TinyAgent** (stealth) with `output_schema`, collect cards + open details |
| Luma `luma.com` | ❌ discover hub has no cards | **TinyAgent** on `luma.com/tech` / city pages (Bengaluru, Chennai) + TinySearch `site:luma.com hackathon` → TinyFetch event pages |
| MLH `mlh.com/seasons/2027/events` | ✅ server-rendered table (about 53 upcoming) | TinyFetch. Community source #1 |
| Hack2skill `hack2skill.com/hackathons-listing` | homepage has no listings | TinyFetch first, TinyAgent fallback. Community source #2 |
| College fest sites (`*.ac.in`, IIT/NIT/VIT fests) | varies | **Discovered at run time** with TinySearch (`hackathon 2027 registration` + `include_domains=ac.in,edu.in`), then TinyFetch. College source #3 (no hardcoded event URLs) |
| Backup: GDG `gdg.community.dev/events`, Devpost (403 on plain fetch), HackerEarth | ❌ | TinyAgent stealth, used only if a source above fails |

Devfolio detail pages have dates ("Dec 16 – 19, 2026"), mode and team size, but the deadline is a JS countdown. When it isn't in the text, we record `registration_deadline = "not stated"` and never guess (FR-3.3/3.4 spirit).

---

## 2. Stack (picked for speed + testability)

- **Python 3.14 + FastAPI + httpx (async)**. One process serves the API and the UI.
- **UI:** a single `static/index.html` with vanilla JS + a small CSS file. No build step. Live progress via **SSE** (`/api/scan/stream`).
- **Libraries:** `pydantic` (typed models), `dateparser` (messy dates), `rapidfuzz` (dedup), `python-dotenv`, `pytest`.
- **No extra LLM key needed.** Structured extraction uses TinyAgent `output_schema`. Eligibility uses a transparent rule engine that defaults to **unclear**. *(Optional: if a `GEMINI_API_KEY` is present, an LLM can refine "unclear" → label with a quoted reason. Off by default.)*

```
tiny_fish/
  app/
    main.py            FastAPI routes + SSE + static files
    config.py          env, timeouts, concurrency, credit caps
    models.py          Profile, ScanRequest, RawEvent, Event (output schema)
    tinyfish/client.py search(), fetch(), agent_sse() + retry/timeout/semaphore + session cache
    sources/
      base.py          Source interface: async collect(req) -> list[RawEvent], reports status
      devfolio.py      fetch listing + details
      unstop.py        agent (stealth) + output_schema
      luma.py          agent + search
      mlh.py           fetch table
      hack2skill.py    fetch → agent fallback
      colleges.py      search-discovered *.ac.in pages → fetch
    pipeline/
      normalize.py     dates→ISO IST, mode enum, prize/fee parsing, "not stated"
      dedup.py         fuzzy merge, keeps every source link
      eligibility.py   eligible / likely eligible / not eligible / unclear + reason
      verify.py        re-fetch registration_url (ttl=0), open/closed/cancelled/unverified, days_left
      rank.py          score + per-component explanation
      run.py           orchestrates 7 stages, streams progress events
    export.py          CSV, JSON, ICS, text digest
  static/index.html, app.js, style.css
  tests/               unit tests per pipeline module (synthetic inputs only)
  .env.example  .gitignore  README.md  requirements.txt
```

---

## 3. Data model (exactly the bounty output schema)

`Event`: `event_name, organiser, type (hackathon|workshop|conference|competition|other), start_date, end_date (ISO, IST), registration_deadline (ISO | "not stated"), mode (online|hybrid|on-site|not stated), venue, region, eligibility_text (verbatim), eligibility_label, eligibility_reason, team_size, fee, prize_pool (as stated | "not stated"), themes[], event_url, registration_url, sources[] ({platform, url}), retrieved_at, status (open|closed|cancelled|unverified), days_left, score, score_breakdown, rank_reason`.

Every optional field defaults to `"not stated"`. Nothing is inferred into a value.

---

## 4. Pipeline (the 7 reference stages, each a separate testable module)

1. **Input & profile** (`models.py`): time window (default today → +60 days), interests (multi-select tags + free text), mode/region (optional), profile: institution (default "VIT Vellore"), year of study, team size, gender (optional, used only for women-only events). Validated by Pydantic.
2. **Discovery / source acquisition** (`sources/*`): all sources run **concurrently with a semaphore (3 agent / 6 fetch)**, each with a per-source timeout. One failing source is reported and never stops the scan. Each source streams `source_started / source_done(n) / source_failed(reason)` to the UI.
3. **Detail extraction**: open each event page (TinyFetch batched 10 at a time, TinyAgent only where needed). Extract every schema field, keeping `eligibility_text` verbatim.
4. **Normalisation & dedup**: `dateparser` with `DATE_ORDER=DMY` for Devfolio "16/12/26", tz → `Asia/Kolkata`. Mode enum. Dedup key = `rapidfuzz.token_set_ratio(norm_name) ≥ 88` **and** start dates within ±3 days (or same registration URL). The merged event keeps **all** `sources[]` and prefers the official/organiser link.
5. **Eligibility** (`eligibility.py`): rules over `eligibility_text` + page text:
   - "open to all / any college / students worldwide / no restrictions" → **eligible**
   - names specific institutions not including VIT, "women only" vs profile, "final year only" vs year, team size outside range, "invite only", "residents of X" → **not eligible**, quoting the phrase
   - "students" / "undergraduates" with no restriction found → **likely eligible**
   - no eligibility text, or conflicting text → **unclear** ("Source does not state eligibility")
   - Each label carries a one-sentence reason that quotes the matched phrase.
6. **Verification** (`verify.py`): TinyFetch every `registration_url` with `ttl=0`. `page_not_found/target_http_error` → link dead. Text matches "registrations closed / applications closed / event ended / cancelled / postponed" → closed/cancelled. Deadline < now, or end date < now → **closed** (enforces FR-3.4 in code, not by trust). Fetch blocked/timeout → **unverified** (never shown as open). `days_left` computed from deadline, else start date.
7. **Ranking** (`rank.py`): score 0–100 = interest match 40 (tag + synonym overlap with themes/name/description) + deadline urgency 20 + prize pool 15 (parsed ₹/$ amount, log-scaled) + effort fit 10 (online/short = low effort; matches preferred mode/region) + eligibility 15 (eligible 15, likely 10, unclear 5, not eligible 0 and sorted last). Every event shows its breakdown and a one-line "why".
8. **Presentation & export**: list view (cards: status badge, days left, eligibility chip + reason, score + why, all source chips, retrieved_at); **calendar view** (month grid); filters (status, eligibility, mode, source, type, interest); source coverage panel (events per source, failures with reason); **exports: CSV, JSON, .ics**; **shareable digest** (plain text/markdown, copy button).

---

## 5. Cost & reliability controls (from the TinyFish guidance)

- Search/Fetch first. TinyAgent only for Unstop, Luma listings and fallbacks, with `max_steps ≤ 40`, `max_duration_seconds = 180`, **at most 4 agent runs per scan**, and a credit counter shown in the UI.
- **Session cache** (in-memory + `.cache/` JSON keyed by URL + call type, TTL 30 min; verification always uses `ttl=0`). The same page is never processed twice per scan. `.cache/` is gitignored, holds no seeded data, and is built at run time only.
- Retry only on 429/503/timeout (2 retries, exponential backoff). No retry on `bot_blocked/login_required`: these are reported as source failures (never bypassed).
- Results stream to the UI as each source finishes.

---

## 6. Responsible use
Read-only. No login, no registration (FR-3.8). No CAPTCHA bypass. Key only in `.env` (gitignored, `.env.example` committed). No personal data stored beyond the session profile. Every row is timestamped with "confirm on the official page before acting".

---

## 7. Timeline (now → 14:00)

| Time | Phase | Done when |
|---|---|---|
| **P0 (15 min)** | Scaffold, `.env`, TinyFish client (search/fetch/agent SSE), smoke test with real key | One real search + fetch + agent call print results |
| **P1 (35 min)** | Devfolio + MLH (fetch) + colleges (search→fetch) → normalize → dedup → verify → rank → JSON API | `/api/scan` returns ≥15 real events from 3 sources |
| **P2 (25 min)** | UI: form, live SSE progress, list + filters, coverage panel, exports CSV/JSON/ICS | Usable end to end in the browser |
| **P3 (20 min)** | Unstop + Luma (agent) + Hack2skill, eligibility engine, calendar view, digest | All 6 sources, all labels |
| **P4 (15 min)** | pytest for normalize/dedup/eligibility/verify-status/rank/ICS, README, run 2 profiles, record demo | Tests green, README claims = reality |
| Buffer | Fixes | — |

If time runs short, cut in this order: the Luma agent → calendar grid (keep ICS) → digest. Never cut verification, eligibility or exports (all required).

---

## 8. Demo script (proves acceptance criteria live)
1. Profile A: 2nd-year VIT, team of 3, interests **AI/ML + Web**, online. Show the progress stream, ≥15 events, ≥3 sources, coverage panel (including any failed source with its reason).
2. Profile B: 4th-year, solo, **Web3 + Security**, on-site, gender set. Rankings visibly change, and the "why" text differs.
3. Open 3–4 random registration links live to show they match.
4. Show a closed/unverified event correctly labelled, a merged duplicate with 2 source chips, an "unclear" eligibility reason.
5. Export CSV, JSON, .ics. Import the .ics into Google Calendar.
6. Show `grep` for no hardcoded events, plus tests passing.

---

## 9. Requirement traceability

| Requirement | Where satisfied |
|---|---|
| Pass 1–2: built at event, original | Fresh repo, commits timestamped today |
| Pass 3: TinyFish does real live-web work | `tinyfish/client.py`, used by every source + verification |
| Pass 4 / AC5: no fake or hardcoded output | Sources hold only listing URLs + search queries. No event data in code or data files. Cache is runtime-only and gitignored |
| Pass 5 / FR-3.5 / AC3: >1 input, different results | Profile-driven `rank.py` + `eligibility.py`, demoed with profiles A and B |
| FR-3.1: Devfolio, Unstop, Luma + ≥3 college/community | `devfolio.py, unstop.py, luma.py` + `mlh.py, hack2skill.py, colleges.py` (+ GDG/Devpost fallback) |
| FR-3.2: dedup, keep every link | `dedup.py`, `sources[]` |
| FR-3.3 / AC4: eligibility label + reason, unclear not guess | `eligibility.py` (default unclear) |
| FR-3.4 / AC4: never closed/past as open | `verify.py` status rules + final guard assertion in `run.py` + unit test |
| FR-3.6 / AC2: live registration link verified at run time | `verify.py` (TinyFetch `ttl=0`). Unverifiable → `unverified`, not open |
| FR-3.7: CSV/JSON + calendar file | `export.py` |
| FR-3.8: never registers the user | Agent goals say "do not click register/apply/login". No form submission anywhere |
| AC1: ≥15 events from ≥3 sources in 60 days, or explain | Coverage panel + "why fewer" message built from source failures |
| Edge: coming soon / no dates | `start_date="not stated"`, status `unverified`, kept but ranked lower |
| Edge: reg closed but event future | Deadline check in `verify.py` → closed |
| Edge: postponed/cancelled/paid/invite-only | Keyword detection → status cancelled. `fee` field. Invite-only → not eligible |
| Edge: named institutions / gender / year | `eligibility.py` rules |
| Edge: other time zones | `dateparser` tz-aware → IST |
| Edge: same event, different names/dates | Fuzzy name + ±3 days window |
| Stage 2 reference workflow (list + calendar view, filters, digest, calendar export) | UI §4.8 |
| Rubric: build quality | Module per stage, pytest, `.env.example`, README |
| Rubric: trust & safety | Provenance chips, retrieved_at, unclear/unverified labels, failure reporting |
| Rubric: innovation | Run-time college-fest discovery via TinySearch, credit meter, score breakdown, shareable digest, (stretch) TinyMonitor alert |

## 10. Needed from you before coding
1. **TinyFish API key** in `C:\Dev\tiny_fish\.env` as `TINYFISH_API_KEY=…` (I'll create `.env.example`. You paste the key yourself, never in chat).
2. Confirm the wallet has credit for about 10–20 agent runs (development + demo).
