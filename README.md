# 📡 Hackathon Radar — TinyFish × GDG Build Day (Bounty #3)

Hackathon Radar finds upcoming hackathons and tech events that a VIT Vellore student can actually join. It reads the live web on every scan, merges listings that appear on more than one platform, re-checks every registration link, and labels eligibility for your profile. Results are ranked with a reason for each.
**No event data is hardcoded.** The code contains only listing-page URLs and search queries. Every event comes from TinyFish at run time.

## Run it

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env      # then paste your TINYFISH_API_KEY into .env
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Open http://localhost:8000, pick interests and a profile, then click **Scan the live web**.
Tests: `.venv\Scripts\python -m pytest -q`

## How TinyFish is used (and why each tool was picked)

| Stage | TinyFish tool | Where |
|---|---|---|
| Devfolio listing + each hackathon microsite (server-rendered, reads embedded data incl. registration close time) | **TinyFetch** | `app/sources/devfolio.py` |
| MLH season events table | **TinyFetch** | `app/sources/mlh.py` |
| Unstop listing (cookie/JS gate, needs a real browser) | **TinyAgent** (stealth, `output_schema`) | `app/sources/unstop.py` |
| Luma event pages, discovered by search, read as JSON-LD | **TinySearch → TinyFetch**, TinyAgent fallback | `app/sources/luma.py` |
| Hack2skill listing | **TinyFetch**, TinyAgent fallback | `app/sources/hack2skill.py` |
| College / tech-fest sites, **discovered at run time** | **TinySearch → TinyFetch** | `app/sources/colleges.py` |
| Verification: every registration link re-opened live (`ttl=0`) | **TinyFetch** | `app/pipeline/verify.py` |

**Keeping credit use low:** Search and Fetch are tried first. TinyAgent is used only where a page needs a real browser, and each scan allows at most `MAX_AGENT_RUNS_PER_SCAN` runs (default 4). Results are cached for 30 minutes (runtime only, in `.cache/`, which is gitignored), and verification always bypasses the cache. Concurrency is bounded and every source has a timeout. Retries happen only on 429/5xx/timeout. A failing source is reported and never stops the scan. The UI shows a live credit meter (search / fetch / agent counts).

## Pipeline (one module per stage)

1. **Input** — `app/models.py`: typed `ScanRequest` + `Profile` (institution, year, team size, optional gender).
2–3. **Discovery & extraction** — `app/sources/*`: all sources run concurrently, and progress streams to the UI over SSE.
4. **Normalisation & dedup** — `app/pipeline/normalize.py` converts dates to ISO dates in IST and normalises mode and type, writing `not stated` when a value is missing. `dedup.py` matches listings by fuzzy name plus start dates within ±3 days (or the same link) and keeps every source link.
5. **Eligibility & ranking** — `eligibility.py` sorts events into eligible / likely eligible / not eligible / **unclear** using rules that quote the source text. Unclear is the default. `rank.py` scores interest 40, urgency 20, prize 15, effort fit 10 and eligibility 15. Each event shows its score breakdown and a one-line "why".
6. **Verification** — `verify.py`: an event is shown as **open** only if its dates and deadline have not passed **and** its registration page loaded live with no closed or cancelled notice. If a plain fetch is blocked, it can still be open when a live TinyAgent browser saw registration open on the listing. Everything else is `closed`, `cancelled` or `unverified`. A final check, `assert_no_stale_open`, enforces FR‑3.4 once more before results are shown.
7. **Presentation & export** — `static/`: list view, calendar view, filters, a coverage panel (including failed sources and the reason each failed), and exports to **CSV, JSON, .ics** (event days plus a deadline reminder) and a copyable **digest**.

## Trust & safety
- Read-only. The app never logs in, registers or submits forms, and TinyAgent goals forbid these explicitly. Logins and CAPTCHAs are reported as source failures, never bypassed.
- Every result shows its retrieval time, verification time, every source link and a status reason.
- Missing values appear as `not stated` and are never guessed.
- The API key is read only from `.env`, which is gitignored. No personal data is stored beyond the session request.

## Requirement map
See [PLAN.md](PLAN.md) §9 for the full FR / acceptance-criteria traceability table.

## Live results (14 Dec 2026, default 60-day window)
- About 57–66 distinct events per scan, from **6 sources** (Devfolio, Unstop, Luma, MLH, Hack2skill, college sites), with about 50 verified open.
- Cross-listings merged (e.g. *Makeathon 9.0* and *Techacks 5.0* on Devfolio + MLH).
- Profile A (AI/ML + Web, year 2, team 3) and profile B (Web3 + Security, online, year 4, solo) give different top-10s. B excludes team-size mismatches (e.g. "Team size must be 2-4; your team is 1") and pushes on-site / abroad events down.
- A scan takes about 60–90 s when the Unstop agent result is cached (2 h), and about 4 min on a cold run. The first run of the day warms the cache.

## Demo script
1. Scan with defaults (AI/ML + Web). Show the live per-source progress, the coverage panel and the credit meter.
2. Open 3–4 random **Open ↗** links to show they match the card.
3. Filter `status = closed` → each has a reason (deadline passed / page says postponed).
4. Show a card with two source chips (merged duplicate) and an **unclear** eligibility reason.
5. Change to Web3 + Security, mode Online, year 4, team 1 → rescan → the ranking changes, and the "why" and eligibility reasons differ.
6. Export CSV, JSON and .ics, then switch to Calendar and Digest views.
7. `pytest -q` → 23 tests pass. `git grep` shows no event data in the repo.
