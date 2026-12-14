// Hackathon Radar UI — vanilla JS. Streams scan progress from /api/scan/stream (SSE over POST).
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let RESULT = null, DAY = null, timerId = null;
const COLORS = ["c-orange", "c-blue", "c-pink", "c-mint", "c-lav", "c-lemon"];
const NS = "not stated";

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
function store(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
function load(k) { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } }
const fmtDate = (s) => (!s || s === NS) ? NS : new Date(s + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" });

async function init() {
  $("#todayLabel").textContent = "Today " + new Date().toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  let meta = { interests: [], sources: {}, api_key_configured: false, max_agent_runs: 4 };
  try { meta = await fetch("/api/meta").then((r) => r.json()); } catch (e) {}
  const ks = $("#keyState");
  ks.textContent = meta.api_key_configured ? "TinyFish connected" : "TinyFish key missing";
  ks.className = "keypill " + (meta.api_key_configured ? "ok" : "bad");
  $("#agentCap").textContent = meta.max_agent_runs;

  const saved = load("hr_form") || {};
  const sel = new Set(saved.interests || ["AI/ML", "Web"]);
  $("#interestBox").innerHTML = meta.interests.map((t) => `<span class="pill ${sel.has(t) ? "on" : ""}" data-v="${esc(t)}">${esc(t)}</span>`).join("");
  const srcSel = new Set(saved.sources || Object.keys(meta.sources));
  $("#sourceBox").innerHTML = Object.entries(meta.sources).map(([k, v]) => `<span class="pill ${srcSel.has(k) ? "on" : ""}" data-v="${k}">${esc(v)}</span>`).join("");
  $$(".pills").forEach((box) => box.addEventListener("click", (e) => { if (e.target.classList.contains("pill")) e.target.classList.toggle("on"); }));

  $("#modeSeg").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $$("#modeSeg button").forEach((x) => x.classList.toggle("on", x === b)); $("#mode").value = b.dataset.v;
  });
  const t = new Date(), e = new Date(Date.now() + 60 * 864e5);
  $("#wStart").value = iso(t); $("#wEnd").value = iso(e);
  for (const k of ["extra", "region", "inst", "year", "team", "gender"]) if (saved[k] != null) $("#" + k).value = saved[k];
  if (saved.mode) $$("#modeSeg button").forEach((x) => { x.classList.toggle("on", x.dataset.v === saved.mode); if (x.dataset.v === saved.mode) $("#mode").value = saved.mode; });

  $("#scanForm").addEventListener("submit", (ev) => { ev.preventDefault(); scan(); });
  $("#dock").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) show(b.dataset.view); });
  $("#heroCta").addEventListener("click", () => show(RESULT ? "radar" : "profile"));
  const start = (location.hash || "").slice(1);
  show(["home", "radar", "calendar", "profile"].includes(start) ? start : "home");
  ["#fStatus", "#fElig", "#fMode", "#fSource", "#fType", "#fText"].forEach((s) => $(s).addEventListener("input", render));
}

function show(name) {
  $$(".screen").forEach((s) => s.classList.toggle("active", s.dataset.screen === name));
  $$("#dock button").forEach((b) => b.classList.toggle("on", b.dataset.view === name));
  try { history.replaceState(null, "", "#" + name); } catch (e) {}
  window.scrollTo({ top: 0, behavior: "smooth" });
  if (RESULT && (name === "radar" || name === "calendar")) render();
  if (!RESULT && (name === "radar" || name === "calendar")) {
    const msg = `<div class="empty-note">No scan yet — set up your profile and scan the live web.<br><br><button class="cta hero-cta" onclick="show('profile')"><span>Go to profile</span><i>→</i></button></div>`;
    $(name === "radar" ? "#results" : "#calendar").innerHTML = msg;
  }
}

const chips = (sel) => $$(sel + " .pill.on").map((c) => c.dataset.v);

