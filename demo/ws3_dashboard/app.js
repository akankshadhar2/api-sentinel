/* "Memory & feedback" page of the demo UI (mounted by demo_ui/static/app.js). Every value shown is read from data.js,
   which build.py derives from the committed run directories in results/agent/. Nothing is computed from model calls
   in the browser. */
(function () {
  "use strict";
  const D = window.WS3_DATA;
  const API = "/api/mf";
  const CONDS = D.conditions;
  const LABEL = { baseline: "Baseline", feedback: "Feedback", memory: "Memory", memory_feedback: "Memory + feedback" };
  const DESC = {
    baseline: "The test generator alone, unchanged",
    feedback: "One round of V1-only execution feedback",
    memory: "Verified tests of similar changes as examples",
    memory_feedback: "Both mechanisms",
  };
  const COLOR = { baseline: "var(--series-1)", feedback: "var(--series-2)", memory: "var(--series-3)", memory_feedback: "var(--series-4)" };
  const state = { server: null, exp: D.experiments[0].id, tab: "overview", change: null, cond: "memory_feedback", filter: "all" };

  const $ = (sel, el = document) => el.querySelector(sel);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const f3 = (x) => (x == null ? "–" : Number(x).toFixed(3));
  const pct = (x) => (x == null ? "–" : `${Math.round(x * 1000) / 10}%`);
  const exp = () => D.experiments.find((e) => e.id === state.exp);
  const short = (id) => id.replace(/#c\d+$/, "");

  /* ---------- tooltip ---------- */
  const tip = $("#mf-tooltip") || document.body.appendChild(Object.assign(document.createElement("div"), { id: "mf-tooltip", className: "mf-tooltip", hidden: true }));
  tip.setAttribute("role", "status");
  function showTip(evt, html) {
    tip.innerHTML = html;
    tip.hidden = false;
    const pad = 14, w = tip.offsetWidth, h = tip.offsetHeight;
    let x = evt.clientX + pad, y = evt.clientY + pad;
    if (x + w > innerWidth - 8) x = evt.clientX - w - pad;
    if (y + h > innerHeight - 8) y = evt.clientY - h - pad;
    tip.style.left = `${x}px`;
    tip.style.top = `${y}px`;
  }
  const hideTip = () => { tip.hidden = true; };
  function bindTips(root) {
    root.querySelectorAll("[data-tip]").forEach((el) => {
      el.addEventListener("mousemove", (e) => showTip(e, el.getAttribute("data-tip")));
      el.addEventListener("mouseleave", hideTip);
      el.addEventListener("focus", () => {
        const r = el.getBoundingClientRect();
        showTip({ clientX: r.right, clientY: r.top }, el.getAttribute("data-tip"));
      });
      el.addEventListener("blur", hideTip);
    });
  }

  /* ---------- shared pieces ---------- */
  function legend() {
    return `<div class="legend" aria-hidden="true">${CONDS.map((c) =>
      `<span><i class="swatch" style="background:${COLOR[c]}"></i>${LABEL[c]}</span>`).join("")}</div>`;
  }
  function verdictChip(c, cond) {
    const r = c.conditions[cond];
    if (c.regression) {
      return r.detected
        ? `<span class="chip detected"><span class="ico">✓</span>Detected</span>`
        : `<span class="chip missed"><span class="ico">✕</span>Missed</span>`;
    }
    return r.detected
      ? `<span class="chip false-alarm"><span class="ico">!</span>False alarm</span>`
      : `<span class="chip quiet"><span class="ico">✓</span>No alarm</span>`;
  }
  function outcomeColor(o) {
    return o === "CONFIRMED_REGRESSION" ? "var(--critical)" : o === "COMPATIBLE" ? "var(--good-ink)"
      : o === "BEHAVIOR_CHANGED" ? "var(--series-4)" : "var(--text-secondary)";
  }

  /* ---------- grouped bar chart (recall, precision, F1) ---------- */
  function groupedBars(e) {
    const metrics = [["recall", "Recall"], ["precision", "Precision"], ["f1", "F1"]];
    const W = 640, H = 300, m = { t: 22, r: 8, b: 34, l: 40 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const gw = iw / metrics.length, bw = 26, gap = 2;
    const y = (v) => m.t + ih - v * ih;
    let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Recall, precision and F1 for each configuration, ${esc(e.model)}">`;
    for (let v = 0; v <= 1.0001; v += 0.25) {
      s += `<line x1="${m.l}" x2="${W - m.r}" y1="${y(v)}" y2="${y(v)}" stroke="var(--grid)"/>`;
      s += `<text x="${m.l - 8}" y="${y(v) + 4}" text-anchor="end">${v.toFixed(2)}</text>`;
    }
    s += `<line x1="${m.l}" x2="${W - m.r}" y1="${y(0)}" y2="${y(0)}" stroke="var(--axis)"/>`;
    metrics.forEach(([key, name], gi) => {
      const total = CONDS.length * bw + (CONDS.length - 1) * gap;
      const x0 = m.l + gi * gw + (gw - total) / 2;
      CONDS.forEach((c, ci) => {
        const v = e.conditions[c][key], x = x0 + ci * (bw + gap), top = y(v), h = y(0) - top;
        const r = Math.min(4, h);
        const path = `M${x},${y(0)} V${top + r} Q${x},${top} ${x + r},${top} H${x + bw - r} Q${x + bw},${top} ${x + bw},${top + r} V${y(0)} Z`;
        const t = `<div class="t">${LABEL[c]}</div>${name}: <b>${f3(v)}</b>`;
        s += `<path d="${path}" fill="${COLOR[c]}"/>`;
        s += `<rect x="${x - 1}" y="${m.t}" width="${bw + 2}" height="${ih}" fill="transparent" tabindex="0" data-tip="${esc(t)}" aria-label="${LABEL[c]} ${name} ${f3(v)}"/>`;
        if (c === "memory_feedback" || c === "baseline") s += `<text class="val" x="${x + bw / 2}" y="${top - 6}" text-anchor="middle">${f3(v)}</text>`;
      });
      s += `<text x="${m.l + gi * gw + gw / 2}" y="${H - 10}" text-anchor="middle" style="fill:var(--text-primary);font-size:13px">${name}</text>`;
    });
    return s + "</svg>";
  }

  /* ---------- detections dot strip (of 16) ---------- */
  function detectionStrip(e) {
    const W = 640, rowH = 34, m = { l: 150, r: 40, t: 10 };
    const H = m.t + CONDS.length * rowH + 26;
    const x = (v) => m.l + (v / 16) * (W - m.l - m.r);
    let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Seeded regressions detected out of 16 per configuration">`;
    for (let v = 0; v <= 16; v += 4) {
      s += `<line x1="${x(v)}" x2="${x(v)}" y1="${m.t}" y2="${H - 22}" stroke="var(--grid)"/>`;
      s += `<text x="${x(v)}" y="${H - 6}" text-anchor="middle">${v}</text>`;
    }
    CONDS.forEach((c, i) => {
      const cy = m.t + i * rowH + rowH / 2, v = e.conditions[c].tp;
      s += `<text x="${m.l - 12}" y="${cy + 4}" text-anchor="end" style="fill:var(--text-primary)">${LABEL[c]}</text>`;
      s += `<line x1="${x(0)}" x2="${x(v)}" y1="${cy}" y2="${cy}" stroke="${COLOR[c]}" stroke-width="2"/>`;
      s += `<circle cx="${x(v)}" cy="${cy}" r="6" fill="${COLOR[c]}" stroke="var(--surface-1)" stroke-width="2"/>`;
      s += `<text class="val" x="${x(v) + 12}" y="${cy + 4}">${v}</text>`;
      s += `<rect x="${m.l}" y="${cy - rowH / 2}" width="${W - m.l - m.r}" height="${rowH}" fill="transparent" tabindex="0" data-tip="${esc(`<div class="t">${LABEL[c]}</div>${v} of 16 regressions detected<br>${e.conditions[c].fp} false alarm(s) of 7`)}"/>`;
    });
    return s + "</svg>";
  }

  /* ---------- overview ---------- */
  function renderOverview() {
    const e = exp(), b = e.conditions.baseline, mf = e.conditions.memory_feedback;
    const tile = (label, from, to, delta, neutral) => `<div class="card tile"><div class="label">${label}</div>
      <div class="value"><span class="from">${from} → </span>${to}</div><div class="delta${neutral ? " neutral" : ""}">${delta}</div></div>`;
    const sign = (d, dp = 3) => `${d >= 0 ? "+" : "−"}${Math.abs(d).toFixed(dp)}`;
    const rows = [
      ["Regressions detected (of 16)", "tp", (v) => v, "max"],
      ["Recall", "recall", f3, "max"], ["Precision", "precision", f3, "max"], ["F1", "f1", f3, "max"],
      ["False-positive rate (of 7)", "fpr", f3, "min"], ["First-answer validity", "first_valid", f3, "max"],
      ["Final-suite validity", "final_valid", f3, "max"], ["Inconclusive rate", "inconclusive", f3, "min"],
      ["Coverage", "coverage", f3, "max"], ["Compatibility-test coverage", "compat_coverage", f3, "max"],
      ["Tests recovered by feedback", "recovered", (v) => (v ? v : "–"), null],
      ["Memory hit rate", "hit_rate", (v) => (v ? f3(v) : "–"), null],
    ];
    const shown = e.id === "B" ? rows.filter(([, key]) => !["recall", "precision", "f1", "fpr", "coverage"].includes(key)) : rows;
    const findingsHtml = findingsBlock(e);
    const table = `<div class="table-wrap"><table><thead><tr><th>Metric</th>${CONDS.map((c) => `<th class="num">${LABEL[c]}</th>`).join("")}</tr></thead><tbody>
      ${shown.map(([name, key, fmt, best]) => {
        const vals = CONDS.map((c) => e.conditions[c][key]);
        const target = best === "max" ? Math.max(...vals) : best === "min" ? Math.min(...vals) : null;
        return `<tr><td>${name}</td>${vals.map((v) => `<td class="num">${target !== null && v === target ? `<span class="best">${fmt(v)}</span>` : fmt(v)}</td>`).join("")}</tr>`;
      }).join("")}</tbody></table></div>`;
    const memAlone = e.conditions.memory.recall;
    // The Evaluation page already reports this run's recall, precision, F1, false-positive rate and coverage:
    // for it, show only what Evaluation does not and link there for the rest.
    const onEval = e.id === "B";
    const evalNote = onEval ? `<div class="note accent" style="margin-bottom:16px">Recall, precision, F1, false-positive rate, coverage and LLM calls of this ${esc(e.model)} run are on the <a href="#/results">Evaluation</a> page (Memory × feedback ablation). This page adds what it does not show.</div>` : "";
    const tiles = onEval ? `
        ${tile("Regressions detected (of 16)", b.tp, mf.tp, `${sign(mf.tp - b.tp, 0)} with memory + feedback`)}
        ${tile("False alarms (of 7 compatible)", b.fp, mf.fp, "the cost of the gain", true)}
        ${tile("Tests wrong about V1", pct(b.inconclusive), pct(mf.inconclusive), "inconclusive share of the final suite", true)}
        ${tile("Changes with a memory hit", f3(b.hit_rate || 0), f3(mf.hit_rate), "similar verified change retrieved", true)}` : `
        ${tile("Regressions detected (of 16)", b.tp, mf.tp, `${sign(mf.tp - b.tp, 0)} with memory + feedback`)}
        ${tile("Recall", f3(b.recall), f3(mf.recall), sign(mf.recall - b.recall))}
        ${tile("F1", f3(b.f1), f3(mf.f1), sign(mf.f1 - b.f1))}
        ${tile("False alarms (of 7 compatible)", b.fp, mf.fp, "the cost of the gain", true)}`;
    const detectionCard = `<div class="card">
          <h2>Seeded regressions detected</h2>
          <p class="sub">Out of 16 regressions; a detection requires a test that passes on V1 and fails on V2.</p>
          ${detectionStrip(e)}
          ${onEval ? "" : findingsHtml}
        </div>`;
    $("#overview").innerHTML = `
      ${evalNote}
      <div class="grid tiles">${tiles}
      </div>
      <div class="grid two" style="margin-top:16px">
        ${onEval ? detectionCard : `<div class="card">
          <h2>Detection quality by configuration</h2>
          <p class="sub">${esc(e.model)} · baseline vs. memory and feedback, alone and combined. Hover a bar for its value.</p>
          ${legend()}${groupedBars(e)}
        </div>`}
        ${onEval ? `<div class="card">${findingsHtml}</div>` : detectionCard}
      </div>
      <div class="card" style="margin-top:16px">
        <h2>${onEval ? "Further metrics" : "All metrics"}</h2>
        <p class="sub">Best value per row in bold. Validity and coverage describe the final test suite of each configuration.${onEval ? " Detection metrics are on the Evaluation page." : ""}</p>
        ${table}
      </div>`;
    bindTips($("#overview"));
  }
  function findingsBlock(e) {
    const b = e.conditions.baseline, memAlone = e.conditions.memory.recall;
    return `<h3 style="margin-top:14px">Key findings</h3>
          <ol class="findings">
            <li><b>Memory + feedback is best with both models:</b> F1 0.857 → 0.903 (gpt-4.1) and 0.609 → 0.786 (Qwen2.5-14B), with one false alarm.</li>
            <li><b>Feedback repairs tests without revealing V2:</b> with Qwen2.5-14B, conclusive tests rise from 38.6% to 62.8% in the feedback round.</li>
            <li><b>Memory alone</b> gives recall ${f3(memAlone)} here (baseline ${f3(b.recall)}); examples must match the output format.</li>
            <li><b>No difference is significant</b> at α = 0.05 on 23 paired changes; the evidence is directional.</li>
          </ol>`;
  }

  /* ---------- per-change results ---------- */
  function renderChanges() {
    const e = exp();
    const differs = (c) => new Set(CONDS.map((k) => c.conditions[k].detected)).size > 1;
    const keep = (c) => state.filter === "all" || (state.filter === "regressions" && c.regression)
      || (state.filter === "compatible" && !c.regression) || (state.filter === "differs" && differs(c));
    const rowsFor = (list) => list.filter(keep).map((c) => `
      <tr tabindex="0" data-id="${esc(c.id)}" aria-selected="${state.change === c.id}">
        <td><div>${esc(short(c.id))}</div><div class="muted small">${esc(c.type)}</div></td>
        ${CONDS.map((k) => `<td class="cell">${verdictChip(c, k)}</td>`).join("")}
      </tr>`).join("");
    const regs = e.changes.filter((c) => c.regression), comp = e.changes.filter((c) => !c.regression);
    const filters = [["all", "All 23"], ["regressions", "Seeded regressions"], ["compatible", "Compatible changes"], ["differs", "Outcome differs by configuration"]];
    $("#changes").innerHTML = `
      <div class="grid two">
        <div class="card">
          <h2>Outcome of every change under every configuration</h2>
          <p class="sub">${esc(e.model)}. Select a change to inspect its retrieved memory, generated tests and the observed V1 and V2 responses.</p>
          <div class="toolbar"><div class="segmented" role="radiogroup" aria-label="Filter changes" id="change-filter">
            ${filters.map(([k, n]) => `<button role="radio" data-f="${k}" aria-checked="${state.filter === k}">${n}</button>`).join("")}
          </div></div>
          <div class="table-wrap"><table class="matrix"><thead><tr><th>Change</th>${CONDS.map((k) => `<th class="num" style="text-align:center">${LABEL[k]}</th>`).join("")}</tr></thead>
          <tbody>
            ${rowsFor(regs) ? `<tr class="group"><td colspan="5">Seeded regressions (16)</td></tr>${rowsFor(regs)}` : ""}
            ${rowsFor(comp) ? `<tr class="group"><td colspan="5">Compatible changes (7)</td></tr>${rowsFor(comp)}` : ""}
          </tbody></table></div>
        </div>
        <div class="card detail" id="detail"></div>
      </div>`;
    $("#change-filter").addEventListener("click", (ev) => {
      const b = ev.target.closest("button"); if (!b) return;
      state.filter = b.dataset.f; renderChanges();
    });
    $("#changes tbody").addEventListener("click", (ev) => select(ev.target.closest("tr[data-id]")));
    $("#changes tbody").addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); select(ev.target.closest("tr[data-id]")); } });
    function select(tr) {
      if (!tr) return;
      state.change = tr.dataset.id; renderChanges();
      $(`#changes tr[data-id="${CSS.escape(state.change)}"]`)?.focus({ preventScroll: true });
      if (innerWidth <= 980) $("#detail").scrollIntoView({ behavior: "smooth", block: "start" });
    }
    renderDetail();
  }

  function testsHtml(list) {
    return list.map((t) => `
      <div class="test">
        <div class="test-head"><div class="test-title">${esc(t.title)}</div><span class="outcome" style="color:${outcomeColor(t.outcome)}">${esc((t.outcome || "").replace(/_/g, " "))}</span></div>
        <div class="req mono">${esc(t.method || "")} ${esc(t.path || "")}${t.params && Object.keys(t.params).length ? ` <span class="muted">${esc(JSON.stringify(t.params))}</span>` : ""}${t.body ? `<br><span class="muted">body</span> ${esc(t.body)}` : ""}</div>
        <div class="small muted">${t.category ? `<span class="chip tag">${esc(t.category)}</span> ` : ""}${t.assertions.length} assertion(s), ${t.assertions.filter((a) => a.contract).length} on the contract</div>
        ${t.v1.status != null || t.v2.status != null ? `<div class="vv">
          <div><div class="h">V1 (baseline)</div>status ${esc(t.v1.status ?? "–")}${t.v1.failed.length ? `<ul class="plain">${t.v1.failed.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : `<div class="muted">all assertions hold</div>`}</div>
          <div><div class="h">V2 (new version)</div>status ${esc(t.v2.status ?? "–")}${t.v2.failed.length ? `<ul class="plain">${t.v2.failed.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : `<div class="muted">all assertions hold</div>`}</div>
        </div>` : ""}
        ${t.validation_errors.length ? `<div class="small" style="margin-top:6px"><b>Validator:</b> ${t.validation_errors.map(esc).join("; ")}</div>` : ""}
      </div>`).join("");
  }

  function renderDetail() {
    const e = exp(), el = $("#detail");
    const c = e.changes.find((x) => x.id === state.change);
    if (!c) { el.innerHTML = `<h2>Change details</h2><p class="empty">Select a change in the table to see what the agent retrieved, which tests it generated and how they behaved on V1 and V2.</p>`; return; }
    const r = c.conditions[state.cond];
    const hits = r.hits.length ? `<ul class="plain">${r.hits.map((h) => `<li>${esc(short(h.id))} <span class="muted">· ${esc(h.type || "")} · similarity ${h.score.toFixed(2)}</span></li>`).join("")}</ul>` : `<p class="muted small">${state.cond.startsWith("memory") ? "No sufficiently similar change was found." : "Memory is off in this configuration."}</p>`;
    const tests = testsHtml(r.tests);
    el.innerHTML = `
      <h2>${esc(short(c.id))}</h2>
      <dl class="kv">
        <dt>Change type</dt><dd>${esc(c.type)}</dd>
        <dt>Ground truth</dt><dd>${c.regression ? "Seeded regression" : "Compatible change"}</dd>
        <dt>Result</dt><dd>${verdictChip(c, state.cond)}</dd>
        <dt>Rounds</dt><dd>${r.rounds}${r.recovered ? ` · ${r.recovered} test(s) recovered by feedback` : ""}</dd>
      </dl>
      <div class="segmented" role="radiogroup" aria-label="Configuration" id="cond-switch" style="flex-wrap:wrap">
        ${CONDS.map((k) => `<button role="radio" data-c="${k}" aria-checked="${state.cond === k}">${LABEL[k]}</button>`).join("")}
      </div>
      <h3 style="margin-top:16px">Retrieved from memory</h3>${hits}
      <h3 style="margin-top:16px">Final test suite (${r.tests.length})</h3>
      ${r.error ? `<p class="small"><b>Generation error:</b> ${esc(r.error)}</p>` : ""}
      ${tests || `<p class="muted small">No tests were produced.</p>`}`;
    $("#cond-switch").addEventListener("click", (ev) => {
      const b = ev.target.closest("button"); if (!b) return;
      state.cond = b.dataset.c; renderDetail();
    });
  }

  /* ---------- live: run the agent (needs server.py) ---------- */
  const STEP_NAMES = { retrieve_memory: "Retrieve memory", generate_tests: "Generate tests", execute_tests: "Execute on V1 and V2", execution_feedback: "Execution feedback (V1 only)", store_memory: "Store verified tests" };
  const run = { change: null, cond: "memory_feedback", mode: "recorded", busy: false, events: [], result: null, compare: null };

  function stepSummary(t) {
    const round = t.round != null ? `round ${t.round + 1}: ` : "";
    switch (t.tool) {
      case "retrieve_memory": return (t.hits || []).length ? `${t.hits.length} similar change(s): ${t.hits.map((h) => `${short(h.change_id)} (${Number(h.score).toFixed(2)})`).join(", ")}` : "no change above the similarity threshold";
      case "generate_tests": return `${round}${t.valid} valid of ${t.returned} test(s), ${t.attempts} model call(s)${t.error ? `, error: ${t.error}` : ""}`;
      case "execute_tests": { const c = {}; (t.outcomes || []).forEach((o) => { c[o] = (c[o] || 0) + 1; }); return `${round}` + (Object.entries(c).map(([o, n]) => `${n} ${o.replace(/_/g, " ").toLowerCase()}`).join(", ") || "nothing to execute"); }
      case "execution_feedback": return `${t.fixing} test(s) returned to the model with the observed V1 response`;
      case "store_memory": return `${t.verified_tests_stored} verified test(s) added to memory`;
      default: return "";
    }
  }
  function serverNotice(what) {
    return `<div class="card"><h2>${what} needs the local server</h2>
      <p class="sub">The page is open without its backend, so it can show the recorded results but cannot run anything. Start the server from the repository root and open the address it prints:</p>
      <pre class="mono">python demo_ui/server.py</pre></div>`;
  }
  function changeOptions(selected) {
    const list = state.server.changes;
    const opt = (c) => `<option value="${esc(c.id)}"${c.id === selected ? " selected" : ""}>${esc(short(c.id))} · ${esc(c.type)}</option>`;
    return `<optgroup label="Seeded regressions">${list.filter((c) => c.regression).map(opt).join("")}</optgroup>
            <optgroup label="Compatible changes">${list.filter((c) => !c.regression).map(opt).join("")}</optgroup>`;
  }
  function assess(regression, detected) {
    if (regression) return detected ? `<span class="chip detected"><span class="ico">✓</span>Regression detected · correct</span>` : `<span class="chip missed"><span class="ico">✕</span>Regression missed</span>`;
    return detected ? `<span class="chip false-alarm"><span class="ico">!</span>False alarm</span>` : `<span class="chip quiet"><span class="ico">✓</span>No alarm · correct</span>`;
  }
  function recordedMatch(res, cond) {
    if (run.mode !== "recorded") return "";
    const e = D.experiments.find((x) => x.id === "B");
    const c = e && e.changes.find((x) => x.id === res.id);
    if (!c) return "";
    const want = c.conditions[cond].tests.map((t) => t.outcome).join(",");
    const got = res.tests.map((t) => t.outcome).join(",");
    return want === got ? `<span class="chip detected"><span class="ico">=</span>Identical to the recorded experiment</span>`
      : `<span class="chip false-alarm"><span class="ico">≠</span>Differs from the recorded experiment</span>`;
  }

  async function streamRun(change, cond, onEvent) {
    const resp = await fetch(`${API}/run`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ change, condition: cond, mode: run.mode, confirm: run.mode === "live" }) });
    if (!resp.ok) { const j = await resp.json().catch(() => ({})); throw new Error(j.error || `HTTP ${resp.status}`); }
    const reader = resp.body.getReader(), dec = new TextDecoder();
    let buf = "", result = null;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let nl;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, nl).trim(); buf = buf.slice(nl + 1);
        if (!line) continue;
        const ev = JSON.parse(line);
        if (ev.type === "error") throw new Error(ev.error);
        if (ev.type === "result") result = ev.result;
        onEvent(ev);
      }
    }
    if (!result) throw new Error("the run ended without a result");
    return result;
  }

  function progressHtml() {
    if (!run.events.length) return `<p class="muted small">Choose a change and a configuration, then run the agent. Progress appears here step by step.</p>`;
    const warm = [...run.events].reverse().find((e) => e.type === "warmup");
    const lines = run.events.filter((e) => e.type === "phase" || e.type === "step" || e.type === "start").map((e) => {
      if (e.type === "start") return `<li><b>${esc(LABEL[e.condition])}</b> on <b>${esc(short(e.change))}</b> · ${esc(e.source)}</li>`;
      if (e.type === "phase") return `<li class="muted">${esc(e.text)}</li>`;
      return `<li><span class="chip tag">${esc(STEP_NAMES[e.tool] || e.tool)}</span> <span class="small">${esc(stepSummary(e))}</span>${e.duration_ms != null ? ` <span class="small muted">· ${e.duration_ms} ms</span>` : ""}</li>`;
    }).join("");
    const bar = warm ? `<div class="bar-cell" style="margin:6px 0 10px"><div class="bar-track"><div class="bar-fill" style="width:${(warm.done / warm.total) * 100}%"></div></div><span class="mono small">${warm.done}/${warm.total}</span></div>` : "";
    return `${bar}<ol class="log">${lines}</ol>`;
  }
  function resultHtml(res, cond) {
    if (!res) return "";
    const rounds = res.round_outcomes.map((o, i) => `<tr><td>${i === 0 ? "Round 1 (initial)" : `Round ${i + 1} (feedback)`}</td><td class="num">${o.length}</td><td class="num">${o.filter((x) => x === "CONFIRMED_REGRESSION").length}</td><td class="num">${o.filter((x) => ["COMPATIBLE", "BEHAVIOR_CHANGED", "CONFIRMED_REGRESSION"].includes(x)).length}</td><td class="num">${o.filter((x) => x === "INVALID_TEST").length}</td></tr>`).join("");
    const trace = res.trace.map((t) => `<tr><td class="num">${t.step}</td><td>${esc(STEP_NAMES[t.tool] || t.tool)}</td><td class="num">${t.duration_ms ?? "–"}</td><td class="small muted">${esc(stepSummary(t))}</td></tr>`).join("");
    return `<div class="card" style="margin-top:16px">
        <div class="test-head"><h2>Result: ${esc(short(res.id))} · ${esc(LABEL[cond])}</h2><div>${recordedMatch(res, cond)}</div></div>
        <p class="sub">${esc(res.source)}${res.note ? ` · ${esc(res.note)}` : ""}</p>
        <dl class="kv"><dt>Verdict</dt><dd>${res.detected ? "<b>Breaking</b>: a V1 client expectation fails on V2" : "No regression observed"}</dd>
          <dt>Ground truth</dt><dd>${res.regression ? "Seeded regression" : "Compatible change"}</dd>
          <dt>Assessment</dt><dd>${assess(res.regression, res.detected)}</dd>
          <dt>Memory hits</dt><dd>${res.hits.length ? res.hits.map((h) => `${esc(short(h.id))} <span class="muted">(${h.score.toFixed(2)})</span>`).join(", ") : `<span class="muted">${cond.startsWith("memory") ? "none above threshold" : "memory off"}</span>`}</dd></dl>
        <div class="grid two">
          <div><h3>Rounds</h3><table><thead><tr><th>Round</th><th class="num">Tests</th><th class="num">Regressions</th><th class="num">Conclusive</th><th class="num">Invalid</th></tr></thead><tbody>${rounds}</tbody></table></div>
          <div><h3>Tool trace</h3><table><thead><tr><th class="num">#</th><th>Tool</th><th class="num">ms</th><th>Summary</th></tr></thead><tbody>${trace}</tbody></table></div>
        </div>
        <h3 style="margin-top:16px">Final test suite (${res.tests.length})</h3>${testsHtml(res.tests) || `<p class="muted small">No tests were produced.</p>`}
      </div>`;
  }
  function compareHtml() {
    if (!run.compare) return "";
    const rows = CONDS.map((c) => {
      const r = run.compare[c];
      if (!r) return `<tr><td><i class="swatch" style="background:${COLOR[c]};margin-right:6px"></i>${LABEL[c]}</td><td colspan="5" class="muted">${run.busy ? "waiting…" : "not run"}</td></tr>`;
      return `<tr><td><i class="swatch" style="background:${COLOR[c]};margin-right:6px"></i>${LABEL[c]}</td><td>${assess(r.regression, r.detected)}</td><td class="num">${r.tests.length}</td><td class="num">${r.rounds}</td><td class="num">${r.hits.length}</td><td class="num">${r.recovered || 0}</td></tr>`;
    }).join("");
    return `<div class="card" style="margin-top:16px"><h2>All four configurations on ${esc(short(run.change))}</h2>
      <p class="sub">Each row is a fresh run of the agent.</p>
      <table><thead><tr><th>Configuration</th><th>Outcome</th><th class="num">Final tests</th><th class="num">Rounds</th><th class="num">Memory hits</th><th class="num">Recovered by feedback</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  function renderRun() {
    const el = $("#run");
    if (!state.server) { el.innerHTML = serverNotice("Running the agent"); return; }
    run.change = run.change || "orders-id-uuid#c1";
    const liveOk = state.server.live_available;
    el.innerHTML = `
      <div class="card">
        <h2>Run the agent</h2>
        <p class="sub">Runs retrieval, test generation, execution on the V1 and V2 services and V1-only feedback for one API change.
          <b>Recorded</b> replays gpt-4.1's answers from Experiment B (offline, no API key) while every test is executed for real; with memory on, the earlier changes are replayed first so the online memory matches the experiment.
          <b>Live</b> calls gpt-4.1 through the OpenAI API with the same settings.</p>
        <div class="form">
          <label>Change<select id="run-change">${changeOptions(run.change)}</select></label>
          <div><div class="control-label">Configuration</div><div class="segmented" role="radiogroup" aria-label="Configuration" id="run-cond">
            ${CONDS.map((c) => `<button role="radio" data-c="${c}" aria-checked="${run.cond === c}">${LABEL[c]}</button>`).join("")}</div></div>
          <div><div class="control-label">Model answers</div><div class="segmented" role="radiogroup" aria-label="Model answers" id="run-mode">
            <button role="radio" data-m="recorded" aria-checked="${run.mode === "recorded"}">Recorded gpt-4.1</button>
            <button role="radio" data-m="live" aria-checked="${run.mode === "live"}" ${liveOk ? "" : `disabled title="Set OPENAI_API_KEY in .env and restart the server"`}>Live gpt-4.1</button></div></div>
        </div>
        <div class="toolbar" style="margin-top:14px">
          <button class="primary" id="run-one" ${run.busy ? "disabled" : ""}>${run.busy ? "Running…" : "Run agent"}</button>
          <button class="secondary" id="run-all" ${run.busy ? "disabled" : ""}>Run all four configurations</button>
          ${run.mode === "live" ? `<span class="small muted">Live runs send requests to the OpenAI API and are billed to the configured key.</span>` : ""}
          ${!liveOk ? `<span class="small muted">Live runs are unavailable: no OPENAI_API_KEY in .env.</span>` : ""}
        </div>
        <div id="run-error"></div>
        <h3 style="margin-top:12px">Progress</h3><div id="run-progress">${progressHtml()}</div>
      </div>
      <div id="run-compare">${compareHtml()}</div>
      <div id="run-result">${resultHtml(run.result, run.resultCond)}</div>`;
    $("#run-change").addEventListener("change", (e) => { run.change = e.target.value; run.compare = null; });
    $("#run-cond").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b || run.busy) return; run.cond = b.dataset.c; renderRun(); });
    $("#run-mode").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b || b.disabled || run.busy) return; run.mode = b.dataset.m; renderRun(); });
    $("#run-one").addEventListener("click", () => execute([run.cond]));
    $("#run-all").addEventListener("click", () => execute(CONDS));
    bindTips(el);
  }
  async function execute(conds) {
    if (run.mode === "live" && !confirm(`Run ${conds.length} live gpt-4.1 agent run(s) through the OpenAI API? Requests are billed to the configured key.`)) return;
    run.busy = true; run.events = []; run.result = null; run.compare = conds.length > 1 ? {} : null;
    renderRun();
    try {
      for (const c of conds) {
        run.events = [];
        const res = await streamRun(run.change, c, (ev) => { run.events.push(ev); $("#run-progress").innerHTML = progressHtml(); });
        run.result = res; run.resultCond = c;
        if (run.compare) { run.compare[c] = res; $("#run-compare").innerHTML = compareHtml(); }
        $("#run-result").innerHTML = resultHtml(res, c);
      }
    } catch (err) {
      $("#run-error").innerHTML = `<p class="small" style="color:var(--critical)"><b>Run failed:</b> ${esc(err.message)}</p>`;
    } finally {
      run.busy = false;
      const keepErr = $("#run-error").innerHTML;
      renderRun();
      $("#run-error").innerHTML = keepErr;
    }
  }

  /* ---------- live: retrieval explorer (needs server.py) ---------- */
  const rx = { change: "articles-page-size-default#c1", k: 3, exclusion: "pair", min: 0.35, data: null };
  const PART_LABEL = { change_type: "Change type", direction: "Direction", section: "Location", parameter_in: "Parameter location", method: "HTTP method", lexical: "Lexical (TF-IDF)" };
  function explorerHtml() {
    if (!state.server) return serverNotice("The live retrieval explorer");
    const d = rx.data;
    const parts = Object.keys(PART_LABEL);
    const hits = d ? d.hits.map((h, i) => `<tr>
        <td class="num">${i + 1}</td>
        <td><div>${esc(short(h.id))}${h.type === d.query.type ? " <b class=\"small\">· same type</b>" : h.family === d.query.family ? " <span class=\"small muted\">· same family</span>" : ""}</div><div class="muted small">${esc(h.type)} · ${esc(h.method || "")} ${esc(h.path || "")}</div></td>
        <td><div class="bar-cell" tabindex="0" data-tip="${esc(`<div class="t">${esc(short(h.id))}</div>${parts.map((p) => `${PART_LABEL[p]}: +${(h.contributions[p] || 0).toFixed(3)}`).join("<br>")}<br><b>Total ${h.score.toFixed(3)}</b>`)}"><div class="bar-track"><div class="bar-fill" style="width:${h.score * 100}%"></div></div><span class="mono small">${h.score.toFixed(3)}</span></div></td>
        ${parts.map((p) => `<td class="num small">${(h.contributions[p] || 0) ? (h.contributions[p]).toFixed(3) : `<span class="muted">0</span>`}</td>`).join("")}
        <td class="small">${h.tests.map((t) => esc(t.title || "")).join("<br>")}</td></tr>`).join("") : "";
    return `<div class="card">
      <h2>Retrieval explorer (live)</h2>
      <p class="sub">Queries the memory exactly as the agent does: seeded with the benchmark's re-verified reference tests, never returning the query's own specification pair. Each score is the sum of the weighted parts shown.</p>
      <div class="form">
        <label>Query change<select id="rx-change">${changeOptions(rx.change)}</select></label>
        <label>Top k<select id="rx-k">${[1, 2, 3, 4, 5].map((k) => `<option${k === rx.k ? " selected" : ""}>${k}</option>`).join("")}</select></label>
        <div><div class="control-label">Exclude</div><div class="segmented" id="rx-ex" role="radiogroup" aria-label="Exclusion">
          <button role="radio" data-x="pair" aria-checked="${rx.exclusion === "pair"}">Own pair</button>
          <button role="radio" data-x="path" aria-checked="${rx.exclusion === "path"}">Own pair and path</button></div></div>
        <label>Minimum score <span class="mono">${rx.min.toFixed(2)}</span><input type="range" id="rx-min" min="0.2" max="0.6" step="0.05" value="${rx.min}"></label>
      </div>
      ${d ? `<p class="small" style="margin-top:12px">Query: <b>${esc(short(d.query.id))}</b> · ${esc(d.query.type)} · family ${esc(d.query.family)} · ${esc(d.query.method || "")} ${esc(d.query.path || "")}</p>
      <div class="table-wrap"><table><thead><tr><th class="num">#</th><th>Retrieved change</th><th>Similarity</th>${parts.map((p) => `<th class="num">${PART_LABEL[p]}</th>`).join("")}<th>Verified tests shown to the model</th></tr></thead>
      <tbody>${hits || `<tr><td colspan="${parts.length + 4}" class="muted">No remembered change scores above ${rx.min.toFixed(2)}; the agent would run without examples.</td></tr>`}</tbody></table></div>` : `<p class="muted small">Loading…</p>`}
    </div>`;
  }
  async function loadExplorer() {
    if (!state.server) return;
    const q = new URLSearchParams({ change: rx.change, k: rx.k, exclusion: rx.exclusion, min_score: rx.min });
    try {
      const r = await fetch(`${API}/retrieve?${q}`);
      rx.data = r.ok ? await r.json() : null;
    } catch (_err) { rx.data = null; }
    renderExplorer();
  }
  function renderExplorer() {
    const el = $("#explorer"); if (!el) return;
    el.innerHTML = explorerHtml();
    bindTips(el);
    if (!state.server) return;
    $("#rx-change").addEventListener("change", (e) => { rx.change = e.target.value; loadExplorer(); });
    $("#rx-k").addEventListener("change", (e) => { rx.k = Number(e.target.value); loadExplorer(); });
    $("#rx-ex").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; rx.exclusion = b.dataset.x; loadExplorer(); });
    $("#rx-min").addEventListener("change", (e) => { rx.min = Number(e.target.value); loadExplorer(); });
  }

  /* ---------- generation and statistics ---------- */
  function renderGeneration() {
    const e = exp();
    const rows = e.rounds.map((r) => `<tr>
        <td>${LABEL[r.condition]}</td><td class="num">${r.round}</td><td class="num">${r.tests}</td>
        <td class="num">${r.CONFIRMED_REGRESSION}</td><td class="num">${r.COMPATIBLE}</td><td class="num">${r.BEHAVIOR_CHANGED}</td>
        <td class="num">${r.INCONCLUSIVE}</td><td class="num">${r.INVALID_TEST}</td>
        <td><div class="bar-cell" tabindex="0" data-tip="${esc(`<div class="t">${LABEL[r.condition]}, round ${r.round}</div>${pct(r.conclusive_share)} of ${r.tests} tests conclusive`)}"><div class="bar-track"><div class="bar-fill" style="width:${r.conclusive_share * 100}%"></div></div><span class="mono">${f3(r.conclusive_share)}</span></div></td>
      </tr>`).join("");
    const stats = e.stats.filter((s) => !(e.id === "B" && s.outcome === "Covered")).map((s) => `<tr>
        <td>${LABEL[s.condition]}</td><td>${s.outcome}</td><td class="num">${s.better}</td><td class="num">${s.worse}</td>
        <td class="num">${s.p.toFixed(3)}</td><td>${s.p < 0.05 ? "significant" : `<span class="muted">not significant</span>`}</td></tr>`).join("");
    $("#generation").innerHTML = `
      <div class="card">
        <h2>Outcomes of every generated test, by round</h2>
        <p class="sub">${esc(e.model)}. Round 2 exists only with feedback; the first round of <i>Feedback</i> equals the baseline and is omitted. Counting all tests separates better generation from the selection of the final suite.</p>
        <div class="table-wrap"><table><thead><tr><th>Configuration</th><th class="num">Round</th><th class="num">Tests</th><th class="num">Confirmed regression</th><th class="num">Compatible</th><th class="num">Behavior changed</th><th class="num">Inconclusive</th><th class="num">Invalid</th><th>Conclusive share</th></tr></thead><tbody>${rows}</tbody></table></div>
      </div>
      <div class="card" style="margin-top:16px">
        <h2>Paired exact McNemar tests against the baseline</h2>
        <p class="sub">Two-sided, over the 23 changes. <i>Better</i> and <i>worse</i> count changes whose outcome improved or worsened relative to the baseline.${e.id === "B" ? " Every change is covered in every configuration with gpt-4.1, so the coverage test is omitted." : ""}</p>
        <div class="table-wrap"><table><thead><tr><th>Configuration</th><th>Outcome</th><th class="num">Better</th><th class="num">Worse</th><th class="num">p</th><th>At α = 0.05</th></tr></thead><tbody>${stats}</tbody></table></div>
      </div>`;
    bindTips($("#generation"));
  }

  /* ---------- retrieval ---------- */
  function renderRetrieval() {
    const R = D.retrieval;
    const sum = R.summary.map((s) => `<tr><td>${s.exclusion === "pair" ? "Other specification pairs" : "Other pairs and paths"}</td><td class="num">${s.k}</td>
      <td class="num">${f3(s.type_precision_at_k)}</td><td class="num">${f3(s.type_hit_at_k)}</td><td class="num muted">${f3(s.type_random_precision)}</td>
      <td class="num">${s.k === 1 && s.exclusion === "pair" ? `<span class="best">${f3(s.family_precision_at_k)}</span>` : f3(s.family_precision_at_k)}</td><td class="num">${f3(s.family_hit_at_k)}</td><td class="num muted">${f3(s.family_random_precision)}</td></tr>`).join("");
    const q = R.queries.map((x) => `<tr><td><div>${esc(short(x.id))}</div><div class="muted small">${esc(x.type)}</div></td>
      <td>${x.retrieved.map((h, i) => `<div class="bar-cell" style="margin:${i ? 6 : 0}px 0 0" tabindex="0" data-tip="${esc(`<div class="t">${esc(short(h.id))}</div>${esc(h.type)}<br>similarity ${h.score.toFixed(3)}${h.type === x.type ? "<br>same change type" : ""}`)}">
        <span class="small" style="width:210px">${i + 1}. ${esc(short(h.id))}${h.type === x.type ? " <b>· same type</b>" : ""}</span>
        <div class="bar-track"><div class="bar-fill" style="width:${h.score * 100}%"></div></div><span class="mono small">${h.score.toFixed(2)}</span></div>`).join("") || `<span class="muted small">none above the 0.35 threshold</span>`}</td></tr>`).join("");
    $("#retrieval").innerHTML = `
      <div id="explorer"></div>
      <div class="card" style="margin-top:16px">
        <h2>Retrieval quality</h2>
        <p class="sub">Deterministic, no model involved. A retrieved change is relevant if it has the same change type (strict) or the same family (endpoint, parameter, property, enum, constraint, response, security). Random is the precision of a random retriever on the same pool.</p>
        <div class="table-wrap"><table><thead><tr><th>Candidates</th><th class="num">k</th><th class="num">Type P@k</th><th class="num">Type hit@k</th><th class="num">Random (type)</th><th class="num">Family P@k</th><th class="num">Family hit@k</th><th class="num">Random (family)</th></tr></thead><tbody>${sum}</tbody></table></div>
      </div>
      <div class="card" style="margin-top:16px">
        <h2>Top three retrieved changes for every query</h2>
        <p class="sub">Candidates exclude the query's own specification pair. Bars show the similarity score (0–1).</p>
        <div class="table-wrap"><table><thead><tr><th>Query change</th><th>Retrieved (similarity)</th></tr></thead><tbody>${q}</tbody></table></div>
      </div>`;
    bindTips($("#retrieval"));
    renderExplorer();
  }

  /* ---------- method ---------- */
  function renderMethod() {
    const rowsSetup = [["Model", (e) => esc(e.model_id)], ["Access", (e) => esc(e.access)], ["Test-generation prompt", (e) => `<code>${esc(e.prompt)}</code>`],
      ["Benchmark revision", (e) => `<code>${esc(e.benchmark_hash)}</code>`], ["Run directory", (e) => `<code>${esc(e.run)}</code>`], ["Recorded responses", (e) => `<code>${esc(e.cassette)}</code>`]];
    $("#method").innerHTML = `
      <div class="card">
        <h2>How the agent works</h2>
        <p class="sub">A fixed, auditable sequence of tool calls per API change. The change-analysis and test-generation components are used unchanged.</p>
        <div class="pipeline">
          <div class="step accent"><b>1 · Retrieve</b>verified tests of similar changes from other APIs</div><span class="arrow">→</span>
          <div class="step"><b>2 · Generate</b>the existing generator and validator</div><span class="arrow">→</span>
          <div class="step"><b>3 · Execute</b>every test on V1 and V2</div><span class="arrow">→</span>
          <div class="step accent"><b>4 · Feedback</b>observed V1 responses only, one repair round</div><span class="arrow">→</span>
          <div class="step"><b>5 · Store</b>verified tests back into memory</div>
        </div>
        <p class="small">Feedback never includes V2 responses or verdicts, so it can make a test correct about the baseline but cannot reveal the regression. Memory never returns a change from the query's own specification pair.</p>
      </div>
      <div class="grid two" style="margin-top:16px">
        <div class="card">
          <h2>Configurations</h2>
          <table><thead><tr><th>Configuration</th><th>Memory</th><th>Feedback</th><th>Description</th></tr></thead><tbody>
          ${CONDS.map((c) => `<tr><td><i class="swatch" style="background:${COLOR[c]};margin-right:6px"></i>${LABEL[c]}</td><td>${c.startsWith("memory") ? "✓" : "–"}</td><td>${c.endsWith("feedback") ? "✓" : "–"}</td><td class="muted">${DESC[c]}</td></tr>`).join("")}
          </tbody></table>
        </div>
        <div class="card">
          <h2>Experimental setup</h2>
          <table><thead><tr><th></th>${D.experiments.map((e) => `<th>${esc(e.model)}</th>`).join("")}</tr></thead><tbody>
          ${rowsSetup.map(([n, f]) => `<tr><td class="muted">${n}</td>${D.experiments.map((e) => `<td class="small">${f(e)}</td>`).join("")}</tr>`).join("")}
          </tbody></table>
        </div>
      </div>
      <div class="card" style="margin-top:16px">
        <h2>Reproduction</h2>
        <p class="sub">Every number on this page is read from the run directories above. Both experiments replay offline from their recorded responses, without a model or API key.</p>
        <pre class="mono">python demo/ws3_dashboard/build.py          # regenerate this page's data from results/agent/
python -m pytest -q tests/test_agent         # agent tests (offline)
python demo/app.py users-email-removed       # end-to-end command-line demonstration</pre>
        <p class="small">Full report: <code>README_WS3.md</code> · Technical documentation: <code>docs/AGENT_MEMORY.md</code></p>
      </div>`;
  }

  /* ---------- mount into the demo UI ---------- */
  const TABS = [["overview", "Overview"], ["run", "Run the agent"], ["changes", "Per-change results"],
    ["generation", "Generation and statistics"], ["retrieval", "Retrieval"], ["method", "Method and reproduction"]];
  function renderAll() {
    renderOverview(); renderRun(); renderChanges(); renderGeneration(); renderRetrieval(); renderMethod();
    const e = exp();
    $("#foot").innerHTML = `Showing ${esc(e.model)} (${esc(e.model_id)}), run <code>${esc(e.run)}</code>. Data generated by <code>demo/ws3_dashboard/build.py</code> from the committed results.`;
  }
  function mount(root) {
    root.innerHTML = `
      <div class="page-h"><h1>Memory &amp; feedback</h1>
        <p>Does retrieval memory and execution feedback improve LLM-based regression-test generation for API changes? Results of the 2 × 2 ablation on 23 API changes (16 seeded regressions, 7 compatible).</p></div>
      <div class="mf-bar">
        <div class="tabs" role="tablist" id="tabs">${TABS.map(([k, n]) => `<button class="tab${state.tab === k ? " on" : ""}" role="tab" data-tab="${k}" aria-selected="${state.tab === k}">${n}</button>`).join("")}</div>
        <div class="mf-model"><span class="faint small" id="model-label">Model</span><div class="segmented" role="radiogroup" aria-labelledby="model-label" id="model-switch">
          ${D.experiments.map((e) => `<button role="radio" data-e="${e.id}" aria-checked="${e.id === state.exp}">${esc(e.model)}</button>`).join("")}</div></div>
      </div>
      ${TABS.map(([k]) => `<section id="${k}" class="mf-view" role="tabpanel"${state.tab === k ? "" : " hidden"}></section>`).join("")}
      <footer class="mf-foot" id="foot"></footer>`;
    const sw = $("#model-switch");
    sw.addEventListener("click", (ev) => {
      const b = ev.target.closest("button"); if (!b) return;
      state.exp = b.dataset.e;
      sw.querySelectorAll("button").forEach((x) => x.setAttribute("aria-checked", x.dataset.e === state.exp));
      renderAll();
    });
    $("#tabs").addEventListener("click", (ev) => {
      const b = ev.target.closest("button"); if (!b) return;
      state.tab = b.dataset.tab;
      root.querySelectorAll("#tabs button").forEach((x) => { const on = x === b; x.setAttribute("aria-selected", on); x.classList.toggle("on", on); });
      root.querySelectorAll(".mf-view").forEach((p) => { p.hidden = p.id !== state.tab; });
      hideTip();
    });
    renderAll();
    const ready = statusLoaded ? Promise.resolve() : fetch(`${API}/status`, { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((st) => { state.server = st && st.server ? st : null; statusLoaded = true; });
    ready.then(() => { if (!root.isConnected) return; renderRun(); renderRetrieval(); loadExplorer(); });
  }
  let statusLoaded = false;
  window.MemoryFeedback = { mount };
})();
