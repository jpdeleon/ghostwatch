const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");

// Compile the pure helper with the project's existing TypeScript dependency.
// This keeps tests runnable on the same Node 20 version as the static build.
const source = fs.readFileSync(path.join(__dirname, "../src/lib/map-selection.ts"), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } });
const helper = {};
new Function("exports", compiled.outputText)(helper);
const { mapSelection, categoryFilters, contextFiles } = helper;
const projects = [
  { id: "flood", project_type: "FLOOD_CONTROL", verification_status: "NOT_VISIBLE" },
  { id: "bridge", project_type: "BRIDGE", verification_status: "UNVERIFIED" },
];

test("context tab shows all markers and returning preserves the selected tier", () => {
  const context = mapSelection(projects, "BRIDGE", "NOT_VISIBLE");
  assert.equal(context.notAssessed, true);
  assert.equal(context.activeTier, "ALL");
  assert.deepEqual(context.filtered.map((p) => p.id), ["bridge"]);
  assert.deepEqual(mapSelection(projects, "FLOOD_CONTROL", "NOT_VISIBLE").filtered.map((p) => p.id), ["flood"]);
});

test("mixed assessed/context categories have truthful counts and independent tier filtering", () => {
  const mixed = [...projects, { id: "assessed", project_type: "BRIDGE", verification_status: "VERIFIED" }];
  const result = mapSelection(mixed, "BRIDGE", "VERIFIED");
  assert.equal(result.notAssessed, false);
  assert.equal(result.assessedCount, 1);
  assert.equal(result.counts.UNVERIFIED, 1);
  assert.equal(result.counts.ALL, 2);
  assert.deepEqual(result.filtered.map((p) => p.id), ["assessed"]);
  assert.deepEqual(mapSelection(mixed, "BRIDGE", "UNVERIFIED").filtered.map((p) => p.id), ["bridge"]);
});

test("source classes appear when data exists; empty data stays empty", () => {
  assert.equal(categoryFilters(projects).some((p) => p.value === "ROAD"), false);
  const roads = [...projects, { id: "road", project_type: "ROAD", verification_status: "INCONCLUSIVE" }];
  assert.equal(categoryFilters(roads).some((p) => p.value === "ROAD"), true);
  const empty = mapSelection([], "ALL", "NOT_VISIBLE");
  assert.equal(empty.counts.ALL, 0);
  assert.equal(empty.assessedCount, 0);
  assert.deepEqual(empty.filtered, []);
});


test("manifest classes appear before partitions load and context keeps no satellite verdict", () => {
  const kinds = ["ROAD", "BUILDING", "WATER_SUPPLY", "WASTEWATER", "SEAPORT"];
  const filters = categoryFilters(projects, kinds);
  for (const kind of kinds) {
    assert.ok(filters.some((filter) => filter.value === kind));
    const extra = { id: kind, project_type: kind, verification_status: "UNVERIFIED" };
    const result = mapSelection([...projects, extra], kind, "NOT_VISIBLE");
    assert.equal(result.assessedCount, 0);
    assert.equal(result.notAssessed, true);
    assert.deepEqual(result.filtered, [extra]);
  }
});


test("a selected class loads only its partition; All includes every additional class", () => {
  const files = {
    "highlights.json": ["FLOOD_CONTROL"], "context.json": ["FLOOD_CONTROL", "BRIDGE"],
    "context-road.json": ["ROAD"], "context-building.json": ["BUILDING"],
  };
  assert.deepEqual(contextFiles(files, "FLOOD_CONTROL"), []);
  assert.deepEqual(contextFiles(files, "ROAD"), ["context-road.json"]);
  assert.deepEqual(contextFiles(files, "ALL"), ["context-road.json", "context-building.json"]);
});
