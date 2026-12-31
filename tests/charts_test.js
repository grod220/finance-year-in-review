/* Run with node. Draws every chart from the built example, then feeds each one awkward data. */
"use strict";
const fs = require("fs"), path = require("path"), assert = require("assert");
const root = path.join(__dirname, "..");
const FYR = require(path.join(root, "skills/finance-year-in-review/assets/charts.js"));
const html = fs.readFileSync(path.join(root, "examples/retired-household/index.html"), "utf8");
const report = JSON.parse(html.match(/id="report-data">([\s\S]*?)<\/script>/)[1]);
const draw = (kind, data, o) => FYR.draw({ kind, data }, Object.assign({ width: 900, dark: false }, o));
const ok = (out, why) => { assert(!/class="broken"/.test(out), why + ": " + out); assert(!/NaN|Infinity|undefined|-\$0(?![.\d])/.test(out), why); };
const broken = (out, words) => assert(/class="broken"/.test(out) && words.test(out), out.slice(0, 200));

for (const [name, chart] of Object.entries(report.charts))
  for (const width of [280, 390, 700, 1024]) for (const dark of [false, true]) ok(FYR.draw(chart, { width, dark }), name + " " + width);

// Money formats agree with fmt_short in common.py.
assert.deepStrictEqual([0, -0, -0.3, 820, 9400, 9960, 125400, 1324000, -2500].map(FYR.short),
  ["$0", "$0", "$0", "$820", "$9.4k", "$10k", "$125k", "$1.32M", "-$2.5k"]);
assert.strictEqual(FYR.full(-0.2), "$0");

// flow() adds up both sides itself.
broken(draw("flow", { in: [{ label: "A", value: 100, color: "income" }], out: [{ label: "B", value: 99.99, color: "tax" }] }), /\$100\.00 but money out is \$99\.99/);
ok(draw("flow", { in: [{ label: "A", value: 0.3 }], out: [{ label: "B", value: 0.1 }, { label: "C", value: 0.2 }] }), "float cents");

// waterfall() checks its own total.
broken(draw("waterfall", { steps: [{ label: "s", value: 10, total: true }, { label: "x", value: 5 }, { label: "e", value: 14, total: true }] }), /steps reach/);
ok(draw("waterfall", { steps: [{ label: "s", value: -10, total: true }, { label: "x", value: 25 }, { label: "e", value: 15, total: true }] }), "crosses zero");

// spent() with one year, with two, and with a net refund.
const one = draw("spent", { items: [{ label: "Food", value: 10, color: "purpose:Food" }], year: "2025", priorYear: null });
ok(one, "first year"); assert(!/upright mark/.test(one));
const two = draw("spent", { items: [{ label: "Food", value: 10, matched: 8, prior: 12, color: "purpose:Food" }, { label: "Travel", value: -40, matched: -40, prior: 3 }], year: "2025", priorYear: "2024" });
ok(two, "two years"); assert(/upright mark is 2024/.test(two) && /Pale bars/.test(two));

// Negative worlds, one-slice pies, one-point lines.
ok(draw("netWorthHistory", { years: [{ label: "2025", net: -500, parts: [{ label: "Debts", color: "debt", value: -500 }] }] }), "all debt");
assert(/<circle/.test(draw("pies", { pies: [{ title: "All", slices: [{ label: "Cash", value: 5, color: "cash" }] }] })));
ok(draw("lines", { x: ["a", "b"], series: [{ label: "s", color: "tax", values: [-5, null] }] }), "gap and negative");
ok(draw("ranked", { items: [{ label: "A", value: -3 }, { label: "B", value: 9 }] }), "ranked negative");

// Waffle squares always add up to one hundred.
for (const list of [[1, 1, 1], [1, 999], [33, 33, 34, 0.1]]) {
  const out = draw("waffle", { items: list.map((value, i) => ({ label: "p" + i, value, color: "cash" })) });
  assert.strictEqual((out.match(/<rect/g) || []).length, 100);
}

// Nothing to show is a message, not a crash.
const blank = { netWorthHistory: { years: [] }, flow: { in: [], out: [] }, spent: { items: [] }, ranked: { items: [] }, waterfall: { steps: [] },
  waffle: { items: [] }, treemap: { items: [] }, pies: { pies: [] }, lines: { x: [], series: [] }, reportCard: { items: [] } };
assert.deepStrictEqual(Object.keys(blank).sort(), Object.keys(FYR.charts).sort());
for (const [kind, data] of Object.entries(blank)) assert(/class="empty"/.test(draw(kind, data)), kind);

// Bad data becomes a message in place of that one chart.
broken(draw("treemap", { items: [{ label: "x", value: NaN }] }), /not a number/);
broken(draw("mystery", {}), /no chart called/);
ok(draw("ranked", { items: [{ label: "Infinity Nails <b>", value: 3 }] }).replace(/Infinity Nails/g, ""), "odd names");

// Labels stay readable on every fill, and the same idea keeps its color.
for (const c of ["cash", "investments", "retirement", "property", "debt", "income", "tax", "refund", "untraced", "unsorted", "access_roth"].concat([..."abcdefghijklmnopqrstuvwxyz"].flatMap((x) => ["purpose:" + x, "class:" + x])))
  for (const dark of [false, true]) { const f = FYR.color(c, dark); assert(FYR.contrast(f, FYR.inkOn(f)) >= 4.5, c + " " + f); }
assert.strictEqual(FYR.color("cash"), FYR.color("access_ready"));
assert.notStrictEqual(FYR.color("cash"), FYR.color("cash", true));
console.log("charts ok");
