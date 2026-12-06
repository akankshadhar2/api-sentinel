/* API Sentinel demo UI.
 * Renders data/bundle.json (recorded outputs + committed results) and, when the local server points at a checkout of
 * main, real backend runs of demo/app.py. Every number and result shown is read from that data. Playback pacing is
 * presentation only and is never shown as model or execution time. */
"use strict";

// ------------------------------------------------------------------------------------------------ icons
const P = {
  play: '<path d="M7 4.5v15l12-7.5z"/>',
  pause: '<path d="M8 5v14M16 5v14"/>',
  prev: '<path d="M15 6l-6 6 6 6"/>',
  next: '<path d="M9 6l6 6-6 6"/>',
  skip: '<path d="M5 5l9 7-9 7zM18 5v14"/>',
  replay: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
  chev: '<path d="M9 6l6 6-6 6"/>',
  check: '<path d="M5 12.5 10 17 19 7"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  minus: '<path d="M6 12h12"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  run: '<path d="M4 6h16M4 12h10M4 18h7"/>',
  diff: '<path d="M8 3v12M2 9h12"/><path d="M16 21V9M10 15h12" opacity=".55"/>',
  flask: '<path d="M9 3h6M10 3v6L4.5 19a1.5 1.5 0 0 0 1.3 2h12.4a1.5 1.5 0 0 0 1.3-2L14 9V3"/>',
  db: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/>',
  split: '<rect x="3" y="4" width="7" height="16" rx="1.5"/><rect x="14" y="4" width="7" height="16" rx="1.5"/>',
  chart: '<path d="M3 3v18h18"/><path d="M7 15v3M12 10v8M17 6v12"/>',
  loop: '<path d="M4 12a8 8 0 0 1 14-5.3L20 9"/><path d="M20 4v5h-5"/><path d="M20 12a8 8 0 0 1-14 5.3L4 15"/><path d="M4 20v-5h5"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1 7 17M17 7l2.1-2.1"/>',
};
const icon = (n) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[n] || ""}</svg>`;

// ------------------------------------------------------------------------------------------------ helpers
const $ = (s, r = document) => r.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (x, d = 3) => (typeof x === "number" ? x.toFixed(d) : x ?? "–");
const int = (x) => (typeof x === "number" ? x.toLocaleString("en-US") : x ?? "–");
const ms = (x) => (x == null ? "" : x >= 1000 ? `${(x / 1000).toFixed(1)} s` : `${x.toFixed(x < 10 ? 1 : 0)} ms`);
const parseCI = (s) => { const m = String(s || "").match(/([\d.]+)\s*,\s*([\d.]+)/); return m ? [+m[1], +m[2]] : null; };
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

const LABEL = { BREAKING: ["Breaking", "b-red"], POTENTIALLY_BREAKING: ["Potentially breaking", "b-amber"], NON_BREAKING: ["Not breaking", "b-green"] };
const OUTCOME = { CONFIRMED_REGRESSION: ["Regression", "b-red"], COMPATIBLE: ["Passed", "b-green"], BEHAVIOR_CHANGED: ["Behavior changed", "b-amber"], INCONCLUSIVE: ["Inconclusive", ""], INVALID_TEST: ["Invalid", ""], EXECUTION_ERROR: ["Error", ""] };
const CATEGORY = { compatibility: "Existing behavior", positive: "Normal use", boundary: "Edge case", negative: "Invalid input" };
const label = (l) => { const [t, c] = LABEL[l] || [l ? String(l) : "No verdict", ""]; return `<span class="badge ${c}">${esc(t)}</span>`; };
const outcome = (o) => { const [t, c] = OUTCOME[o] || [o, ""]; return `<span class="badge ${c}">${esc(t)}</span>`; };
const plainLabel = (l) => (LABEL[l] || [l || "No verdict"])[0];

function jsonHtml(v) {
  const s = JSON.stringify(v, null, 2) ?? "null";
  return esc(s).replace(/(&quot;(?:[^&]|&(?!quot;))*?&quot;)(\s*:)?|\b(true|false)\b|\bnull\b|-?\b\d+(?:\.\d+)?(?:e[+-]?\d+)?\b/g,
    (m, str, colon, bool) => {
      if (str) return colon ? `<span class="j-key">${str}</span>${colon}` : `<span class="j-str">${str}</span>`;
      if (bool) return `<span class="j-bool">${m}</span>`;
      if (m === "null") return `<span class="j-null">${m}</span>`;
      return `<span class="j-num">${m}</span>`;
    });
}
/* Pretty-print `obj`, highlighting every line whose JSON path does not exist in `other` (spec diff view). */
function diffJsonHtml(obj, other, mark) {
  const has = (o, path) => { let c = o; for (const k of path) { if (c == null || typeof c !== "object" || !(k in c)) return false; c = c[k]; } return true; };
  const lines = [];
  const walk = (v, path, indent, key, trailing) => {
    const pad = "  ".repeat(indent);
    const cls = path.length && !has(other, path) ? mark : "";
    const kp = key != null ? `<span class="j-key">${esc(JSON.stringify(key))}</span>: ` : "";
    if (v && typeof v === "object") {
      const isArr = Array.isArray(v);
      const entries = isArr ? v.map((x, i) => [i, x]) : Object.entries(v);
      if (!entries.length) { lines.push([cls, pad + kp + (isArr ? "[]" : "{}") + trailing]); return; }
      lines.push([cls, pad + kp + (isArr ? "[" : "{")]);
      entries.forEach(([k, x], i) => walk(x, path.concat([k]), indent + 1, isArr ? null : k, i < entries.length - 1 ? "," : ""));
      lines.push([cls, pad + (isArr ? "]" : "}") + trailing]);
    } else lines.push([cls, pad + kp + jsonHtml(v) + trailing]);
  };
  walk(obj, [], 0, null, "");
  return lines.map(([c, h]) => (c ? `<span class="${c}">${h}</span>` : h)).join("\n");
}

// ------------------------------------------------------------------------------------------------ state
const store = { get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* unavailable */ } } };
const S = {
  bundle: null, backend: null, case: null, run: null, runSource: "recorded", steps: [], idx: 0, started: false,
  playing: false, timer: null, stepMode: store.get("sentinel.step") === "1", memory: true, feedback: true, speed: +store.get("sentinel.speed") || 1,
  view: 0, follow: true, open: {}, busy: false, busyStart: 0, error: null, backendRuns: [],
  testFilter: "all", selectedTest: 0, specTab: "v1", ws2Cond: "gpt41-spec_impact", src: "rec-agent",
};

const B = () => S.bundle;
const W = (c = S.case) => B().ws1_cases[c] || B().ws1;
const contractChanges = (w = W()) => w.changes.filter((c) => c.scope !== "metadata");
const mainChange = () => contractChanges()[0] || null;
const runChange = (run = S.run) => run?.changes?.[0] || null;
const runFlags = (run) => { const h = run?.report_header || ""; return { memory: /memory:\s*on/.test(h), feedback: /feedback:\s*on/.test(h) }; };
const nValid = (ch) => ch.verdicts.filter((v) => v.outcome !== "INVALID_TEST").length;
const nOut = (ch, o) => ch.verdicts.filter((v) => v.outcome === o).length;
const opLabel = (c) => (c?.operations || [])[0] || "";
const isRecorded = (c = S.case) => (B().recorded_cases || [B().case]).includes(c);
const hasWs2 = (c = S.case) => !!B().ws2_runs?.[c];
const hasWs3 = (c = S.case) => !!B().ws3_runs?.[c];
const defaultSrc = (c = S.case) => (hasWs3(c) ? "rec-agent" : isRecorded(c) ? "rec-ws3" : "rec-ws2");
/* Workstream 3 gpt-4.1 benchmark run: one recorded condition per memory/feedback combination */
const ws3Cond = () => (S.memory && S.feedback ? "memory_feedback" : S.memory ? "memory" : S.feedback ? "feedback" : "baseline");
const ws3Run = (c = S.case, cond = ws3Cond()) => B().ws3_runs?.[c]?.[cond] || null;
const memStore = (mem) => (mem?.store ? { ...B().ws3_memory?.[mem.store], ...mem } : mem);
const LIVE_OFF = "Live GPT-4.1 is disabled. Restart the server with SENTINEL_ALLOW_LIVE=1 to enable paid model execution.";
const usd = (x) => (x == null ? "–" : x < 0.01 ? `$${x.toFixed(4)}` : `$${x.toFixed(3)}`);
/* Sources a pair can be run from: [value, label, available, why-not]. Only real recordings or real executions. */
function sourcesFor(c = S.case) {
  const m = S.backend?.modes || {}, r = S.backend?.reasons || {}, noBackend = "needs the local server (python demo_ui/server.py)";
  const out = [];
  if (hasWs3(c)) out.push(["rec-agent", "Recorded — WS1 + WS2 + WS3 (gpt-4.1, all 23 pairs)", true, ""]);
  if (isRecorded(c)) out.push(["rec-ws3", "Recorded — WS1 + WS2 + WS3 (demo run, with call log)", true, ""]);
  if (hasWs2(c)) out.push(["rec-ws2", "Recorded — WS1 + WS2", true, ""]);
  if (isRecorded(c)) out.push(["replay-ws3", "Re-execute WS1 + WS2 + WS3 recording (offline)", !!m.replay, S.backend ? r.replay : noBackend]);
  if (hasWs3(c)) out.push(["replay-agent", "Re-execute WS1 + WS2 + WS3 tests (offline)", !!m.replay_ws2, S.backend ? r.replay_ws2 : noBackend]);
  if (hasWs2(c)) out.push(["replay-ws2", "Re-execute WS1 + WS2 tests (offline)", !!m.replay_ws2, S.backend ? r.replay_ws2 : noBackend]);
  const noChange = !contractChanges(W(c)).length;
  out.push(["live", "Live gpt-4.1 (paid)", !!m.live && !noChange, noChange ? "Workstream 1 found no contract change in this pair" : S.backend ? r.live || LIVE_OFF : LIVE_OFF]);
  return out;
}
const srcUsesWs3 = (src = S.src) => ["rec-agent", "replay-agent", "rec-ws3", "replay-ws3", "live"].includes(src);
/* The demo recording and its replay only exist with memory and feedback both on or both off */
const pairedToggles = (src = S.src) => ["rec-ws3", "replay-ws3"].includes(src);
const shortTitle = (t, req) => {
  let s = String(t || "");
  if (req) s = s.replace(new RegExp(`^${req.method}\\s+${req.path.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*`, "i"), "");
  return s ? s[0].toUpperCase() + s.slice(1) : s;
};
const attemptsOf = (ch) => { const by = {}; ch.generation.candidates.forEach((x) => (by[x.attempt] = by[x.attempt] || []).push(x)); return by; };

function responseFields(spec, opText) {
  const [method, path] = String(opText || "").split(" ");
  const op = spec.paths?.[path]?.[method?.toLowerCase()];
  const resp = op?.responses?.["200"] || op?.responses?.["201"] || Object.values(op?.responses || {})[0];
  let schema = resp?.content?.["application/json"]?.schema, name = null;
  if (schema?.$ref) { name = schema.$ref.split("/").pop(); schema = spec.components?.schemas?.[name]; }
  const req = schema?.required || [];
  const typeOf = (p) => p.type || (p.anyOf || p.oneOf || []).map((x) => x.type || (x.$ref || "").split("/").pop() || "?").join(" | ") || "object";
  return { name, fields: Object.entries(schema?.properties || {}).map(([k, p]) => ({ name: k, type: typeOf(p), required: req.includes(k) })) };
}
function fieldDiff() {
  const sp = W().specs, op = opLabel(mainChange());
  const a = responseFields(sp.v1, op), b = responseFields(sp.v2, op);
  const n1 = new Set(a.fields.map((f) => f.name)), n2 = new Set(b.fields.map((f) => f.name));
  const changed = a.fields.filter((f) => n2.has(f.name) && JSON.stringify(f) !== JSON.stringify(b.fields.find((g) => g.name === f.name)));
  return { op, schema: a.name || b.name, v1: a.fields, v2: b.fields, removed: a.fields.filter((f) => !n2.has(f.name)),
    added: b.fields.filter((f) => !n1.has(f.name)), changed };
}

// ------------------------------------------------------------------------------------------------ run steps
/* Minimum on-screen durations (ms, before the pace factor). Presentation pacing only. */
const PACE = { stage: 2500, reveal: 3000, item: 1800, result: 3000, verdict: 4500 };
const STAGES = [
  { id: 1, name: "Compare APIs", ws: "Change analysis" },
  { id: 2, name: "Understand impact", ws: "Change analysis" },
  { id: 3, name: "Generate tests", ws: "Test generation" },
  { id: 4, name: "Verify the change", ws: "Test execution" },
];

function buildSteps(run) {
  const steps = [{ stage: 1, key: "changes", dur: PACE.reveal }, { stage: 2, key: "label", dur: PACE.reveal }, { stage: 2, key: "checks", dur: PACE.reveal }];
  const ch = runChange(run);
  if (!ch) return steps.concat([{ stage: 5, key: "done", dur: 0 }]);
  steps.push({ stage: 3, key: "start", dur: PACE.stage });
  if (runFlags(run).memory && (ch.agent.memory_hits || []).length) steps.push({ stage: 3, key: "memory", dur: PACE.reveal });
  ch.verdicts.forEach((_, i) => steps.push({ stage: 3, key: `test${i}`, dur: PACE.item }));
  if ((ch.generation.provenance?.attempts || 1) > 1) steps.push({ stage: 3, key: "repair", dur: PACE.reveal });
  steps.push({ stage: 4, key: "start", dur: PACE.stage });
  ch.verdicts.forEach((_, i) => steps.push({ stage: 4, key: `result${i}`, dur: PACE.result }));
  steps.push({ stage: 4, key: "verdict", dur: PACE.verdict });
  steps.push({ stage: 5, key: "done", dur: 0 });
  return steps;
}
const cur = () => S.steps[S.idx] || { stage: 0, key: "idle" };
const finished = () => S.started && cur().stage === 5;
const seen = (stage, key) => S.started && S.steps.slice(0, S.idx + 1).some((s) => s.stage === stage && s.key === key);
const isNew = (stage, key) => S.started && cur().stage === stage && cur().key === key;
const fade = (stage, key) => (isNew(stage, key) ? "appear" : "");
function stageState(id) {
  if (!S.started) return "queued";
  const c = cur().stage;
  if (S.busy && id >= 3) return c >= 3 && id === 3 ? "running" : "queued";
  if (id < c) return id >= 3 && !runChange() ? "skipped" : "done";
  if (id === c) return S.playing || S.stepMode ? "running" : "paused";
  return "queued";
}

// ------------------------------------------------------------------------------------------------ playback
function resetRun(run, source) {
  stop();
  S.run = run; S.runSource = source; S.steps = buildSteps(run); S.idx = 0; S.started = false; S.view = 0; S.follow = true;
  S.selectedTest = 0; S.open = {};
}
function begin() {
  S.started = true; S.idx = 0; S.view = 1; S.follow = true; S.open = {};
  S.playing = !S.stepMode; refresh(); schedule();
}
function schedule() {
  clearTimeout(S.timer);
  if (!S.playing || S.stepMode) return;
  if (cur().stage === 5) { S.playing = false; refresh(); return; }
  if (S.idx >= S.steps.length - 1) { if (S.busy) S.timer = setTimeout(schedule, 400); return; } // waiting for the backend
  S.timer = setTimeout(() => { advance(); schedule(); }, cur().dur / S.speed);
}
function advance() { if (S.idx < S.steps.length - 1) { S.idx += 1; if (S.follow) S.view = Math.min(cur().stage, 4); refresh(); } }
function back() { if (S.idx > 0) { S.idx -= 1; if (S.follow) S.view = Math.min(cur().stage, 4); refresh(); } }
function stop() { S.playing = false; clearTimeout(S.timer); }
function togglePlay() { if (!S.started) return startRun(); if (S.stepMode) return advance(); if (S.playing) { stop(); refresh(); } else { if (finished()) return restart(); S.playing = true; refresh(); schedule(); } }
function skipToEnd() { stop(); S.started = true; S.idx = S.steps.length - 1; S.view = runChange() ? 4 : 2; refresh(); }
function restart() { begin(); }

/* Start a run of the current pair with the chosen source. */
function startRun() {
  const src = $("#src")?.value || S.src;
  S.src = src;
  if ($("#opt-mem") && srcUsesWs3(src)) S.memory = $("#opt-mem").checked;
  if ($("#opt-fb") && srcUsesWs3(src)) S.feedback = pairedToggles(src) ? S.memory : $("#opt-fb").checked;
  if (src === "rec-agent") { resetRun(ws3Run(), "recorded"); return begin(); }
  if (src === "replay-agent") return runBackend("replay", "agent");
  if (src === "rec-ws3") { resetRun(B().runs[S.memory ? "full" : "ws2only"], "recorded"); return begin(); }
  if (src === "rec-ws2") { resetRun(B().ws2_runs[S.case] || null, "recorded"); return begin(); }
  if (src === "replay-ws3") return runBackend("replay", "ws3");
  if (src === "replay-ws2") return runBackend("replay", "ws2");
  if (src === "live") return confirmLive();
}

/* Estimate for a live run, from token counts recorded for this same pair (never invented). */
function liveEstimate(c = S.case) {
  const basis = hasWs3(c) ? [ws3Run(c), "Workstream 3's recorded gpt-4.1 run of this pair in the same configuration"]
    : isRecorded(c) ? [B().runs[S.memory ? "full" : "ws2only"], "the recorded full-agent run of this pair"]
    : hasWs2(c) ? [B().ws2_runs[c], "Workstream 2's recorded gpt-4.1 run of this pair (no memory examples in its prompt)"] : null;
  if (!basis) return null;
  const [run, from] = basis, t = run.totals, price = B().meta.price_assumption_usd_per_token["gpt-4.1"];
  const calls = Math.max(1, t.llm_calls), perCall = (t.input_tokens * price.input + t.output_tokens * price.output) / calls;
  const nChanges = Math.max(1, contractChanges(W(c)).length), maxCalls = nChanges * 2 * (S.feedback ? 2 : 1);
  return { typical: perCall * calls * Math.max(1, nChanges / Math.max(1, run.changes.length)), perCall, maxCalls,
    worst: perCall * maxCalls * 1.5, from, tokens: t, nChanges, price };
}
function confirmLive() {
  const e = liveEstimate(), md = $("#modal");
  md.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-labelledby="live-h"><div class="mh" id="live-h">Start a paid live run?</div><div class="mb">
    <p>This runs the Workstream 3 agent on <span class="mono">${esc(S.case)}</span> with <b>gpt-4.1</b> (memory ${S.memory ? "on" : "off"}, feedback ${S.feedback ? "on" : "off"}). Your OpenAI account is charged.</p>
    ${e ? `<div class="kv"><div class="k">Estimated cost</div><div><b>about ${usd(e.typical)}</b></div>
      <div class="k">Upper bound</div><div>${usd(e.worst)} <span class="faint small">(${e.maxCalls} model calls at most: 2 attempts${S.feedback ? " × 2 feedback rounds" : ""} per change × ${e.nChanges} change${e.nChanges > 1 ? "s" : ""}, +50% for longer prompts)</span></div>
      <div class="k">Basis</div><div class="small muted">${int(e.tokens.input_tokens)} input + ${int(e.tokens.output_tokens)} output tokens in ${esc(e.from)}, at $${(e.price.input * 1e6).toFixed(2)} / $${(e.price.output * 1e6).toFixed(2)} per million tokens.</div></div>`
      : `<p class="muted">No recorded token counts for this pair, so no estimate is available.</p>`}
    <p class="small faint">Results are not saved as a recording; running again costs again.</p>
    <div class="row" style="justify-content:flex-end;gap:10px;margin-top:6px"><button class="btn" id="live-cancel">Cancel</button><button class="btn primary" id="live-go">Run live${e ? ` · about ${usd(e.typical)}` : ""}</button></div></div></div>`;
  md.hidden = false;
  const close = () => { md.hidden = true; md.innerHTML = ""; };
  $("#live-cancel").onclick = close;
  md.onclick = (ev) => { if (ev.target === md) close(); };
  $("#live-go").onclick = () => { close(); runBackend("live", "ws3", true); };
  $("#live-cancel").focus();
  md.onkeydown = (ev) => { if (ev.key === "Escape") close(); };
}

