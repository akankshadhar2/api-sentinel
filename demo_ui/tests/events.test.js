// Node test for the run logic (no browser): steps are derived from the bundle and paced for presentation.
const assert = require("assert");
const path = require("path");
const fs = require("fs");
const app = require(path.join(__dirname, "..", "static", "app.js"));
const bundle = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "data", "bundle.json"), "utf8"));
app.S.bundle = bundle;

for (const key of ["full", "ws2only"]) {
  const run = bundle.runs[key];
  const ch = run.changes[0];
  const steps = app.buildSteps(run);
  const stages = steps.map((s) => s.stage);
  assert.deepStrictEqual([...new Set(stages)], [1, 2, 3, 4, 5], `${key}: stages in order`);
  assert.ok(stages.every((s, i) => i === 0 || s >= stages[i - 1]), `${key}: never goes backwards`);
  assert.strictEqual(steps.filter((s) => s.key.startsWith("test")).length, ch.verdicts.length, `${key}: one step per generated test`);
  assert.strictEqual(steps.filter((s) => s.key.startsWith("result")).length, ch.verdicts.length, `${key}: one step per result`);
  assert.strictEqual(steps.some((s) => s.key === "memory"), key === "full", `${key}: memory step only when memory was used`);
  assert.strictEqual(steps.some((s) => s.key === "repair"), ch.generation.provenance.attempts > 1, `${key}: repair step only when a repair happened`);
  assert.ok(steps.filter((s) => s.key.startsWith("result")).every((s) => s.dur >= 3000), "results >= 3 s");
  assert.ok(steps.find((s) => s.key === "verdict").dur >= 4000, "verdict >= 4 s");
  assert.ok(steps.filter((s) => s.stage < 5).every((s) => s.dur >= 1500), "no visible step shorter than 1.5 s");
}
// a pair without a recorded test run: analysis stages only
assert.deepStrictEqual([...new Set(app.buildSteps(null).map((s) => s.stage))], [1, 2, 5]);
assert.strictEqual(Object.keys(bundle.ws1_cases).length, 23, "change analysis for all 23 pairs");
// Every recorded WS1 + WS2 run (all 23 pairs) plays progressively with the same pacing, and never shows WS3 steps.
assert.strictEqual(Object.keys(bundle.ws2_runs).length, 23, "23 WS2 recordings");
for (const [c, run] of Object.entries(bundle.ws2_runs)) {
  const ch = run.changes[0], steps = app.buildSteps(run), stages = steps.map((s) => s.stage);
  assert.strictEqual(run.pipeline, "ws2", `${c}: labelled WS2`);
  assert.deepStrictEqual([...new Set(stages)], [1, 2, 3, 4, 5], `${c}: all stages`);
  assert.ok(!steps.some((s) => s.key === "memory"), `${c}: no memory step in a WS2 recording`);
  assert.strictEqual(steps.filter((s) => s.key.startsWith("result")).length, ch.verdicts.length, `${c}: one step per result`);
  assert.strictEqual(steps.some((s) => s.key === "repair"), ch.generation.provenance.attempts > 1, `${c}: repair only when recorded`);
  assert.ok(steps.filter((s) => s.key.startsWith("result")).every((s) => s.dur >= 3000), `${c}: results >= 3 s`);
  assert.ok(steps.find((s) => s.key === "verdict").dur >= 4000, `${c}: verdict >= 4 s`);
}

const html = app.diffJsonHtml({ a: 1, b: [1, 2, 3] }, { a: 1, b: [1, 2] }, "hl");
assert.ok(html.split('class="hl"').length === 2, "diff marks exactly the removed element");
assert.deepStrictEqual(app.parseCI("[0.783, 1.0]"), [0.783, 1.0]);
assert.ok(!app.jsonHtml({ x: "<script>" }).includes("<script>"), "escapes HTML");
console.log("events.test.js: all assertions passed");