function body() {
  const f = { interests: chips("#interestBox"), sources: chips("#sourceBox"), extra: $("#extra").value, mode: $("#mode").value,
    region: $("#region").value, inst: $("#inst").value, year: $("#year").value, team: $("#team").value, gender: $("#gender").value };
  store("hr_form", f);
  return {
    interests: f.interests, extra_keywords: f.extra, window_start: $("#wStart").value, window_end: $("#wEnd").value,
    mode: f.mode, region: f.region, sources: f.sources,
    profile: { institution: f.inst || "VIT Vellore", year_of_study: +f.year, team_size: +f.team || 1, gender: f.gender || null },
  };
}

// ---------------- scanning ----------------
const SRC_STATE = {};
function drawSources() {
  $("#sourceStatus").innerHTML = Object.values(SRC_STATE).map((s) => `<div class="src ${s.cls}"><b>${esc(s.label)}</b><span>${esc(s.text)}</span></div>`).join("");
}
function log(msg) { const li = document.createElement("li"); li.textContent = msg; $("#log").prepend(li); }

async function scan() {
  const b = body();
  if (!b.interests.length) { alert("Pick at least one interest"); return; }
  if (!b.sources.length) { alert("Pick at least one source"); return; }
  $("#go").disabled = true; $("#go span").textContent = "Scanning the live web…";
  $("#empty").classList.add("hidden"); $("#progress").classList.remove("hidden"); $("#log").innerHTML = "";
  $("#progTitle").textContent = "Scanning…";
  show("home");
  for (const k in SRC_STATE) delete SRC_STATE[k];
  const t0 = Date.now(); clearInterval(timerId);
  timerId = setInterval(() => ($("#timer").textContent = Math.round((Date.now() - t0) / 1000) + "s"), 500);
  try {
    const resp = await fetch("/api/scan/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });
    if (!resp.ok) throw new Error(await resp.text());
    const reader = resp.body.getReader(); const dec = new TextDecoder(); let buf = "";
    while (true) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
        const line = chunk.split("\n").find((l) => l.startsWith("data:")); if (!line) continue;
        handle(JSON.parse(line.slice(5)));
      }
    }
  } catch (err) { log("Error: " + err.message); $("#progTitle").textContent = "Scan failed — " + err.message.slice(0, 120); }
  clearInterval(timerId); $("#go").disabled = false; $("#go span").textContent = "Scan the live web";
}

function handle(ev) {
  switch (ev.type) {
    case "stage": log(`Stage ${ev.stage}: ${ev.msg}`); $("#progTitle").textContent = ev.msg; break;
    case "source_start": SRC_STATE[ev.source] = { label: ev.label, cls: "run", text: "starting…" }; drawSources(); break;
    case "source_info": if (SRC_STATE[ev.source]) SRC_STATE[ev.source].text = ev.msg; drawSources(); log(`${ev.source}: ${ev.msg}`); break;
    case "source_done": Object.assign(SRC_STATE[ev.source], { cls: "ok", text: `✓ ${ev.found} listings · ${ev.seconds}s` }); drawSources(); break;
    case "source_failed": Object.assign(SRC_STATE[ev.source], { cls: "failed", text: `✗ ${ev.reason}` }); drawSources(); log(`${ev.source} failed: ${ev.reason}`); break;
    case "agent_progress": log(`TinyAgent (${ev.label}): ${ev.msg}`);
      for (const s of Object.values(SRC_STATE)) if (s.label === ev.label && s.cls === "run") { s.text = "🤖 " + ev.msg; drawSources(); }
      break;
    case "warn": log("⚠ " + ev.msg); break;
    case "error": log("Error: " + ev.msg); $("#progTitle").textContent = "Scan failed"; break;
    case "result": RESULT = ev.result; DAY = null; $("#progTitle").textContent = `Done in ${RESULT.stats.seconds}s`; showResult(); break;
  }
}