// ------------------------------------------------------------------------------------------------ backend
async function fetchJSON(url, opts) {
  const r = await fetch(url, opts);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || `${r.status} ${r.statusText}`);
  return body;
}
async function runBackend(mode, pipeline = "ws3", confirmPaid = false) {
  resetRun(null, mode);
  // stages 1-2 show the committed change-analysis hand-off (the same input demo/app.py reads) while tests run
  S.steps = buildSteps({ changes: [{ verdicts: [], agent: { memory_hits: [] }, generation: { candidates: [], provenance: {} } }] }).filter((s) => s.stage <= 2);
  S.steps.push({ stage: 3, key: "start", dur: 0 });
  S.busy = true; S.busyStart = Date.now(); S.error = null;
  begin();
  const clock = setInterval(() => { const el = $("#busy-clock"); if (el) el.textContent = `${((Date.now() - S.busyStart) / 1000).toFixed(0)} s`; }, 500);
  try {
    const res = await fetchJSON("/api/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode, pipeline, case: S.case, memory: S.memory, feedback: S.feedback, confirm_paid: confirmPaid === true }) });
    S.backendRuns.unshift(res.run);
    const at = Math.min(S.idx, 2);
    S.busy = false;
    S.run = res.run; S.steps = buildSteps(res.run); S.idx = at;
    const t = res.run.totals;
    toast(mode === "live" ? `Live run finished in ${res.run.wall_clock_s} s · ${t.llm_calls} gpt-4.1 call(s), ${int(t.input_tokens)} in / ${int(t.output_tokens)} out tokens, about ${usd(t.est_cost_usd)}.`
      : `Re-executed offline in ${res.run.wall_clock_s} s${res.run.replay_comparison ? ` · ${res.run.replay_comparison.per_test.filter((x) => x.same_outcome).length}/${res.run.replay_comparison.tests} outcomes match the recording` : ""}.`);
    if (!S.stepMode) { S.playing = true; schedule(); }
    refresh();
  } catch (e) {
    S.busy = false; S.error = String(e.message || e); stop();
    S.steps = S.steps.filter((s) => s.stage <= 2).concat([{ stage: 5, key: "done", dur: 0 }]); S.idx = S.steps.length - 1;
    toast(`Backend run failed: ${S.error}`, true); refresh();
  } finally { clearInterval(clock); }
}
function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (err ? " err" : ""); t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), err ? 8000 : 4000);
}

// ------------------------------------------------------------------------------------------------ memory & feedback
// The page itself lives in demo/ws3_dashboard (app.js, style.css, data.js), served by server.py under /mf/.
let mfLoad = null;
function loadMemoryFeedback() {
  const add = (tag, attrs) => new Promise((ok, fail) => {
    const el = Object.assign(document.createElement(tag), attrs);
    el.onload = ok; el.onerror = () => fail(new Error(`could not load ${attrs.src || attrs.href}`));
    document.head.appendChild(el);
  });
  mfLoad = mfLoad || add("link", { rel: "stylesheet", href: "/mf/style.css" })
    .then(() => add("script", { src: "/mf/data.js" })).then(() => add("script", { src: "/mf/app.js" }))
    .catch((e) => { mfLoad = null; throw e; });
  return mfLoad;
}
function viewMemoryFeedback() {
  return `<div class="mf" id="mf-root"><div class="loading-screen"><div class="spinner"></div><p>Loading memory and feedback results…</p></div></div>`;
}
function mountMemoryFeedback(view) {
  loadMemoryFeedback().then(() => {
    const root = view.querySelector("#mf-root");
    if (root && window.MemoryFeedback) window.MemoryFeedback.mount(root);
  }).catch((e) => {
    const root = view.querySelector("#mf-root");
    if (root) root.innerHTML = `<div class="empty-state"><p style="color:var(--text)">Could not load this page.</p><p>${esc(e.message)}</p>
      <p style="margin-top:10px">It needs the local server: <span class="mono">python demo_ui/server.py</span></p></div>`;
  });
}

