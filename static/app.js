// Hackathon Radar UI — vanilla JS. Streams scan progress from /api/scan/stream (SSE over POST).
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let RESULT = null, VIEW = "list", timerId = null;

function iso(d) { return d.toISOString().slice(0, 10); }
function store(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
function load(k) { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } }

async function init() {
  const meta = await fetch("/api/meta").then((r) => r.json());
  const ks = $("#keyState");
  ks.textContent = meta.api_key_configured ? "TinyFish key ✓" : "TinyFish key missing — add to .env";
  ks.className = "pill " + (meta.api_key_configured ? "ok" : "bad");
  $("#agentCap").textContent = meta.max_agent_runs;
  const saved = load("hr_form") || {};
  const sel = new Set(saved.interests || ["AI/ML", "Web"]);
  $("#interestBox").innerHTML = meta.interests.map((t) => `<span class="chip ${sel.has(t) ? "on" : ""}" data-v="${esc(t)}">${esc(t)}</span>`).join("");
  const srcSel = new Set(saved.sources || Object.keys(meta.sources));
  $("#sourceBox").innerHTML = Object.entries(meta.sources).map(([k, v]) => `<span class="chip ${srcSel.has(k) ? "on" : ""}" data-v="${k}">${esc(v)}</span>`).join("");
  document.querySelectorAll(".chips").forEach((box) => box.addEventListener("click", (e) => { if (e.target.classList.contains("chip")) e.target.classList.toggle("on"); }));
  const t = new Date(); const e = new Date(Date.now() + 60 * 864e5);
  $("#wStart").value = iso(t); $("#wEnd").value = iso(e);
  for (const k of ["extra", "mode", "region", "inst", "year", "team", "gender"]) if (saved[k] != null) $("#" + k).value = saved[k];
  $("#scanForm").addEventListener("submit", (ev) => { ev.preventDefault(); scan(); });
  document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active")); b.classList.add("active"); VIEW = b.dataset.view; render();
  }));
  ["#fStatus", "#fElig", "#fMode", "#fSource", "#fType", "#fText"].forEach((s) => $(s).addEventListener("input", render));
}

function chips(sel) { return [...document.querySelectorAll(sel + " .chip.on")].map((c) => c.dataset.v); }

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

const SRC_STATE = {};
function drawSources() {
  $("#sourceStatus").innerHTML = Object.entries(SRC_STATE).map(([k, s]) =>
    `<div class="src ${s.cls}"><b>${esc(s.label)}</b><span class="st">${esc(s.text)}</span></div>`).join("");
}
function log(msg) { const li = document.createElement("li"); li.textContent = msg; $("#log").prepend(li); }