// ---------------- results ----------------
function showResult() {
  const r = RESULT, s = r.stats, tf = s.tinyfish;
  ["#summary", "#digestBlock", "#dayStrip"].forEach((x) => $(x).classList.remove("hidden"));
  $("#heroCta span").textContent = "View your radar";
  $("#dockCount").textContent = s.open; $("#dockCount").classList.remove("hidden");
  fetch(`/api/export/${r.scan_id}.txt`).then((x) => x.text()).then((t) => ($("#digest").textContent = t));
  $("#heroSub").textContent = `For ${r.request.interests.join(" + ")} · ${fmtDate(r.request.window_start)} → ${fmtDate(r.request.window_end)}`;
  $("#heroStats").innerHTML = `<span class="hstat"><b>${s.open}</b>open now</span><span class="hstat"><b>${s.total}</b>events</span><span class="hstat"><b>${Object.keys(r.source_counts).length}</b>sources</span>`;
  const cov = Object.values(r.coverage).map((c) => `<span class="covp ${c.status === "ok" ? "" : "bad"}" title="${esc(c.reason || "")}">${c.status === "ok" ? "✓" : "✗"} ${esc(c.label)} · ${c.status === "ok" ? c.found : esc(c.reason).slice(0, 50)}</span>`).join("");
  $("#summary").innerHTML = `
    <div class="block-head"><h2>Scan summary</h2><span class="timer">${s.seconds}s</span></div>
    <div class="tiles">
      <div class="tile c-mint"><b>${s.open}</b><span>verified open</span></div>
      <div class="tile c-orange"><b>${s.total}</b><span>distinct events</span></div>
      <div class="tile c-blue"><b>${s.merged_duplicates}</b><span>duplicates merged</span></div>
      <div class="tile c-pink"><b>${tf.search_calls}·${tf.fetch_urls}·${tf.agent_runs}</b><span>Search · Fetch · Agent calls</span></div>
    </div>
    <div class="cov">${cov}</div>
    <div class="meta-line">Generated ${esc(r.generated_at)} · ${tf.cache_hits} cache hits · informational — confirm on the official page before acting.</div>
    ${r.explanation ? `<div class="notice">${esc(r.explanation)}</div>` : ""}`;
  $("#exports").innerHTML = `<a href="/api/export/${r.scan_id}.csv">CSV</a><a href="/api/export/${r.scan_id}.json">JSON</a>
    <a href="/api/export/${r.scan_id}.ics">Calendar .ics</a><button id="copyDigest">Copy digest</button>`;
  $("#copyDigest").onclick = async () => { const t = await fetch(`/api/export/${r.scan_id}.txt`).then((x) => x.text());
    try { await navigator.clipboard.writeText(t); $("#copyDigest").textContent = "Copied ✓"; } catch (e) { alert(t); } };
  const plats = [...new Set(r.events.flatMap((e) => e.sources.map((x) => x.platform)))];
  $("#fSource").innerHTML = `<option value="">All sources</option>` + plats.map((p) => `<option>${esc(p)}</option>`).join("");
  drawDays(); render();
}

function drawDays() {
  const days = [];
  for (let i = 0; i < 14; i++) days.push(new Date(Date.now() + i * 864e5));
  const count = (ds) => RESULT.events.filter((e) => e.status === "open" && (e.registration_deadline === ds || e.start_date === ds)).length;
  $("#dayStrip").innerHTML = days.map((d) => {
    const ds = iso(d), n = count(ds);
    return `<button class="day ${DAY === ds ? "on" : ""}" data-d="${ds}" title="${n} open events start or close this day">
      <span class="star">${n ? "★" : ""}</span><small>${d.toLocaleDateString("en", { weekday: "short" })}</small><b>${d.getDate()}</b>${n ? `<span class="cnt">${n}</span>` : ""}</button>`;
  }).join("");
  $$("#dayStrip .day").forEach((b) => b.onclick = () => { DAY = DAY === b.dataset.d ? null : b.dataset.d; drawDays(); render(); if (DAY) show("radar"); });
}