// ------------------------------------------------------------------------------------------------ chrome
const ROUTES = [
  { path: "", name: "Run", ico: "run", render: viewRun },
  { path: "analysis", name: "Change analysis", ico: "diff", render: viewAnalysis },
  { path: "tests", name: "Tests", ico: "flask", render: viewTests },
  { path: "memory", name: "Memory", ico: "db", render: viewMemory },
  { path: "compare", name: "Comparison", ico: "split", render: viewCompare },
  { path: "results", name: "Evaluation", ico: "chart", render: viewResults },
  { path: "memory-feedback", name: "Memory & feedback", ico: "loop", render: viewMemoryFeedback, mount: mountMemoryFeedback },
  { path: "settings", name: "Settings", ico: "gear", render: viewSettings },
];
const route = () => ROUTES.find((r) => r.path === location.hash.replace(/^#\/?/, "").split("?")[0]) || ROUTES[0];
function renderNav() {
  const c = route();
  const a = (r) => `<a href="#/${r.path}" class="${r === c ? "active" : ""}" ${r === c ? 'aria-current="page"' : ""}>${icon(r.ico)}<span>${r.name}</span></a>`;
  $("#nav").innerHTML = a(ROUTES[0]) + `<div class="nav-label">Inspect</div>` + ROUTES.slice(1, 5).map(a).join("") +
    `<div class="nav-label">Project</div>` + ROUTES.slice(5).map(a).join("");
  $("#sidebar-foot").innerHTML = `${Object.keys(B().ws1_cases).length} benchmark pairs<br>${S.backend ? "backend connected" : "offline"}`;
}
function updateChrome() {
  const src = S.runSource, ds = $("#data-source");
  const ws2 = S.run?.pipeline === "ws2" || (!S.run && S.src.endsWith("ws2"));
  ds.className = "source" + (src === "live" ? " live" : "");
  ds.innerHTML = `<span class="dot"></span>${src === "live" ? "Live run" : src === "replay" ? `Re-executed offline · ${ws2 ? "WS1 + WS2" : "WS1 + WS2 + WS3"}` : `Recorded — ${ws2 ? "WS1 + WS2" : "WS1 + WS2 + WS3"}`}`;
  ds.title = src === "recorded" ? "Showing recorded results; nothing is being called" : src === "replay" ? "Recorded tests executed again against the V1/V2 mock services; no model calls" : "Live gpt-4.1 run of demo/app.py";
  let li = $("#live-ind");
  if (!li) { li = document.createElement("span"); li.id = "live-ind"; ds.after(li); }
  const liveOn = !!S.backend?.modes?.live;
  li.className = liveOn ? "live-ind" : ""; li.hidden = !liveOn;
  li.textContent = liveOn ? "Live mode on · paid" : ""; li.title = liveOn ? "SENTINEL_ALLOW_LIVE=1: live runs call gpt-4.1 and cost money. Each run asks for confirmation." : "";
}
function render() {
  if (!S.bundle) return;
  const r = route();
  $("#crumb").textContent = r.name;
  renderNav();
  $("#view").innerHTML = r.render();
  if (r.mount) r.mount($("#view"));
  updateChrome();
}
function refresh() {
  updateChrome();
  if (route().path !== "") return;
  const ws = $("#workspace");
  if (!ws) return render();
  const sc = $("#detail")?.scrollTop;
  ws.innerHTML = workspaceInner();
  const tb = $("#runbar"); if (tb) tb.innerHTML = runbarInner();
}

// ------------------------------------------------------------------------------------------------ run view
function viewRun() {
  return `<div class="runhead">
      <div class="pair">
        <label class="faint small" for="case">API pair</label>
        <select id="case" class="select" ${S.busy ? "disabled" : ""}>${Object.keys(B().ws1_cases).map((c) => `<option value="${esc(c)}" ${c === S.case ? "selected" : ""}>${esc(c)}${isRecorded(c) ? "  · full agent recording" : ""}</option>`).join("")}</select>
        <span class="faint small">${esc(W().specs.v1.info?.title || "")} · ${esc(W().specs.v1.info?.version)} → ${esc(W().specs.v2.info?.version)}</span>
      </div>
      <div class="runbar" id="runbar">${runbarInner()}</div>
    </div>
    <div id="workspace">${workspaceInner()}</div>`;
}

function runbarInner() {
  if (!S.started || finished() || S.error) {
    const opts = sourcesFor();
    if (!opts.some(([v, , ok]) => v === S.src && ok)) S.src = (opts.find(([, , ok]) => ok) || ["rec-ws2"])[0];
    const live = opts.find(([v]) => v === "live"), memOk = srcUsesWs3();
    const note = S.src === "live" ? "Live mode: each run calls gpt-4.1 and is charged; you confirm the estimated cost first."
      : !live[2] ? esc(live[3]) : S.src.endsWith("ws2") ? "WS1 + WS2 recording: Workstream 3 memory and feedback are not included." : "";
    return `<select id="src" class="select" title="Where results come from">${opts.map(([v, t, ok, why]) => `<option value="${v}" ${ok ? "" : "disabled"} ${v === S.src ? "selected" : ""} ${why ? `title="${esc(why)}"` : ""}>${t}${ok ? "" : " — unavailable"}</option>`).join("")}</select>
      <label class="check" ${memOk ? "" : 'title="Not part of WS1 + WS2 recordings"'}><input type="checkbox" id="opt-mem" ${memOk && S.memory ? "checked" : ""} ${memOk ? "" : "disabled"}> Memory</label>
      <label class="check" title="${memOk ? (pairedToggles() ? "This recording has memory and feedback both on or both off" : "Re-prompt with V1 execution results") : "Not part of WS1 + WS2 recordings"}"><input type="checkbox" id="opt-fb" ${memOk && (pairedToggles() ? S.memory : S.feedback) ? "checked" : ""} ${memOk && !pairedToggles() ? "" : "disabled"}> Feedback</label>
      <label class="check" title="Advance manually with → or Next"><input type="checkbox" id="opt-step" ${S.stepMode ? "checked" : ""}> Step through</label>
      <button class="btn primary" data-act="run">${icon(finished() ? "replay" : "play")} ${finished() ? "Run again" : "Run"}</button>
      ${note ? `<div class="runnote ${S.src === "live" ? "warn" : ""}">${note}</div>` : ""}`;
  }
  return `${S.stepMode
      ? `<button class="btn" data-act="back" ${S.idx === 0 ? "disabled" : ""}>${icon("prev")} Back</button><button class="btn primary" data-act="next">Next ${icon("next")}</button>`
      : `<button class="btn" data-act="toggle">${S.playing ? `${icon("pause")} Pause` : `${icon("play")} Resume`}</button>`}
    <button class="btn quiet" data-act="skip" ${S.busy ? "disabled" : ""}>${icon("skip")} Show results</button>`;
}

function workspaceInner() {
  return `<div class="workspace">
    <aside class="pipeline" aria-label="Pipeline">${pipelineRows()}${S.started ? summaryCard() : ""}</aside>
    <section class="detail" id="detail" aria-live="polite">${S.view === 0 ? inputsPanel() : stagePanel(S.view)}</section>
  </div>`;
}

function stageResult(id) {
  const ch = runChange(), cc = contractChanges(), m = mainChange();
  if (id === 1) return cc.length ? plural(cc.length, "change") + " found" : "no contract change";
  if (id === 2) return m ? plainLabel(m.label) : "nothing to assess";
  if (id === 3) return ch ? `${nValid(ch)} valid tests` : S.busy ? "generating…" : "not run";
  if (id === 4) return ch ? (/^BREAKING/.test(S.run.verdict || "") ? "Breaking confirmed" : "No regression") : "not run";
  return "";
}
function usageLine(run) {
  const t = run?.totals;
  if (!t || !t.llm_calls) return "no model usage recorded";
  const how = run.source === "live" ? "used now" : run.source === "replay" ? "originally" : "recorded";
  return `gpt-4.1 ${how}: ${plural(t.llm_calls, "call")}, ${int(t.input_tokens)} in / ${int(t.output_tokens)} out tokens, about ${usd(t.est_cost_usd)}${run.source === "replay" ? " (no calls now)" : ""}`;
}
function pipelineRows() {
  return `<ol class="pipe">${STAGES.map((st) => {
    const state = stageState(st.id);
    const ico = state === "done" ? icon("check") : state === "skipped" ? icon("minus") : state === "running" ? '<span class="spin"></span>' : `<span class="num">${st.id}</span>`;
    return `<li><button class="pipe-row ${state} ${S.view === st.id ? "sel" : ""}" data-view="${st.id}" ${state === "queued" && !finished() ? "disabled" : ""}>
      <span class="pi">${ico}</span><span class="pt"><span class="pn">${st.name}</span><span class="ps">${state === "done" || state === "skipped" || (finished() && state !== "queued") ? esc(stageResult(st.id)) : state === "running" ? (st.id === 3 && S.busy ? `generating… <span id="busy-clock">0 s</span>` : "in progress") : esc(st.ws)}</span></span></button></li>`;
  }).join("")}</ol>
  <button class="pipe-input ${S.view === 0 ? "sel" : ""}" data-view="0">Inputs: two OpenAPI specs</button>`;
}
function summaryCard() {
  const ch = runChange();
  if (!finished()) return "";
  if (!ch) return `<div class="sumcard"><div class="faint small">Tests</div><p class="small muted">${S.error ? "Backend run failed." : "No demo test run for this pair."} Change analysis above is from the committed gpt-4.1 run.${wsLine(S.case)}</p></div>`;
  const breaking = /^BREAKING/.test(S.run.verdict || "");
  return `<div class="sumcard ${breaking ? "bad" : "good"}"><div class="faint small">Verdict</div><div class="sv">${breaking ? "Breaking change confirmed" : "No regression observed"}</div>
    <div class="small muted">${plural(nOut(ch, "CONFIRMED_REGRESSION"), "regression")} · ${nOut(ch, "COMPATIBLE")} passed</div>
    <div class="small faint" style="margin-top:6px">${S.run.pipeline === "ws2" ? "WS1 + WS2 · no memory or feedback" : "WS1 + WS2 + WS3"} · ${usageLine(S.run)}</div>
    ${S.run.pipeline !== "ws2" && (hasWs3() || isRecorded()) ? `<a class="small link" href="#/compare">Compare memory and feedback on/off →</a>` : ""}</div>`;
}

function panelHead(title, sub, extra = "") {
  return `<header class="dh"><div><h2>${title}</h2>${sub ? `<p>${sub}</p>` : ""}</div>${extra}</header>`;
}
function disclosure(id, title, body, meta = "") {
  const open = !!S.open[id];
  return `<div class="disc ${open ? "open" : ""}"><button class="disc-h" data-open="${esc(id)}" aria-expanded="${open}"><span class="chev">${icon("chev")}</span><span class="dt">${title}</span><span class="dm">${meta}</span></button>
    ${open ? `<div class="disc-b">${body}</div>` : ""}</div>`;
}

function inputsPanel() {
  const fd = mainChange() ? fieldDiff() : null, sp = W().specs;
  const col = (title, ver, fields, eps) => `<div class="version"><div class="vh"><span>${title}</span><span>v${esc(ver)}</span></div>
    ${eps.map((e) => `<div class="op">${esc(e.method)} ${esc(e.path)}</div>`).join("")}
    ${fd && fields.length ? `<div class="faint small" style="margin:8px 0 4px">${esc(fd.op)} returns ${esc(fd.schema || "")}</div>${fields.map((f) => `<div class="field">${esc(f.name)}<span class="ty">: ${esc(f.type)}</span></div>`).join("")}` : ""}</div>`;
  return `${panelHead("Inputs", "Two versions of the same API. Run the pipeline to find out whether the new version breaks existing clients.")}
    <div class="versions">${col("Before", sp.v1.info?.version, fd?.v1 || [], sp.v1_endpoints)}${col("After", sp.v2.info?.version, fd?.v2 || [], sp.v2_endpoints)}</div>
    ${disclosure("specs", "OpenAPI documents", `<div class="tabs"><button class="tab ${S.specTab === "v1" ? "on" : ""}" data-spec="v1">V1</button><button class="tab ${S.specTab === "v2" ? "on" : ""}" data-spec="v2">V2</button></div>
      <pre class="code mono">${S.specTab === "v1" ? diffJsonHtml(sp.v1, sp.v2, "hl-removed") : diffJsonHtml(sp.v2, sp.v1, "hl-removed")}</pre>`, "highlighted lines differ")}
    ${!S.started ? `<div class="hint">${isRecorded() ? "This pair has a recorded end-to-end run with gpt-4.1." : "This pair has recorded change analysis. Tests need a live run (backend)."} Press <b>Run</b> to start.</div>` : ""}`;
}

function stagePanel(id) {
  const state = stageState(id);
  if (state === "queued") return `${panelHead(STAGES[id - 1].name)}<div class="empty-state">Waiting for earlier stages.</div>`;
  return [null, panelCompare, panelImpact, panelTests, panelVerify][id]();
}

function panelCompare() {
  const cc = contractChanges(), fd = cc.length ? fieldDiff() : null, s = W().summary;
  if (!seen(1, "changes") && S.started) return panelHead("Compare APIs") + `<div class="loading-line"><span class="spin"></span> Comparing specifications…</div>`;
  if (!cc.length) return `${panelHead("Compare APIs", "oasdiff found no change that affects the API contract.")}<p class="muted">${esc(W().changes.map((c) => (c.description || [])[0]).join("; ") || "No findings.")}</p>`;
  const diffBox = fd && (fd.removed.length || fd.added.length || fd.changed.length) ? `<div class="diff">
      <div class="dh">${esc(fd.op)} · response ${esc(fd.schema || "")}</div>
      ${fd.v1.map((f) => fd.removed.includes(f) ? `<div class="dl del">- ${esc(f.name)}: ${esc(f.type)}</div>`
        : fd.changed.includes(f) ? `<div class="dl del">- ${esc(f.name)}: ${esc(f.type)}</div><div class="dl add">+ ${esc(f.name)}: ${esc(fd.v2.find((g) => g.name === f.name).type)}</div>`
        : `<div class="dl ctx">  ${esc(f.name)}: ${esc(f.type)}</div>`).join("")}
      ${fd.added.map((f) => `<div class="dl add">+ ${esc(f.name)}: ${esc(f.type)}</div>`).join("")}</div>` : "";
  if (S.open.cmpspec === undefined) S.open.cmpspec = true;
  return `${panelHead("Compare APIs", `${plural(cc.length, "change")} that can affect existing clients${s.oasdiff ? `, found by oasdiff ${esc(s.oasdiff.version)}` : ""}.`)}
    <div class="${fade(1, "changes")}">
      ${diffBox}
      ${disclosure("cmpspec", "V1 vs V2 specification", specSideBySide(), "highlighted lines differ")}
      <div class="rows">${cc.map((c, i) => disclosure(`chg${i}`, esc((c.description || [])[0]), `<div class="kv">
          <div class="k">Operation</div><div class="mono">${esc((c.operations || []).join(", "))}</div>
          <div class="k">Change type</div><div class="mono">${esc(c.change_type)} · ${esc(c.direction || "")}</div>
          <div class="k">oasdiff rule</div><div class="mono">${esc(c.rule_id)}</div></div>
          ${disclosure(`ev${i}`, "Resolved evidence", `<pre class="code mono">${jsonHtml(c.evidence)}</pre>`)}`, `<span class="mono">${esc(opLabel(c))}</span>`)).join("")}</div>
      ${disclosure("be1", "What ran in the backend", backendCompare(), "Workstream 1 · analyze")}
    </div>`;
}

const txt = (x) => {
  if (x == null) return "";
  if (typeof x === "string") return x;
  if (x.previously_valid_behavior || x.failure_mode) return [x.previously_valid_behavior, x.failure_mode && `→ ${x.failure_mode}`, x.likelihood && `(${String(x.likelihood).replace(/_/g, " ")})`].filter(Boolean).join(" ");
  return x.statement || x.description || x.summary || "";
};
function checksTable(c, k = "0") {
  const r = c.rules, sb = c.severity_baseline, li = c.llm_impact || {}, sm = W().summary, d = c.llm_diagnostics || {};
  const row = (id, name, lab, meta, body) => disclosure(`chk${k}-${id}`, `<span class="chk-n">${name}</span>${lab}`, body, meta);
  return `<div class="rows checks-d">
    ${row("r", "Rule-based check", label(r.label), `<span class="mono">${esc(r.rule || r.abstain_reason || "")}</span>`, `<div class="kv">
      <div class="k">What runs</div><div>Deterministic rules (${esc(sm.rules?.version || "rules")}) match the change type and direction against a fixed table. No model involved.</div>
      <div class="k">Input</div><div class="mono small">${esc(c.change_type)} · ${esc(c.direction || "")} · ${esc(c.rule_id)}</div>
      <div class="k">Matched rule</div><div class="mono">${esc(r.rule || "none")}</div>
      <div class="k">Rationale</div><div>${esc(r.rationale || r.abstain_reason || "–")}</div>
      <div class="k">Confidence</div><div>${esc(r.confidence || "–")}</div></div>`)}
    ${row("o", "Spec diff tool (oasdiff)", label(sb.label), `<span class="mono">level ${esc(sb.oasdiff_level)}</span>`, `<div class="kv">
      <div class="k">What runs</div><div>oasdiff ${esc(sm.oasdiff?.version || "")} compares the two OpenAPI documents and assigns its own severity to each finding; the level is mapped to a label (${esc(sb.version || "")}).</div>
      <div class="k">oasdiff check</div><div class="mono">${esc(c.rule_id)}</div>
      <div class="k">Tool severity</div><div class="mono">${esc(c.tool_severity)} → ${esc(sb.label)}</div></div>`)}
    ${row("a", "AI impact reasoning", li.status === "accepted" ? label(li.label) : `<span class="badge">output rejected by validator</span>`, li.status === "accepted" ? `confidence ${esc(li.confidence)}` : "", `<div class="kv">
      <div class="k">What runs</div><div>${esc(sm.llm?.model?.name || "The model")} reads the change and its resolved evidence (prompt ${esc(sm.llm?.prompt || "")}) and returns structured JSON. A validator checks it against the schema and the evidence before it is accepted.</div>
      <div class="k">Status</div><div>${esc(li.status || "not run")}${li.error ? ` · ${esc(li.error)}` : ""}${d.error_kind ? ` · ${esc(d.error_kind)}` : ""}</div>
      <div class="k">Final label</div><div>${label(c.label)} <span class="faint small">taken from ${esc(c.label_source === "llm_impact" ? "AI impact reasoning" : c.label_source)}</span></div></div>
      ${d.raw_output ? disclosure(`raw${k}`, "Raw model output", `<pre class="code mono">${esc(d.raw_output)}</pre>`) : ""}`)}
  </div>`;
}
function kvJson(o) { return `<pre class="code mono">${jsonHtml(o)}</pre>`; }
function backendCompare() {
  const sm = W().summary, i = sm.inputs || {};
  return `<ol class="be-steps">
    <li><b>Load and canonicalize</b> both OpenAPI documents.<div class="mono small faint">V1 ${esc(i.base?.path || "")}<br>sha256 ${esc((i.base?.sha256 || "").slice(0, 16))}…<br>V2 ${esc(i.revision?.path || "")}<br>sha256 ${esc((i.revision?.sha256 || "").slice(0, 16))}…</div></li>
    <li><b>Run oasdiff ${esc(sm.oasdiff?.version || "")}</b>: ${esc(sm.oasdiff?.n_findings ?? "–")} raw findings.</li>
    <li><b>Normalize</b> findings into semantic changes: ${esc(sm.n_semantic_changes ?? "–")}; metadata-only changes are dropped, leaving <b>${esc(sm.n_contract_changes ?? "–")}</b> contract change(s).</li>
    <li><b>Resolve evidence</b>: the schema fragments in V1 and V2 each change points to (shown under each change above).</li></ol>
    <p class="faint small">${esc(sm.analyze_version || "")} · run ${esc(W().run)} · ${esc(sm.started_at || "")} → ${esc(sm.finished_at || "")}</p>
    ${disclosure("be1j", "Run summary (JSON)", kvJson({ inputs: sm.inputs, oasdiff: sm.oasdiff, n_semantic_changes: sm.n_semantic_changes, n_contract_changes: sm.n_contract_changes }))}`;
}
function backendImpact() {
  const sm = W().summary;
  return `<ol class="be-steps">
    <li><b>Rules</b> (${esc(sm.rules?.version || "")}): deterministic label per change.</li>
    <li><b>oasdiff severity</b>: the tool's own level mapped to a label, as a baseline.</li>
    <li><b>AI impact reasoning</b>: ${esc(sm.llm?.model?.name || "")}, prompt ${esc(sm.llm?.prompt || "")}; output validated, rejected if invalid.</li>
    <li><b>Final label</b>: the AI label when accepted, otherwise the rules label. Counts: ${esc(Object.entries(sm.labels || {}).map(([k, v]) => `${plainLabel(k)} ${v}`).join(", "))}.</li></ol>
    ${disclosure("be2j", "Configuration (JSON)", kvJson({ rules: sm.rules, llm: sm.llm, labels: sm.labels }))}`;
}
function specSideBySide() {
  const sp = W().specs;
  return `<div class="grid g2 specpair"><div><div class="faint small">V1 · ${esc(sp.v1.info?.version)} <span class="hl-removed" style="width:auto;padding:0 4px">removed or changed</span></div><pre class="code mono" style="max-height:420px">${diffJsonHtml(sp.v1, sp.v2, "hl-removed")}</pre></div>
    <div><div class="faint small">V2 · ${esc(sp.v2.info?.version)} <span class="hl-added" style="width:auto;padding:0 4px">added or changed</span></div><pre class="code mono" style="max-height:420px">${diffJsonHtml(sp.v2, sp.v1, "hl-added")}</pre></div></div>`;
}
function aiReasoning(c, id) {
  const imp = c.impact || {}, s = W().summary;
  if (!c.impact) return c.llm_impact?.error ? disclosure(id, "Why the AI output was rejected", `<p class="muted small">${esc(c.llm_impact.error)}</p>`) : "";
  const list = (xs) => `<ul class="muted">${xs.map((x) => `<li>${esc(txt(x))}</li>`).join("")}</ul>`;
  return disclosure(id, "AI reasoning", `${txt(imp.what_changed) ? `<p class="muted">${esc(txt(imp.what_changed))}</p>` : ""}
    ${(imp.failing_behaviors || []).length ? `<h4>What could fail</h4>${list(imp.failing_behaviors)}` : ""}
    ${(imp.inferred_impact || []).length ? `<h4>Inferred impact</h4>${list(imp.inferred_impact)}` : ""}
    ${(imp.affected_clients || []).length ? `<h4>Affected clients</h4><ul class="muted">${imp.affected_clients.map((x) => `<li>${esc(x.client_profile)}</li>`).join("")}</ul>` : ""}
    ${(imp.direct_evidence || []).length ? `<h4>Evidence cited</h4>${list(imp.direct_evidence)}` : ""}
    ${(imp.assumptions || []).length ? `<h4>Assumptions</h4>${list(imp.assumptions)}` : ""}
    ${(imp.missing_context || []).length ? `<h4>Missing context</h4>${list(imp.missing_context)}` : ""}
    <p class="faint small">${esc(s.llm?.model?.name || "")} · prompt ${esc(s.llm?.prompt || "")}</p>`, esc(s.llm?.model?.name || ""));
}
function panelImpact() {
  const cc = contractChanges();
  if (!cc.length) return panelHead("Understand impact", "Nothing to assess.");
  const worst = ["BREAKING", "POTENTIALLY_BREAKING", "NON_BREAKING"].find((l) => cc.some((c) => c.label === l)) || cc[0].label;
  const m = cc.find((c) => c.label === worst) || cc[0];
  const removed = cc.length === 1 && mainChange() ? fieldDiff().removed[0] : null;
  const reason = removed ? `Existing clients may rely on the removed <span class="mono">${esc(removed.name)}</span> field; the old version promised it would always be there.`
    : esc(txt((m.impact || {}).what_changed) || (m.description || [])[0] || "");
  const disagree = cc.some((c) => new Set([c.rules.label, c.severity_baseline.label, c.llm_impact?.label].filter(Boolean)).size > 1);
  return `${panelHead("Understand impact", "Who could be affected, according to three independent checks.")}
    ${seen(2, "label") ? `<div class="${fade(2, "label")}">
      <div class="verdict-line"><span class="big ${(LABEL[worst] || [])[1] || ""}">${esc(plainLabel(worst))}</span><span class="faint small">${cc.length > 1 ? `most severe of ${cc.length} changes` : `final label · from ${m.label_source === "llm_impact" ? "AI impact reasoning" : "rules"}`}</span></div>
      <p class="reason">${reason}</p></div>` : ""}
    ${seen(2, "checks") ? `<div class="${fade(2, "checks")}">
      ${cc.length === 1 ? checksTable(m) + aiReasoning(m, "ai0")
        : `<div class="rows">${cc.map((c, i) => disclosure(`imp${i}`, esc((c.description || [])[0]), checksTable(c, String(i)) + aiReasoning(c, `ai${i}`), label(c.label))).join("")}</div>`}
      ${disclosure("be2", "What ran in the backend", backendImpact(), "Workstream 1 · rules, oasdiff, gpt-4.1")}
      ${disagree ? `<p class="hint">The checks disagree on severity. Generating and running tests settles it with observed behavior.</p>` : ""}
    </div>` : ""}`;
}

function panelTests() {
  const ch = runChange();
  if (!ch) {
    if (S.busy) return `${panelHead("Generate tests")}<div class="loading-line"><span class="spin"></span> Running demo/app.py on the backend: retrieving memory, generating and validating tests…</div>`;
    return `${panelHead("Generate tests")}<div class="empty-state">${S.error ? `Backend run failed: ${esc(S.error)}` : `No recorded demo run for <span class="mono">${esc(S.case)}</span>. Choose <b>Live gpt-4.1</b> (backend) to generate tests, or pick <span class="mono">${esc(B().case)}</span>.`}</div><div class="subsec">${ws2ForCase(S.case)}</div>`;
  }
  const tests = ch.verdicts, pv = ch.generation.provenance || {}, by = attemptsOf(ch), hits = ch.agent.memory_hits || [];
  const first = by[1] || [], bad = first.filter((x) => !x.valid).length, repairs = (pv.attempts || 1) - 1;
  const ws2 = S.run.pipeline === "ws2", imp = S.run.impact_input;
  const impText = !imp ? "" : imp.status === "accepted" ? "with Workstream 1's impact reasoning" : imp.status === "rejected" ? "without impact reasoning (Workstream 1's AI output for this pair was rejected by its validator)" : "without impact reasoning (no Workstream 1 finding matched this change)";
  return `${panelHead("Generate tests", "Tests that check the behavior an existing client depends on.")}
    ${ws2 ? `<div class="srcnote"><b>Recorded — WS1 + WS2.</b> Workstream 3 memory and feedback are not included in this recording. gpt-4.1 generated these tests for the benchmark's change record <span class="mono">${esc(ch.change_id)}</span> ${impText}.</div>` : ""}
    ${seen(3, "memory") ? `<div class="note-line ${fade(3, "memory")}">${icon("db")}<span>Reused verified tests from ${plural(hits.length, "similar past change")} (other APIs) as examples.</span></div>` : ""}
    <div class="rows">${tests.map((v, i) => seen(3, `test${i}`) ? disclosure(`t${i}`, esc(shortTitle(v.title, v.request)), `<div class="kv">
        <div class="k">Request</div><div class="mono">${esc(v.request?.method)} ${esc(v.request?.path)} ${esc(Object.entries(v.request?.path_params || {}).map(([k, x]) => `${k}=${JSON.stringify(x)}`).join(" "))}</div>
        <div class="k">Why</div><div class="muted">${esc(v.rationale)}</div>
        <div class="k">Checks</div><div class="mono small">${(v.assertions || []).map((a) => `${esc(a.kind)}${a.pointer ? " " + esc(a.pointer) : ""}${a.value != null ? " = " + esc(JSON.stringify(a.value)) : ""}${a.type ? " : " + esc(a.type) : ""}`).join("<br>")}</div>
        <div class="k">Expected on V2</div><div class="muted">${esc(v.predicted_v2?.explanation)}</div></div>`, `<span class="faint">${esc(CATEGORY[v.category] || v.category)}</span>`) : "").join("")}</div>
    ${seen(3, "repair") ? `<p class="hint ${fade(3, "repair")}">${bad === first.length ? `The first draft of all ${first.length} tests failed validation` : `${bad} of ${first.length} draft tests failed validation`}; the errors were sent back and ${repairs === 1 ? "one repair" : `${repairs} repairs`} fixed them.</p>` : ""}
    ${finished() || cur().stage > 3 ? `<div class="subsec">${disclosure("gen", "How these tests were generated", `${ws2 ? `<p class="faint small">Memory and feedback: not part of this recording (Workstream 2 only).</p>` : hits.length ? `<h4>Memory: similar verified changes</h4>${memHits(ch, memStore(S.run.memory))}` : `<p class="faint small">Memory was off for this run.</p>`}
        <h4>Validation and repair</h4>${attemptsHtml(ch)}
        <h4>LLM calls</h4><div class="table-wrap"><table><thead><tr><th>#</th><th>Model</th><th class="num">Tokens in</th><th class="num">Tokens out</th><th class="num">Latency</th></tr></thead><tbody>
        ${(S.run.calls || []).map((c, i) => `<tr><td>${c.aggregate_of_attempts ? `1–${c.aggregate_of_attempts} <span class="faint small">(summed)</span>` : i + 1}</td><td class="mono small">${esc(c.model)}</td><td class="num">${int(c.input_tokens)}</td><td class="num">${int(c.output_tokens)}</td><td class="num">${c.latency_s != null ? c.latency_s.toFixed(1) + " s" : "–"}</td></tr>`).join("")}</tbody></table></div>`,
        `${plural(S.run.totals.llm_calls, "LLM call")}`)}${ws2ForCase(ch.case_id)}</div>` : ""}`;
}

function panelVerify() {
  const ch = runChange();
  if (!ch) return `${panelHead("Verify the change")}<div class="empty-state">${S.busy ? "Waiting for generated tests…" : "No tests to run."}</div>`;
  const tests = ch.verdicts, breaking = /^BREAKING/.test(S.run.verdict || "");
  const res = (v) => {
    if (v.outcome === "CONFIRMED_REGRESSION") { const f = (v.v2?.assertion_results || []).find((a) => !a.passed); return `Works on V1, fails on V2${f ? ` · ${esc(f.detail)}` : ""}`; }
    if (v.outcome === "COMPATIBLE") return "Same result on V1 and V2";
    return esc(OUTCOME[v.outcome]?.[0] || v.outcome);
  };
  return `${panelHead("Verify the change", "Each test runs against the old (V1) and new (V2) service. A regression works on V1 and fails on V2.")}
    ${seen(4, "verdict") ? `<div class="verdict-card ${breaking ? "bad" : "good"} ${fade(4, "verdict")}"><div><div class="vk">Result for ${esc(opLabel(mainChange()))}</div>
      <div class="vt">${breaking ? "Breaking change confirmed" : "No regression observed"}</div>
      <div class="vs">${breaking ? "The change makes existing behavior fail." : "No generated test found a broken client expectation."}</div></div>
      <div class="vn"><div><b class="r">${nOut(ch, "CONFIRMED_REGRESSION")}</b><span>regressions</span></div><div><b>${nOut(ch, "COMPATIBLE")}</b><span>passed</span></div></div></div>` : ""}
    <div class="rows">${tests.map((v, i) => seen(4, `result${i}`)
      ? disclosure(`r${i}`, `${esc(shortTitle(v.title, v.request))}<span class="sub">${res(v)}</span>`, testDetail(v), outcome(v.outcome))
      : `<div class="disc pending"><div class="disc-h"><span class="chev"></span><span class="dt">${esc(shortTitle(v.title, v.request))}<span class="sub">${cur().stage === 4 && S.steps[S.idx + 1]?.key === `result${i}` ? "running on V1 and V2…" : "queued"}</span></span><span class="dm">${cur().stage === 4 && S.steps[S.idx + 1]?.key === `result${i}` ? '<span class="spin"></span>' : ""}</span></div></div>`).join("")}</div>
    ${finished() ? replayNote() : ""}
    ${finished() && (ch.agent.trace || []).length ? disclosure("trace", "Agent trace", `<div class="table-wrap"><table><thead><tr><th>Step</th><th>Tool</th><th>Result</th><th class="num">Duration</th></tr></thead><tbody>
      ${(ch.agent.trace || []).map((t) => `<tr><td>${t.step}</td><td class="mono small">${esc(t.tool)}</td><td class="small muted">${esc(traceSummary(t))}</td><td class="num">${ms(t.duration_ms)}</td></tr>`).join("")}</tbody></table></div>`, "recorded timings") : ""}`;
}
function replayNote() {
  const rc = S.run.replay_comparison;
  if (rc) return `<p class="hint">Re-executed just now against fresh V1/V2 services: ${rc.per_test.filter((x) => x.same_outcome).length} of ${rc.tests} outcomes and ${rc.per_test.filter((x) => x.same_status).length} of ${rc.tests} status codes match the recording.</p>`;
  const chk = B().replay_check?.cases?.[S.case];
  if (S.runSource !== "recorded" || !chk) return "";
  const r = S.run.condition ? chk.ws3_experiment_replay?.[S.run.condition] : S.run.pipeline === "ws2" ? chk.ws2_replay : chk.ws3_replay?.[S.memory ? "full" : "ws2only"];
  if (!r) return "";
  return `<p class="hint">${r.ok ? "Replay verified" : "Replay differed"}: re-executed offline on ${esc(B().replay_check.checked_at.slice(0, 10))} with no API key; ${r.ok ? "tests, V1/V2 responses and outcomes were identical to this recording." : esc((r.field_differences || []).join("; "))}</p>`;
}
function traceSummary(t) {
  if (t.tool === "retrieve_memory") return `${(t.hits || []).length} hit(s)`;
  if (t.tool === "generate_tests") return `round ${t.round}: ${t.valid}/${t.returned} valid after ${t.attempts} call(s)`;
  if (t.tool === "execute_tests") return (t.outcomes || []).map((o) => (OUTCOME[o] || [o])[0]).join(", ");
  if (t.tool === "store_memory") return `${t.verified_tests_stored} verified test(s) stored`;
  return "";
}

// ------------------------------------------------------------------------------------------------ shared blocks
function memHits(ch, mem) {
  const hits = ch.agent.memory_hits || [];
  if (!hits.length) return `<div class="faint small">No memory hits above the 0.35 threshold.</div>`;
  return `<div>${hits.map((h) => {
    const rec = mem?.hit_records?.[h.change_id], t = rec?.tests?.[0];
    return `<div class="simrow"><div class="row"><span class="mono">${esc(h.change_id.split("#")[0])}</span><span class="tag">${esc(h.change_type || rec?.change_type)}</span>
      <span class="spacer"></span><span class="mono small">similarity ${h.score.toFixed(2)}</span></div>
      <div class="simbar"><i style="width:${(h.score * 100).toFixed(1)}%"></i><span class="thr" style="left:35%" title="threshold 0.35"></span></div>
      ${t ? `<div class="small muted" style="margin-top:6px">Verified test: ${esc(t.title)}</div>` : ""}</div>`;
  }).join("")}<p class="small faint" style="margin-top:8px">Similarity (0–1) combines change type, direction, location, HTTP method and text; the tick marks the 0.35 threshold. Changes from the same API pair are never retrieved.</p></div>`;
}
function attemptsHtml(ch) {
  const by = attemptsOf(ch);
  return `<div class="attempts">${Object.keys(by).map(Number).sort((a, b) => a - b).map((a) => {
    const xs = by[a], ok = xs.filter((x) => x.valid).length;
    return `<div class="attempt"><h4><span>${a === 1 ? "First draft" : `Repair ${a - 1}`}</span><span class="faint">${ok}/${xs.length} valid</span></h4>
      ${xs.map((x) => `<div class="attempt-i"><span class="badge ${x.valid ? "b-green" : "b-red"}">${x.valid ? "Valid" : "Rejected"}</span> ${esc(x.title)}
        ${x.path ? `<div class="faint mono small">${esc(x.method)} ${esc(x.path)}</div>` : ""}${x.errors.map((e) => `<div class="e">${esc(e)}</div>`).join("")}</div>`).join("")}</div>`;
  }).join("")}</div>`;
}
function statusLine(r) {
  if (!r) return "–";
  const all = (r.assertion_results || []).every((a) => a.passed);
  return `HTTP ${r.status_code} · ${all ? '<span class="b-green">checks pass</span>' : '<span class="b-red">check failed</span>'}`;
}
function testDetail(v) {
  if (!v) return "";
  const box = (r, name) => r ? `<div class="vbox"><div class="vbox-h">${name}<span class="right">${statusLine(r)}</span></div><pre class="mono">${jsonHtml(r.body)}</pre>
      ${(r.assertion_results || []).map((a) => `<div class="assert ${a.passed ? "pass" : "fail"}"><span class="m">${a.passed ? "✓" : "✗"}</span><span>${esc(a.detail)}</span></div>`).join("")}</div>`
    : `<div class="vbox"><div class="vbox-h">${name}</div><div class="panel-b faint">not executed</div></div>`;
  const rq = v.request || {};
  const pp = Object.entries(rq.path_params || {}).map(([k, x]) => `${k}=${JSON.stringify(x)}`).join(", ");
  return `<div class="td"><div class="mono small faint">${esc(rq.method)} ${esc(rq.path)}${pp ? ` (${esc(pp)})` : ""}</div>
    <div class="vv">${box(v.v1, "V1 · before")}${box(v.v2, "V2 · after")}</div></div>`;
}
function testDetailFull(v) {
  if (!v) return "";
  return `<div class="stack-14"><div class="row wrap"><b>${esc(v.title)}</b>${outcome(v.outcome)}</div>
    <div class="kv"><div class="k">Category</div><div>${esc(v.category)} <span class="faint">· ${esc(CATEGORY[v.category] || "")}</span></div>
      <div class="k">Why this test</div><div class="muted">${esc(v.rationale)}</div>
      <div class="k">Expected on V2</div><div class="muted">${esc(v.predicted_v2?.explanation)}</div>
      <div class="k">Assertions</div><div class="mono small">${(v.assertions || []).map((a) => `${esc(a.kind)}${a.pointer ? " " + esc(a.pointer) : ""}${a.value != null ? " = " + esc(JSON.stringify(a.value)) : ""}${a.type ? " : " + esc(a.type) : ""} <span class="faint">${a.contract ? "contract" : "non-contract"}</span>`).join("<br>")}</div></div>
    ${testDetail(v)}</div>`;
}
const viewRunFor = () => S.run && runChange() ? S.run : B().runs.full;

// ------------------------------------------------------------------------------------------------ inspect pages
const M3 = [["rules_v1", "Rules", "pred_rules", "cat_rules_v1"], ["oasdiff_severity", "oasdiff", "pred_severity", "cat_oasdiff_severity"], ["llm_impact_v3", "AI (gpt-4.1)", "pred_llm", "cat_llm_impact_v3"]];
const okCell = (cat) => (cat === "correct" ? '<span class="ok-t">✓</span>' : `<span class="bad-t" title="${esc(cat)}">✗</span>`);
function viewAnalysis() {
  const sp = W().specs, w = W(), cc = contractChanges(), R = B().results;
  const pc = (R.synthetic_per_case || []).find((r) => r.case === S.case);
  const thisPair = `<div class="sec-h"><h2>This pair</h2><p><span class="mono">${esc(S.case)}</span> · ${esc(sp.v1.info?.title || "")} ${esc(sp.v1.info?.version)} → ${esc(sp.v2.info?.version)} · ${plural(cc.length, "contract change")} · pick another pair below or on the Run page</p></div>
    ${pc ? `<div class="table-wrap" style="max-width:760px"><table><thead><tr><th>Benchmark label</th>${M3.map(([, n]) => `<th>${n}</th>`).join("")}</tr></thead><tbody><tr><td>${label(pc.gold)}${pc.seeded_regression === "True" ? ' <span class="tag">seeded regression</span>' : ""}</td>
      ${M3.map(([, , pk, ck]) => `<td>${pc[pk] ? label(pc[pk]) : '<span class="faint">abstained</span>'} ${okCell(pc[ck])}</td>`).join("")}</tr></tbody></table></div>
      <p class="small faint" style="margin:6px 0 14px">Benchmark labels are provisional (proposed by the benchmark author). ✓ = matches the label.</p>` : ""}
    ${S.open.anspec === undefined ? ((S.open.anspec = true), "") : ""}
    ${disclosure("anspec", "V1 vs V2 specification", specSideBySide(), "highlighted lines differ")}
    ${cc.map((c, i) => disclosure(`anc${i}`, esc((c.description || [])[0]), `<div class="kv"><div class="k">Operation</div><div class="mono">${esc((c.operations || []).join(", "))}</div>
        <div class="k">Change type</div><div class="mono">${esc(c.change_type)} · ${esc(c.direction || "")}</div><div class="k">Final label</div><div>${label(c.label)}</div></div>
        ${checksTable(c, `an${i}`)}${aiReasoning(c, `anai${i}`)}${disclosure(`anev${i}`, "Resolved evidence", `<pre class="code mono">${jsonHtml(c.evidence)}</pre>`)}`, label(c.label))).join("")}
    ${w.changes.filter((x) => x.scope === "metadata").map((x, i) => disclosure(`anm${i}`, esc((x.description || [])[0]), `<p class="faint small">Metadata-only change (${esc(x.rule_id)}): not classified.</p>`, '<span class="tag">metadata</span>')).join("")}
    ${disclosure("anbe1", "What ran in the backend: comparison", backendCompare(), "oasdiff")}
    ${disclosure("anbe2", "What ran in the backend: impact", backendImpact(), "rules, oasdiff, gpt-4.1")}`;
  const rows = R.synthetic_per_case || [];
  const score = (ck) => rows.filter((r) => r[ck] === "correct").length;
  const conf = (m) => R.synthetic_confusion.filter((r) => r.method === m);
  const experiments = `<div class="section"><div class="sec-h"><h2>Change analysis experiments</h2><p>Workstream 1 on the 23-case synthetic benchmark: which method labels each change correctly.</p></div>
    <div style="max-width:640px">${barChart(R.synthetic_primary.filter((r) => M3.some(([m]) => m === r.method)))}</div>
    <div style="margin-top:16px">${metricTable(R.synthetic_primary)}</div>
    <h3 style="margin:22px 0 8px">Per pair</h3>
    <div class="table-wrap"><table class="pick"><thead><tr><th>Pair</th><th>Benchmark label</th>${M3.map(([, n, , ck]) => `<th>${n} <span class="faint small">${score(ck)}/${rows.length}</span></th>`).join("")}</tr></thead><tbody>
      ${rows.map((r) => `<tr class="${r.case === S.case ? "sel" : ""}" data-case-here="${esc(r.case)}" tabindex="0"><td class="mono small">${esc(r.case)}</td><td>${label(r.gold)}</td>
        ${M3.map(([, , pk, ck]) => `<td>${okCell(r[ck])} <span class="small faint">${esc(plainLabel(r[pk] || "abstained"))}</span></td>`).join("")}</tr>`).join("")}</tbody></table></div>
    <p class="small faint" style="margin-top:6px">Click a row to show that pair above.</p>
    <div style="margin-top:12px">${disclosure("anconf", "Confusion matrices and per-class scores", M3.map(([m, n]) => `<h4>${n}</h4><div class="table-wrap"><table><thead><tr><th>Label ↓ / predicted →</th><th class="num">Breaking</th><th class="num">Potentially</th><th class="num">Non-breaking</th><th class="num">Abstain</th></tr></thead><tbody>
      ${conf(m).map((r) => `<tr><td>${label(r.gold)}</td><td class="num">${esc(r.pred_B)}</td><td class="num">${esc(r.pred_PB)}</td><td class="num">${esc(r.pred_NB)}</td><td class="num">${esc(r.pred___ABSTAIN__)}</td></tr>`).join("")}</tbody></table></div>`).join("")
      + `<h4>Per class</h4><div class="table-wrap"><table><thead><tr><th>Method</th><th>Class</th><th class="num">Precision</th><th class="num">Recall</th><th class="num">F1</th><th class="num">n</th></tr></thead><tbody>
      ${(R.synthetic_per_class || []).map((r) => `<tr><td class="mono small">${esc(r.method)}</td><td>${label(r.class)}</td><td class="num">${fmt(r.precision)}</td><td class="num">${fmt(r.recall)}</td><td class="num">${fmt(r.f1)}</td><td class="num">${esc(r.support)}</td></tr>`).join("")}</tbody></table></div>`)}
    ${disclosure("anpilot", "Real APIs: method agreement and change types", `<p class="muted small">${R.dataset.pilot_apis} public APIs, ${R.dataset.pilot_pairs} version pairs, ${int(R.dataset.pilot_contract_changes)} changes. No ground truth, so agreement rather than accuracy.</p>
      <div class="table-wrap"><table><thead><tr><th>Methods</th><th>Sample</th><th class="num">n</th><th class="num">Agreement</th><th class="num">Cohen's κ</th></tr></thead><tbody>
      ${R.pilot_agreement.map((r) => `<tr><td>${esc(r.methods)}</td><td class="faint">${esc(String(r.subset).replace(/_/g, " "))}</td><td class="num">${esc(r.n_both_labeled)}</td><td class="num">${fmt(r.agreement)}</td><td class="num">${fmt(r.cohen_kappa)}</td></tr>`).join("")}</tbody></table></div>
      <h4>Most common change types</h4><div class="table-wrap"><table><thead><tr><th>Change type</th><th class="num">n</th><th class="num">Share</th></tr></thead><tbody>
      ${(R.pilot_change_types || []).slice(0, 10).map((r) => `<tr><td class="mono small">${esc(r.change_type)}</td><td class="num">${int(r.n)}</td><td class="num">${pct(r.share)}</td></tr>`).join("")}</tbody></table></div>`)}
    ${disclosure("anllm", "AI output validation", `<div class="table-wrap"><table><thead><tr><th>Source</th><th class="num">Calls</th><th class="num">Accepted</th><th class="num">Rejected</th><th class="num">Fell back to rules</th></tr></thead><tbody>
      ${R.llm_reliability.map((r) => `<tr><td>${esc(r.source)}</td><td class="num">${esc(r.n_calls)}</td><td class="num">${esc(r.accepted)}</td><td class="num">${esc(r.rejected)}</td><td class="num">${esc(r.fallback_to_rules)}</td></tr>`).join("")}</tbody></table></div>`)}</div></div>`;
  return `<div class="page-h"><h1>Change analysis</h1><p>Workstream 1: compare two OpenAPI versions, then label each change with rules, oasdiff and gpt-4.1 impact reasoning.</p></div>${thisPair}${experiments}`;
}

function viewTests() {
  const run = viewRunFor(), ch = runChange(run), tests = ch.verdicts, cats = ["compatibility", "positive", "boundary", "negative"];
  const list = tests.map((v, i) => [v, i]).filter(([v]) => S.testFilter === "all" || v.category === S.testFilter);
  return `<div class="page-h"><h1>Tests</h1><p>${esc(ch.case_id)} · ${esc(run.label)} · ${esc(ch.generation.provenance?.model)}${run !== S.run ? " · showing the recorded run" : ""}</p></div>
  <div class="grid" style="grid-template-columns:minmax(0,320px) minmax(0,1fr);align-items:start">
    <div><div class="chips" style="margin-bottom:12px"><button class="chip ${S.testFilter === "all" ? "on" : ""}" data-filter="all">All<span class="c">${tests.length}</span></button>
      ${cats.map((k) => `<button class="chip ${S.testFilter === k ? "on" : ""}" data-filter="${k}">${k[0].toUpperCase() + k.slice(1)}<span class="c">${tests.filter((v) => v.category === k).length}</span></button>`).join("")}</div>
      <div class="panel">${list.length ? list.map(([v, i]) => `<button class="list-row ${i === S.selectedTest ? "sel" : ""}" data-test="${i}"><span>${esc(shortTitle(v.title, v.request))}</span>${outcome(v.outcome)}<span class="s">${esc(v.category)}</span></button>`).join("")
        : `<div class="empty-state">No ${esc(S.testFilter)} tests.</div>`}</div></div>
    <div>${testDetailFull(tests[Math.min(S.selectedTest, tests.length - 1)])}</div></div>
  <div class="section"><div class="sec-h"><h2>Validation and repair</h2><p>Every test the model returned, with the validator's verdict.</p></div>${attemptsHtml(ch)}</div>`;
}

function viewMemory() {
  const run = S.run?.memory ? S.run : ws3Run(S.case, "memory_feedback") || B().runs.full, ch = runChange(run), mem = memStore(run.memory);
  return `<div class="page-h"><h1>Memory</h1><p>Verified API changes and tests the agent can reuse. Store ${run.condition ? `of the ${esc(run.condition.replace("_", " + "))} condition, as saved at the end of the 23-pair run (leave-one-pair-out: a pair never retrieves its own records)` : `as saved after the ${esc(ch.case_id)} run`}: ${mem?.n_changes} changes, ${mem?.n_verified_tests} verified tests.</p></div>
  <div class="grid g2" style="align-items:start">
    <div><div class="sec-h"><h2>Retrieved for ${esc(ch.case_id)}</h2></div>${memHits(ch, mem)}</div>
    <div><div class="sec-h"><h2>Execution feedback</h2></div><p class="muted">${ch.agent.feedback_rounds ? `${ch.agent.feedback_rounds} round(s); ${ch.agent.recovered_by_feedback} test(s) recovered.` : "Not triggered: every generated test was correct about V1. Feedback only ever shows V1 behavior, never V2."}</p></div></div>
  <div class="section"><div class="sec-h"><h2>Stored changes</h2></div><div class="table-wrap"><table><thead><tr><th>Change</th><th>Type</th><th>Operation</th><th class="num">Verified tests</th></tr></thead><tbody>
    ${(mem?.changes || []).map((r) => `<tr><td class="mono">${esc(r.change_id.split("#")[0])}${ch.agent.memory_hits.some((h) => h.change_id === r.change_id) ? ' <span class="tag">· retrieved</span>' : ""}${r.source !== "benchmark-reference" ? ' <span class="tag">· added by the agent</span>' : ""}</td>
      <td class="faint">${esc(r.change_type)}</td><td class="mono faint small">${esc(r.method || "")} ${esc(r.path || "")}</td><td class="num">${r.verified_tests}</td></tr>`).join("")}</tbody></table></div></div>`;
}

function viewCompare() {
  const conds = ["baseline", "memory", "feedback", "memory_feedback"], runs = conds.map((c) => ws3Run(S.case, c));
  const pv = B().results.ws3_provenance;
  const pairPart = runs.every(Boolean) ? (() => {
    const chs = runs.map((r) => runChange(r));
    const rows = [["Valid tests", (ch) => nValid(ch)], ["Regressions found", (ch) => nOut(ch, "CONFIRMED_REGRESSION")], ["Tests passed", (ch) => nOut(ch, "COMPATIBLE")],
      ["Inconclusive", (ch) => nOut(ch, "INCONCLUSIVE")], ["Memory hits", (ch, i) => (i % 2 ? ch.agent.memory_hits.length : "off")],
      ["Feedback rounds", (ch, i) => (i >= 2 ? ch.agent.feedback_rounds : "off")], ["Tests recovered by feedback", (ch, i) => (i >= 2 ? ch.agent.recovered_by_feedback : "off")]];
    const order = [0, 1, 2, 3];
    return `<p><span class="mono">${esc(S.case)}</span> in each of the four recorded configurations (${esc(runs[0].calls[0]?.model)}). Pick another pair on the Run page.</p></div>
      <div class="table-wrap" style="max-width:820px"><table><thead><tr><th></th>${order.map((i) => `<th class="num">${conds[i].replace("_", " + ")}</th>`).join("")}</tr></thead><tbody>
      ${rows.map(([k, f]) => `<tr><td>${k}</td>${order.map((i) => `<td class="num">${esc(f(chs[i], i))}</td>`).join("")}</tr>`).join("")}
      <tr><td>Verdict</td>${order.map((i) => `<td class="num">${esc(plainLabel((runs[i].verdict || "").split(":")[0]))}</td>`).join("")}</tr>
      <tr><td>Tokens (in / out)</td>${order.map((i) => `<td class="num">${int(runs[i].totals.input_tokens)} / ${int(runs[i].totals.output_tokens)}</td>`).join("")}</tr></tbody></table></div>
      <p class="muted" style="margin-top:12px;max-width:820px">Memory and feedback are designed to help when the baseline struggles, not necessarily to improve every case.</p>`;
  })() : `<p>No Workstream 3 recording for this pair.</p></div>`;
  return `<div class="page-h"><h1>Comparison</h1>${pairPart}
  <div class="section"><div class="sec-h"><h2>Across all 23 benchmark changes</h2><p>Memory × feedback ablation · ${esc(pv.model || "")}</p></div>${ablationTable()}<p class="small faint" style="margin-top:10px">${ablationNote()}</p></div>`;
}
function ablationTable() {
  const rows = B().results.ws3_ablation, conds = ["baseline", "feedback", "memory", "memory_feedback"];
  const keep = ["detection recall", "detection precision", "detection F1", "false-positive rate", "coverage", "llm_calls"];
  const pick = rows.filter((r) => keep.some((k) => String(r.metric).toLowerCase().startsWith(k.toLowerCase())));
  return `<div class="table-wrap"><table><thead><tr><th>Metric</th>${conds.map((c) => `<th class="num">${c.replace("_", " + ")}</th>`).join("")}</tr></thead><tbody>
    ${pick.map((r) => { const vals = conds.map((c) => r[c]); const best = Math.max(...vals.filter((x) => typeof x === "number"));
      return `<tr><td>${esc(String(r.metric).replace("llm_calls", "LLM calls"))}</td>${vals.map((v) => `<td class="num ${v === best && !/false|calls/i.test(r.metric) ? "best" : ""}">${typeof v === "number" ? (/calls/i.test(r.metric) ? int(v) : v.toFixed(3)) : esc(v)}</td>`).join("")}</tr>`; }).join("")}</tbody></table></div>`;
}
const ablationNote = () => { const p = B().results.ws3_provenance; return `Source: ${esc(p.source_path)} (commit ${esc(p.source_commit)}, merged in ${esc(p.merged_in)}). 16 seeded regressions, 7 non-regressions. Memory is leave-one-pair-out; feedback shows the model only V1 behavior.`; };

// Workstream 2 experiment (results/test_generation on main): same model and prompt, different context per condition
const WS2_NAMES = {
  reference: ["Hand-written tests", "benchmark reference tests, no LLM"],
  "gpt41-minimal": ["Change only", "the change record, no spec"],
  "gpt41-spec": ["Change + spec", "plus the affected part of the V1/V2 specs"],
  "gpt41-spec_fewshot": ["+ worked example", "change + spec + one few-shot example"],
  "gpt41-spec_impact": ["+ impact analysis", "change + spec + Workstream 1's impact reasoning"],
  "gpt41-spec_norepair": ["No repair", "change + spec, invalid drafts are not sent back"],
};
const ws2 = () => B().results.ws2_experiment;
const ws2Name = (id) => (WS2_NAMES[id] || [id])[0];
const pct = (x) => (typeof x === "number" ? Math.round(x * 100) + "%" : "–");
function ws2Table() {
  const cs = ws2().conditions, llm = cs.filter((c) => !c.is_reference);
  const best = (f) => { const v = llm.map((c) => f(c.metrics)); return new Set(v).size > 1 ? Math.max(...v) : NaN; };
  const cols = [["Caught", (m) => m.regression_detection.recall, (m) => `${m.regression_detection.tp}/${m.regression_detection.tp + m.regression_detection.fn}`],
    ["False alarms", (m) => -m.regression_detection.fp, (m) => String(m.regression_detection.fp)],
    ["Valid first try", (m) => m.validity.first_attempt_valid_rate ?? -1, (m) => pct(m.validity.first_attempt_valid_rate)],
    ["Inconclusive", (m) => -m.validity.inconclusive_rate, (m) => pct(m.validity.inconclusive_rate)]];
  return `<div class="table-wrap"><table class="pick"><thead><tr><th>Condition</th>${cols.map((c) => `<th class="num">${c[0]}</th>`).join("")}<th class="num">Tests</th><th class="num">Tokens</th></tr></thead><tbody>
    ${cs.map((c) => { const m = c.metrics;
      return `<tr class="${c.id === S.ws2Cond ? "sel" : ""} ${c.is_reference ? "ref" : ""}" data-ws2="${esc(c.id)}" tabindex="0"><td><b>${esc(ws2Name(c.id))}</b><div class="faint small">${esc(WS2_NAMES[c.id]?.[1] || "")}</div></td>
        ${cols.map(([, f, show]) => `<td class="num ${!c.is_reference && f(m) === best(f) ? "best" : ""}">${show(m)}</td>`).join("")}
        <td class="num">${m.validity.tests_generated}</td><td class="num">${c.is_reference ? "–" : int(m.cost.input_tokens + m.cost.output_tokens)}</td></tr>`; }).join("")}</tbody></table></div>`;
}
function ws2Detail() {
  const c = ws2().conditions.find((x) => x.id === S.ws2Cond) || ws2().conditions[0], seeded = c.per_change.filter((x) => x.seeded);
  return `<div class="ws2-detail"><h4>${esc(ws2Name(c.id))}: the ${seeded.length} seeded regressions</h4>
    <div class="chips">${seeded.map((x) => `<a class="chip ${x.detected ? "ok" : "miss"}" href="#/?case=${encodeURIComponent(x.case_id)}" data-case-link="${esc(x.case_id)}" title="${esc(x.outcomes)}">${x.detected ? "✓" : "✗"} ${esc(x.case_id)}</a>`).join("")}</div>
    <p class="small faint">✓ caught (a test passed on V1 and failed on V2) · ✗ missed. Select a pair to open it on the Run page. Run ${esc(c.run_id)}${c.prompt ? `, prompt ${esc(c.prompt)}` : ""}.</p></div>`;
}
function ws2Section() {
  if (!ws2()?.conditions?.length) return "";
  const p = ws2().provenance;
  return `<div class="section" id="ws2"><div class="sec-h"><h2>Test generation: what context helps?</h2><p>gpt-4.1, 23 changes, 16 seeded regressions. Select a condition to see which regressions it caught.</p></div>
    ${ws2Table()}${ws2Detail()}
    <p class="small faint" style="margin-top:10px">Source: results/test_generation/ on ${esc(p.source_branch)} at ${esc(p.source_commit)} (results added in ${esc(p.results_commit)}). One run per condition at temperature 0; with 16 regressions, one pair is 6 points of recall, so differences between conditions are small and untested for significance. No condition raised a false alarm.</p></div>`;
}
const OUT_WORDS = { CONFIRMED_REGRESSION: "regression", COMPATIBLE: "compatible", INCONCLUSIVE: "inconclusive", BEHAVIOR_CHANGED: "behavior changed", INVALID_TEST: "invalid", EXECUTION_ERROR: "error" };
const outcomeSummary = (s) => String(s || "").split(";").filter(Boolean).map((p) => { const [k, n] = p.split("="); return `${n} ${OUT_WORDS[k] || k}`; }).join(" · ");
function wsLine(caseId) {
  const cs = (ws2()?.conditions || []).filter((c) => !c.is_reference), x = cs.map((c) => c.per_change.find((r) => r.case_id === caseId)).filter(Boolean);
  if (!x.length) return "";
  return ` <button class="linkbtn" data-view="3">Test-generation experiment: ${x[0].seeded ? `caught in ${x.filter((r) => r.detected).length} of ${x.length} conditions` : "not a regression"} →</button>`;
}
function ws2ForCase(caseId) {
  const rows = (ws2()?.conditions || []).map((c) => [c, c.per_change.find((x) => x.case_id === caseId)]).filter(([, x]) => x);
  if (!rows.length) return "";
  const seeded = rows[0][1].seeded, caught = rows.filter(([c, x]) => !c.is_reference && x.detected).length, nllm = rows.filter(([c]) => !c.is_reference).length;
  return disclosure("ws2case", "This pair in the test-generation experiment", `<div class="table-wrap"><table><thead><tr><th>Condition</th><th>Result</th><th class="num">Tests</th><th>Outcomes</th></tr></thead><tbody>
    ${rows.map(([c, x]) => `<tr><td>${esc(ws2Name(c.id))}</td><td>${seeded ? (x.detected ? `<span class="ok-t">caught</span>` : `<span class="bad-t">missed</span>`) : (x.detected ? `<span class="bad-t">false alarm</span>` : "no alarm (correct)")}</td><td class="num">${x.n_tests}</td><td class="small muted">${esc(outcomeSummary(x.outcomes))}</td></tr>`).join("")}</tbody></table></div>
    <p class="small faint">Recorded gpt-4.1 runs from Workstream 2 (results/test_generation on main), separate from this demo's run.</p>`,
    seeded ? `caught by ${caught} of ${nllm} AI conditions` : "not a regression");
}

function barChart(rows) {
  const W2 = 600, H = 220, L = 34, Bt = 34, T = 10, gw = (W2 - L - 10) / rows.length, colors = ["#8b9bff", "#5b6170"];
  const y = (v) => T + (H - T - Bt) * (1 - v);
  let g = "";
  for (let t = 0; t <= 1.0001; t += 0.25) g += `<line class="grid" x1="${L}" x2="${W2 - 10}" y1="${y(t)}" y2="${y(t)}"/><text x="${L - 6}" y="${y(t) + 4}" text-anchor="end">${t.toFixed(2)}</text>`;
  rows.forEach((r, i) => {
    const x0 = L + i * gw + gw * 0.22, bw = (gw * 0.56) / 2;
    [["accuracy", "accuracy_ci95"], ["macro_f1", "macro_f1_ci95"]].forEach(([k, ck], j) => {
      const v = r[k], ci = parseCI(r[ck]), x = x0 + j * bw, cx = x + bw / 2;
      g += `<rect x="${x + 3}" y="${y(v)}" width="${bw - 6}" height="${y(0) - y(v)}" rx="2" fill="${colors[j]}"><title>${r.method} ${k} ${v} CI ${r[ck]}</title></rect>`;
      if (ci) g += `<line x1="${cx}" x2="${cx}" y1="${y(ci[1])}" y2="${y(ci[0])}" stroke="#a1a3ab"/><line x1="${cx - 3}" x2="${cx + 3}" y1="${y(ci[1])}" y2="${y(ci[1])}" stroke="#a1a3ab"/><line x1="${cx - 3}" x2="${cx + 3}" y1="${y(ci[0])}" y2="${y(ci[0])}" stroke="#a1a3ab"/>`;
    });
    g += `<text x="${L + i * gw + gw / 2}" y="${H - Bt + 18}" text-anchor="middle">${esc(String(r.method).replace(/_/g, " "))}</text>`;
  });
  return `<svg class="chart" viewBox="0 0 ${W2} ${H}" role="img" aria-label="Accuracy and macro-F1 with 95% confidence intervals">${g}</svg>
    <div class="legend"><span><i style="background:${colors[0]}"></i>Accuracy</span><span><i style="background:${colors[1]}"></i>Macro-F1</span><span>whiskers: 95% bootstrap CI</span></div>`;
}
function metricTable(rows) {
  const best = (k) => Math.max(...rows.map((r) => r[k]));
  return `<div class="table-wrap"><table><thead><tr><th>Method</th><th class="num">Coverage</th><th class="num">Accuracy</th><th>95% CI</th><th class="num">Macro-F1</th><th>95% CI</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td class="mono small">${esc(r.method)}</td><td class="num">${fmt(r.coverage)}</td><td class="num ${r.accuracy === best("accuracy") ? "best" : ""}">${fmt(r.accuracy)}</td><td class="faint mono small">${esc(r.accuracy_ci95)}</td>
      <td class="num ${r.macro_f1 === best("macro_f1") ? "best" : ""}">${fmt(r.macro_f1)}</td><td class="faint mono small">${esc(r.macro_f1_ci95)}</td></tr>`).join("")}</tbody></table></div>`;
}
function viewResults() {
  const R = B().results, d = R.dataset;
  const prim = R.synthetic_primary.filter((r) => ["rules_v1", "oasdiff_severity", "llm_impact_v3"].includes(r.method));
  const ag = R.pilot_agreement.filter((r) => r.subset === "all_210" || r.subset === "representative_150");
  const rl = R.synthetic_mcnemar.find((x) => x.method_a === "rules_v1" && x.method_b === "llm_impact_v3");
  return `<div class="page-h"><h1>Evaluation</h1><p>${d.pilot_apis} public APIs, ${d.pilot_pairs} real version pairs and ${int(d.pilot_contract_changes)} real changes; ${d.synthetic_cases} synthetic benchmark cases. Human annotation was intentionally omitted.</p></div>
  <div class="sec-h"><h2>Synthetic benchmark</h2><p>23 cases, end to end. Labels are provisional (proposed by the benchmark author, not independently annotated).</p></div>
  <div style="display:flex;flex-direction:column;gap:24px"><div style="max-width:640px">${barChart(prim)}</div>
    <div>${metricTable(R.synthetic_primary)}<p class="small faint" style="margin-top:10px">No pairwise difference is significant at α = 0.05 (exact McNemar${rl ? `; rules vs LLM p = ${fmt(+rl.exact_mcnemar_p)}` : ""}).</p></div></div>
  <div style="margin-top:12px">${disclosure("r1", "Corrected per-record evaluation and McNemar tests", `<h4>Per-record evaluation on corrected records (02b4beb)</h4>${metricTable(R.synthetic_secondary)}
    <h4>Exact McNemar</h4><div class="table-wrap"><table><thead><tr><th>A vs B</th><th class="num">A right, B wrong</th><th class="num">A wrong, B right</th><th class="num">p</th></tr></thead><tbody>
    ${R.synthetic_mcnemar.map((r) => `<tr><td class="mono small">${esc(r.method_a)} vs ${esc(r.method_b)}</td><td class="num">${esc(r.a_right_b_wrong)}</td><td class="num">${esc(r.a_wrong_b_right)}</td><td class="num">${fmt(+r.exact_mcnemar_p)}</td></tr>`).join("")}</tbody></table></div>`)}</div>
  <div class="section"><div class="sec-h"><h2>Real API pilot</h2><p>No ground truth: agreement between methods, not accuracy.</p></div>
    <div class="table-wrap"><table><thead><tr><th>Methods</th><th>Sample</th><th class="num">n</th><th class="num">Agreement</th><th class="num">Weighted</th><th class="num">Cohen's κ</th></tr></thead><tbody>
    ${ag.map((r) => `<tr><td>${esc(r.methods)}</td><td class="faint">${esc(String(r.subset).replace("_", " "))}</td><td class="num">${esc(r.n_both_labeled)}</td><td class="num">${fmt(r.agreement)}</td><td class="num">${r.weighted_agreement === "" ? "–" : fmt(r.weighted_agreement)}</td><td class="num">${fmt(r.cohen_kappa)}</td></tr>`).join("")}</tbody></table></div>
    <div style="margin-top:12px">${disclosure("r2", "Rules vs oasdiff on all changes, LLM validator outcomes", `<div class="table-wrap"><table><thead><tr><th>Rules ↓ / severity →</th><th class="num">B</th><th class="num">PB</th><th class="num">NB</th></tr></thead><tbody>
      ${R.pilot_rules_vs_severity.map((r) => `<tr><td class="mono">${esc(r.rules)}</td><td class="num">${int(+r.severity_B)}</td><td class="num">${int(+r.severity_PB)}</td><td class="num">${int(+r.severity_NB)}</td></tr>`).join("")}</tbody></table></div>
      <div class="table-wrap" style="margin-top:14px"><table><thead><tr><th>LLM calls</th><th class="num">Calls</th><th class="num">Accepted</th><th class="num">Rejected</th></tr></thead><tbody>
      ${R.llm_reliability.map((r) => `<tr><td>${esc(r.source)}</td><td class="num">${esc(r.n_calls)}</td><td class="num">${esc(r.accepted)}</td><td class="num">${esc(r.rejected)}</td></tr>`).join("")}</tbody></table></div>
      <p class="small faint">Weighted agreement: Hájek estimate over all changes using the representative sample's design weights.</p>`)}</div></div>
  ${ws2Section()}
  <div class="section"><div class="sec-h"><h2>Memory × feedback ablation</h2><p>gpt-4.1, 23 changes</p></div>${ablationTable()}<p class="small faint" style="margin-top:10px">${ablationNote()}</p></div>
  <div class="section"><div class="sec-h"><h2>Limitations</h2></div><ul class="muted" style="display:flex;flex-direction:column;gap:6px">
    <li>No human annotation: synthetic labels are provisional and real-API results are descriptive only.</li>
    <li>23 synthetic cases: confidence intervals are wide and no pairwise difference is significant.</li>
    <li>Tests run only against the benchmark's mock services, not against the real APIs.</li>
    <li>The ablation used a local Qwen2.5-14B model once at temperature 0; this demo uses gpt-4.1.</li>
    <li>The test-generation experiment uses prompt v2 (path kept as a template); the demo agent and the ablation use v1.</li>
    <li>LLM outputs vary between runs; one sample per record.</li></ul></div>`;
}
function replayTable() {
  const rc = B().replay_check, cases = Object.keys(B().ws1_cases);
  const yes = (b) => (b ? '<span class="ok-t">yes</span>' : '<span class="faint">no</span>');
  return `<div class="section"><div class="sec-h"><h2>Recordings and replay</h2><p>${rc ? `Offline replay checked ${esc(rc.checked_at)} (API keys removed)` : "Replay not yet checked: run demo_ui/verify_replays.py"}</p></div>
    <div class="table-wrap"><table><thead><tr><th>Pair</th><th>WS1 + WS2 recording</th><th>Full WS3 recording</th><th>Replay tested</th></tr></thead><tbody>
    ${cases.map((c) => { const x = rc?.cases?.[c] || {}, w3 = x.ws3_replay;
      return `<tr><td class="mono small">${esc(c)}</td><td>${yes(hasWs2(c))}</td><td>${yes(isRecorded(c))}</td><td class="small">${x.ws2_replay ? (x.ws2_replay.ok ? '<span class="ok-t">WS2 identical</span>' : '<span class="bad-t">WS2 differs</span>') : "–"}${w3 ? ` · ${Object.values(w3).every((r) => r.ok) ? '<span class="ok-t">WS3 identical</span>' : '<span class="bad-t">WS3 differs</span>'}` : ""}</td></tr>`; }).join("")}</tbody></table></div></div>`;
}
function viewSettings() {
  const st = S.backend, src = B().meta.sources;
  return `<div class="page-h"><h1>Settings</h1></div>
  <div class="grid g2" style="align-items:start">
    <div><div class="sec-h"><h2>Backend</h2></div>
      ${st ? `<div class="kv"><div class="k">Checkout</div><div class="mono small">${esc(st.checkout)}</div>
        ${Object.entries(st.modes).map(([k, v]) => `<div class="k">${k}</div><div>${v ? '<span class="badge b-green">available</span>' : `<span class="badge">unavailable</span><div class="small faint">${esc(st.reasons[k] || "")}</div>`}</div>`).join("")}</div>`
        : `<p class="muted">No server reachable. Recorded data works; backend runs need <span class="mono">python demo_ui/server.py</span>.</p>`}
      <button class="btn" data-act="refresh-status" style="margin-top:14px">Re-check backend</button></div>
    <div><div class="sec-h"><h2>Playback</h2></div><div class="kv">
      <div class="k">Pace</div><div class="chips">${[0.75, 1, 1.5].map((v) => `<button class="chip ${S.speed === v ? "on" : ""}" data-speed="${v}">${v === 0.75 ? "Slower" : v === 1 ? "Normal" : "Faster"}</button>`).join("")}</div></div>
      <p class="small faint" style="margin-top:14px">Recorded runs replay at presentation pace: about 3 s per result and 4.5 s for the verdict at Normal. Turn on <b>Step through</b> on the Run page to advance manually with → or Next.</p></div></div>
  ${replayTable()}
  <div style="margin-top:24px">${disclosure("src", "Data sources", `<p class="small faint">Bundle generated ${esc(B().meta.generated_at)}. Cost estimates apply ${esc(JSON.stringify(B().meta.price_assumption_usd_per_token))} USD per token to recorded token counts.</p>
    <div class="table-wrap"><table><thead><tr><th>Source file</th><th>sha256</th></tr></thead><tbody>
    ${Object.entries(src).map(([k, v]) => `<tr><td class="mono small" style="word-break:break-all">${esc(k)}</td><td class="mono small faint">${esc(v.slice(0, 16))}</td></tr>`).join("")}</tbody></table></div>`, `${Object.keys(src).length} files`)}</div>`;
}

// ------------------------------------------------------------------------------------------------ events
function onClick(e) {
  const t = e.target.closest("[data-act],[data-view],[data-open],[data-test],[data-filter],[data-spec],[data-speed],[data-ws2],[data-case-link],[data-case-here]");
  if (!t || t.disabled) return;
  const d = t.dataset;
  if (d.act === "run") return startRun();
  if (d.act === "toggle") return togglePlay();
  if (d.act === "next") return advance();
  if (d.act === "back") return back();
  if (d.act === "skip") return skipToEnd();
  if (d.act === "refresh-status") return checkBackend().then(render);
  if (d.view !== undefined) { S.view = +d.view; S.follow = S.view === Math.min(cur().stage, 4); return refresh(); }
  if (d.open) { S.open[d.open] = !S.open[d.open]; return route().path === "" ? refresh() : render(); }
  if (d.test !== undefined) { S.selectedTest = +d.test; return render(); }
  if (d.filter) { S.testFilter = d.filter; return render(); }
  if (d.spec) { S.specTab = d.spec; return route().path === "" ? refresh() : render(); }
  if (d.ws2) { S.ws2Cond = d.ws2; return render(); }
  if (d.caseHere) { S.case = d.caseHere; S.src = defaultSrc(); resetRun(null, "recorded"); S.error = null; render(); return window.scrollTo(0, 0); }
  if (d.caseLink) { e.preventDefault(); S.case = d.caseLink; S.src = defaultSrc(); resetRun(null, "recorded"); S.error = null; location.hash = "#/"; return render(); }
  if (d.speed) { S.speed = +d.speed; store.set("sentinel.speed", S.speed); return render(); }
}
function onChange(e) {
  if (e.target.id === "case") { S.case = e.target.value; S.src = defaultSrc(); resetRun(null, "recorded"); S.error = null; return render(); }
  if (e.target.id === "opt-step") { S.stepMode = e.target.checked; store.set("sentinel.step", S.stepMode ? "1" : "0"); return; }
  if (e.target.id === "opt-mem") { S.memory = e.target.checked; if (pairedToggles()) { S.feedback = S.memory; const f = $("#opt-fb"); if (f) f.checked = S.memory; } }
  if (e.target.id === "opt-fb") { S.feedback = e.target.checked; }
  if (e.target.id === "src") { S.src = e.target.value; const tb = $("#runbar"); if (tb) tb.innerHTML = runbarInner(); updateChrome(); }
}

async function checkBackend() { try { S.backend = await fetchJSON("/api/status"); } catch (e) { S.backend = null; } }

async function init() {
  $("#menu-btn").innerHTML = icon("menu");
  $("#menu-btn").onclick = () => $("#sidebar").classList.toggle("open");
  $("#nav").addEventListener("click", () => $("#sidebar").classList.remove("open"));
  $("#view").addEventListener("click", onClick);
  $("#view").addEventListener("change", onChange);
  $("#top-run").onclick = () => { location.hash = "#/"; setTimeout(startRun, 0); };
  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.dataset?.ws2) { S.ws2Cond = e.target.dataset.ws2; render(); return $(`[data-ws2="${S.ws2Cond}"]`)?.focus(); }
    if (!S.bundle || route().path !== "" || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.target.closest && e.target.closest("input,textarea,select")) return;
    if (e.key === "ArrowRight") { e.preventDefault(); S.started ? advance() : startRun(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); back(); }
    else if (e.key === " " && !(e.target.closest && e.target.closest("button"))) { e.preventDefault(); togglePlay(); }
  });
  await checkBackend();
  try { S.bundle = await fetchJSON(S.backend ? "/api/bundle" : "data/bundle.json"); }
  catch (e) {
    $("#view").innerHTML = `<div class="empty-state" style="padding:100px 20px"><p style="color:var(--text)">Could not load the demo data.</p><p>${esc(e.message)}</p>
      <p style="margin-top:10px">Start the local server: <span class="mono">python demo_ui/server.py</span>, then open <span class="mono">http://127.0.0.1:8765</span>.</p></div>`;
    return;
  }
  $("#gh-link").href = S.bundle.meta.repo_url;
  const q = new URLSearchParams(location.search);
  S.case = q.get("case") && S.bundle.ws1_cases?.[q.get("case")] ? q.get("case") : S.bundle.case;
  if (!S.bundle.ws1_cases) S.bundle.ws1_cases = { [S.bundle.case]: S.bundle.ws1 };
  S.src = q.get("src") || defaultSrc();
  if (!isRecorded() && S.src === "rec-ws3") S.src = defaultSrc();
  resetRun(S.src === "rec-ws2" ? S.bundle.ws2_runs?.[S.case] || null : S.src === "rec-ws3" ? S.bundle.runs.full : ws3Run() || S.bundle.ws2_runs?.[S.case] || null, "recorded");
  if (q.get("step") === "1") S.stepMode = true;
  window.addEventListener("hashchange", () => { render(); $("#view").focus({ preventScroll: true }); window.scrollTo(0, 0); });
  render();
  if (q.get("done") === "1") skipToEnd();
  if (q.get("at")) { S.started = true; S.idx = Math.min(S.steps.length - 1, +q.get("at")); S.view = Math.min(cur().stage, 4) || 1; refresh(); }
  if (q.get("view")) { S.view = +q.get("view"); refresh(); }
  (q.get("open") || "").split(",").filter(Boolean).forEach((k) => (S.open[k] = true)); if (q.get("open")) refresh();
  if (q.get("autoplay") === "1") startRun();
}

if (typeof document !== "undefined") init();
if (typeof module !== "undefined") module.exports = { buildSteps, diffJsonHtml, jsonHtml, parseCI, PACE, S };