async function scan() {
  const b = body();
  if (!b.interests.length) { alert("Pick at least one interest"); return; }
  if (!b.sources.length) { alert("Pick at least one source"); return; }
  $("#go").disabled = true; $("#go").textContent = "Scanning live web…";
  $("#empty").classList.add("hidden"); $("#progress").classList.remove("hidden"); $("#log").innerHTML = "";
  $("#progTitle").textContent = "Scanning…";
  for (const k in SRC_STATE) delete SRC_STATE[k];
  const t0 = Date.now(); clearInterval(timerId);
  timerId = setInterval(() => ($("#timer").textContent = Math.round((Date.now() - t0) / 1000) + "s"), 500);
  try {
    const resp = await fetch("/api/scan/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });
    if (!resp.ok) { const t = await resp.text(); throw new Error(t); }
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
  } catch (err) { log("Error: " + err.message); $("#progTitle").textContent = "Scan failed"; }
  clearInterval(timerId); $("#go").disabled = false; $("#go").textContent = "Scan the live web";
}

function handle(ev) {
  switch (ev.type) {
    case "stage": log(`Stage ${ev.stage}: ${ev.msg}`); $("#progTitle").textContent = ev.msg; break;
    case "source_start": SRC_STATE[ev.source] = { label: ev.label, cls: "", text: "running…" }; drawSources(); break;
    case "source_info": if (SRC_STATE[ev.source]) SRC_STATE[ev.source].text = ev.msg; drawSources(); log(`${ev.source}: ${ev.msg}`); break;
    case "source_done": Object.assign(SRC_STATE[ev.source], { cls: "ok", text: `✓ ${ev.found} listings · ${ev.seconds}s` }); drawSources(); break;
    case "source_failed": Object.assign(SRC_STATE[ev.source], { cls: "failed", text: `✗ ${ev.reason}` }); drawSources(); log(`${ev.source} failed: ${ev.reason}`); break;
    case "agent_progress": log(`TinyAgent (${ev.label}): ${ev.msg}`); break;
    case "warn": log("⚠ " + ev.msg); break;
    case "error": log("Error: " + ev.msg); $("#progTitle").textContent = "Scan failed"; break;
    case "result": RESULT = ev.result; $("#progTitle").textContent = `Done in ${RESULT.stats.seconds}s`; showResult(); break;
  }
}

function showResult() {
  const r = RESULT, s = r.stats, tf = s.tinyfish;
  $("#summary").classList.remove("hidden"); $("#toolbar").classList.remove("hidden");
  const cov = Object.values(r.coverage).map((c) => `<span>${c.status === "ok" ? "✅" : "❌"} ${esc(c.label)}: ${c.status === "ok" ? c.found + " listings" : esc(c.reason)}</span>`).join("");
  const counts = Object.entries(r.source_counts).map(([k, v]) => `${esc(k)} ${v}`).join(" · ");
  $("#summary").innerHTML = `
    <div class="stats">
      <div class="stat"><b>${s.total}</b>distinct events</div>
      <div class="stat"><b>${s.open}</b>verified open</div>
      <div class="stat"><b>${Object.keys(r.source_counts).length}</b>sources contributing</div>
      <div class="stat"><b>${s.merged_duplicates}</b>duplicates merged</div>
      <div class="stat"><b>${tf.search_calls}/${tf.fetch_urls}/${tf.agent_runs}</b>TinySearch / TinyFetch URLs / TinyAgent runs</div>
    </div>
    <div class="cov"><b>Coverage:</b> ${cov}</div>
    <div class="cov muted">Events per platform: ${counts || "—"} · generated ${esc(r.generated_at)} · cache hits ${tf.cache_hits}</div>
    ${r.explanation ? `<div class="notice">${esc(r.explanation)}</div>` : ""}`;
  $("#exports").innerHTML = `<b class="muted small" style="align-self:center">Export:</b>
    <a href="/api/export/${r.scan_id}.csv">CSV</a><a href="/api/export/${r.scan_id}.json">JSON</a>
    <a href="/api/export/${r.scan_id}.ics">Calendar (.ics)</a><button id="copyDigest">Copy digest</button>`;
  $("#copyDigest").onclick = async () => { const t = await fetch(`/api/export/${r.scan_id}.txt`).then((x) => x.text());
    try { await navigator.clipboard.writeText(t); $("#copyDigest").textContent = "Copied ✓"; } catch (e) { alert(t); } };
  const plats = [...new Set(r.events.flatMap((e) => e.sources.map((x) => x.platform)))];
  $("#fSource").innerHTML = `<option value="">All sources</option>` + plats.map((p) => `<option>${esc(p)}</option>`).join("");
  render();
}

function filtered() {
  const st = $("#fStatus").value, el = $("#fElig").value, mo = $("#fMode").value, so = $("#fSource").value, ty = $("#fType").value, q = $("#fText").value.toLowerCase();
  return RESULT.events.filter((e) => (!st || e.status === st) && (!el || e.eligibility_label === el) && (!mo || e.mode === mo) &&
    (!so || e.sources.some((x) => x.platform === so)) && (!ty || e.type === ty) &&
    (!q || (e.event_name + " " + e.organiser + " " + e.themes.join(" ")).toLowerCase().includes(q)));
}

const bcls = (v) => "b-" + (v || "").split(" ")[0];
function card(e, i) {
  const bd = e.score_breakdown || {};
  const colors = { interest: "#2f6fec", urgency: "#e5484d", prize: "#f5a524", effort_fit: "#12a594", eligibility: "#8e4ec6" };
  const bar = Object.entries(bd).filter(([k, v]) => v > 0 && colors[k]).map(([k, v]) => `<i title="${k} ${v}" style="width:${v}%;background:${colors[k]}"></i>`).join("");
  const dl = e.days_left == null ? "" : e.days_left >= 0 ? `<b>${e.days_left}d left</b>` : "";
  return `<div class="card">
    <div>
      <h4>${i + 1}. <a href="${esc(e.event_url)}" target="_blank" rel="noopener">${esc(e.event_name)}</a></h4>
      <div class="meta">
        <span class="badge ${bcls(e.status)}" title="${esc(e.status_reason)}">${esc(e.status)}</span>
        <span class="badge ${bcls(e.eligibility_label)}">${esc(e.eligibility_label)}</span>
        <span>${esc(e.type)}</span><span>🗓 ${esc(e.start_date)}${e.end_date !== e.start_date && e.end_date !== "not stated" ? " → " + esc(e.end_date) : ""}</span>
        <span>⏳ reg. deadline: ${esc(e.registration_deadline)} ${dl}</span>
        <span>📍 ${esc(e.mode)}${e.venue !== "not stated" ? " · " + esc(e.venue) : ""}</span>
        <span>🏆 ${esc(e.prize_pool)}</span><span>👥 ${esc(e.team_size)}</span><span>💳 ${esc(e.fee)}</span>
      </div>
      <div class="why">Why: ${esc(e.rank_reason)}</div>
      <div class="reason">Eligibility: ${esc(e.eligibility_reason)}</div>
      <div class="reason">Status: ${esc(e.status_reason)} ${e.verified_at ? "· checked " + esc(e.verified_at) : ""}</div>
      <div class="srcs" style="margin-top:6px">${e.sources.map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.platform)}</a>`).join("")}
        ${e.themes.length ? `<span class="muted small">· ${esc(e.themes.slice(0, 6).join(", "))}</span>` : ""}</div>
      <details><summary>Details &amp; provenance</summary>
        <div>Organiser: ${esc(e.organiser)}<br>Eligibility (as written): ${esc(e.eligibility_text)}<br>
        Registration: <a href="${esc(e.registration_url)}" target="_blank" rel="noopener">${esc(e.registration_url)}</a><br>
        Retrieved: ${esc(e.retrieved_at)} · Score breakdown: ${esc(JSON.stringify(bd))}</div></details>
    </div>
    <div class="score"><b>${Math.round(e.score)}</b><span class="muted small">score</span><div class="bar">${bar}</div>
      <a class="small" href="${esc(e.registration_url)}" target="_blank" rel="noopener">Open ↗</a></div>
  </div>`;
}

function calendar(evs) {
  const items = [];
  for (const e of evs) {
    if (e.start_date !== "not stated") items.push({ d: e.start_date, end: e.end_date !== "not stated" ? e.end_date : e.start_date, e, kind: "ev" });
    if (e.registration_deadline !== "not stated") items.push({ d: e.registration_deadline, end: e.registration_deadline, e, kind: "dl" });
  }
  const start = new Date(RESULT.request.window_start), end = new Date(RESULT.request.window_end);
  let html = ""; const today = iso(new Date());
  for (let m = new Date(start.getFullYear(), start.getMonth(), 1); m <= end; m = new Date(m.getFullYear(), m.getMonth() + 1, 1)) {
    const days = new Date(m.getFullYear(), m.getMonth() + 1, 0).getDate();
    html += `<div class="panel cal-month"><h3>${m.toLocaleString("en", { month: "long", year: "numeric" })}</h3><div class="cal-grid">`;
    html += ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => `<div class="cal-dow">${d}</div>`).join("");
    const pad = (m.getDay() + 6) % 7; html += "<div></div>".repeat(pad);
    for (let d = 1; d <= days; d++) {
      const ds = `${m.getFullYear()}-${String(m.getMonth() + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
      const here = items.filter((x) => x.d <= ds && ds <= x.end && (x.kind === "dl" || x.d === ds || d === 1));
      html += `<div class="cal-day ${ds === today ? "today" : ""}"><span class="n">${d}</span>${here.slice(0, 4).map((x) =>
        `<a class="cal-ev ${x.kind === "dl" ? "dl" : ""} ${["closed", "cancelled"].includes(x.e.status) ? "closed" : ""}" href="${esc(x.e.registration_url)}" target="_blank" title="${esc(x.e.event_name)}">${x.kind === "dl" ? "⏳ " : ""}${esc(x.e.event_name)}</a>`).join("")}${here.length > 4 ? `<span class="muted">+${here.length - 4}</span>` : ""}</div>`;
    }
    html += "</div></div>";
  }
  return `<p class="muted small">Green = event start · amber ⏳ = registration deadline · grey = closed.</p>` + html;
}

async function render() {
  if (!RESULT) return;
  const evs = filtered();
  if (VIEW === "list") $("#results").innerHTML = evs.length ? evs.map(card).join("") : `<div class="panel">No events match these filters.</div>`;
  else if (VIEW === "calendar") $("#results").innerHTML = calendar(evs);
  else { const t = await fetch(`/api/export/${RESULT.scan_id}.txt`).then((x) => x.text()); $("#results").innerHTML = `<div class="panel"><h3>Shareable digest</h3><pre class="digest">${esc(t)}</pre></div>`; }
}

init();