function filtered() {
  const st = $("#fStatus").value, el = $("#fElig").value, mo = $("#fMode").value, so = $("#fSource").value, ty = $("#fType").value, q = $("#fText").value.toLowerCase();
  return RESULT.events.filter((e) => (!st || e.status === st) && (!el || e.eligibility_label === el) && (!mo || e.mode === mo) &&
    (!so || e.sources.some((x) => x.platform === so)) && (!ty || e.type === ty) &&
    (!DAY || e.registration_deadline === DAY || e.start_date === DAY) &&
    (!q || (e.event_name + " " + e.organiser + " " + e.themes.join(" ")).toLowerCase().includes(q)));
}

const initials = (s) => (s || "?").replace(/[^A-Za-z0-9 ]/g, " ").trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?";
const PLAT = { Devfolio: "DF", Unstop: "UN", Luma: "LU", MLH: "ML", Hack2skill: "H2", "College site": "CS" };

function card(e, i) {
  const bd = e.score_breakdown || {};
  const colors = { interest: "#111014", urgency: "#e5484d", prize: "#ffffff", effort_fit: "#12a594", eligibility: "#6e56cf" };
  const bar = Object.entries(bd).filter(([k, v]) => v > 0 && colors[k]).map(([k, v]) => `<i title="${k} ${v}" style="width:${v}%;background:${colors[k]}"></i>`).join("");
  const dl = e.days_left;
  const bell = dl == null || dl < 0 || e.status !== "open" ? "" : `<span class="bell ${dl <= 3 ? "hot" : ""}">⏰ ${dl === 0 ? "today" : dl + "d left"}</span>`;
  const dim = ["closed", "cancelled"].includes(e.status) ? "dim" : "";
  const range = e.start_date === NS ? "Dates not published" : fmtDate(e.start_date) + (e.end_date !== NS && e.end_date !== e.start_date ? " – " + fmtDate(e.end_date) : "");
  return `<article class="ev ${COLORS[i % COLORS.length]} ${dim}">
    <div class="ev-top">
      <div class="ev-tags">
        <span class="tag t-${e.status}" title="${esc(e.status_reason)}">${esc(e.status)}</span>
        <span class="tag">${esc(e.mode === NS ? "mode n/a" : e.mode)}</span>
        <span class="tag" title="${esc(e.eligibility_reason)}">${esc(e.eligibility_label)}</span>
      </div>
      <div class="score" title="${esc(JSON.stringify(bd))}"><div><b>${Math.round(e.score)}</b><small>SCORE</small></div></div>
    </div>
    ${bell}
    <h3><a href="${esc(e.event_url)}" target="_blank" rel="noopener">${esc(e.event_name)}</a></h3>
    <div class="ev-dates">🗓 ${esc(range)}</div>
    <div class="ev-grid">
      <div><em>Reg. closes</em> ${esc(fmtDate(e.registration_deadline))}</div>
      <div><em>Prize</em> ${esc(e.prize_pool)}</div>
      <div><em>Team</em> ${esc(e.team_size)}</div>
      <div><em>Fee</em> ${esc(e.fee)}</div>
      <div title="${esc(e.venue)}"><em>Where</em> ${esc(e.venue !== NS ? e.venue : e.region)}</div>
      <div><em>Type</em> ${esc(e.type)}</div>
    </div>
    <div class="why"><b>Why:</b> ${esc(e.rank_reason)}</div>
    <div class="bar">${bar}</div>
    <details><summary>Eligibility, status &amp; provenance</summary><div>
      <b>Eligibility:</b> ${esc(e.eligibility_reason)}<br>
      <b>As written:</b> ${esc(e.eligibility_text)}<br>
      <b>Status:</b> ${esc(e.status_reason)}${e.verified_at ? " · checked " + esc(e.verified_at) : ""}<br>
      <b>Sources:</b> ${e.sources.map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.platform)}</a>`).join(", ")}<br>
      <b>Retrieved:</b> ${esc(e.retrieved_at)}${e.themes.length ? "<br><b>Themes:</b> " + esc(e.themes.join(", ")) : ""}
    </div></details>
    <div class="ev-foot">
      <div class="org"><span class="org-av">${esc(initials(e.organiser !== NS ? e.organiser : e.event_name))}</span>
        <div><small>organiser</small><b title="${esc(e.organiser)}">${esc(e.organiser !== NS ? e.organiser : "not stated")}</b></div></div>
      <div class="go">${e.sources.map((s) => `<a class="srcdot" href="${esc(s.url)}" target="_blank" rel="noopener" title="${esc(s.platform)}">${PLAT[s.platform] || "?"}</a>`).join("")}
        <a class="open-btn" href="${esc(e.registration_url || e.event_url)}" target="_blank" rel="noopener">Open ↗</a></div>
    </div>
  </article>`;
}

function calendar(evs) {
  const items = [];
  for (const e of evs) {
    if (e.start_date !== NS) items.push({ d: e.start_date, end: e.end_date !== NS ? e.end_date : e.start_date, e, kind: "ev" });
    if (e.registration_deadline !== NS) items.push({ d: e.registration_deadline, end: e.registration_deadline, e, kind: "dl" });
  }
  const start = new Date(RESULT.request.window_start + "T00:00:00"), end = new Date(RESULT.request.window_end + "T00:00:00");
  let html = `<div class="cal"><div class="legend"><span><i style="background:var(--mint)"></i>event days</span><span><i style="background:var(--orange)"></i>registration closes</span><span><i style="background:#d6d2e0"></i>closed</span></div>`;
  const today = iso(new Date());
  for (let m = new Date(start.getFullYear(), start.getMonth(), 1); m <= end; m = new Date(m.getFullYear(), m.getMonth() + 1, 1)) {
    const days = new Date(m.getFullYear(), m.getMonth() + 1, 0).getDate();
    html += `<div class="cal-month"><h3>${m.toLocaleString("en", { month: "long", year: "numeric" })}</h3><div class="cal-grid">`;
    html += ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => `<div class="cal-dow">${d}</div>`).join("");
    html += "<div></div>".repeat((m.getDay() + 6) % 7);
    for (let d = 1; d <= days; d++) {
      const ds = `${m.getFullYear()}-${String(m.getMonth() + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
      const here = items.filter((x) => x.d <= ds && ds <= x.end);
      html += `<div class="cal-day ${ds === today ? "today" : ""}"><span class="n">${d}</span>${here.slice(0, 3).map((x) =>
        `<a class="cal-ev ${x.kind === "dl" ? "dl" : ""} ${["closed", "cancelled"].includes(x.e.status) ? "closed" : ""}" href="${esc(x.e.registration_url)}" target="_blank" title="${esc(x.e.event_name)}">${x.kind === "dl" ? "⏳ " : ""}${esc(x.e.event_name)}</a>`).join("")}${here.length > 3 ? `<span style="font-size:10px;font-weight:600">+${here.length - 3} more</span>` : ""}</div>`;
    }
    html += "</div></div>";
  }
  return html + "</div>";
}

function render() {
  if (!RESULT) return;
  const evs = filtered();
  const note = $("#dayFilterNote");
  if (DAY) { note.classList.remove("hidden"); note.innerHTML = `Showing events that start or close on ${fmtDate(DAY)}<button id="clearDay">clear</button>`; $("#clearDay").onclick = () => { DAY = null; drawDays(); render(); }; }
  else note.classList.add("hidden");
  $("#radarCount").textContent = `${evs.length} of ${RESULT.events.length}`;
  $("#results").innerHTML = evs.length ? evs.map(card).join("") : `<div class="empty-note">No events match these filters.</div>`;
  $("#calendar").innerHTML = calendar(evs);
}

init();
