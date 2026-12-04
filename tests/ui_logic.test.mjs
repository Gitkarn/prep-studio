import test from "node:test";
import assert from "node:assert/strict";
import { defaultLoadId, defaultParams, insertIndex, insertRange, withImplicitLoad, isVisible, columnDiff, fmtCount, moveStep, newStepId } from "../prep_studio/static/js/logic.js";

const kinds = { fix: "text", dec: "text", load: "load", a: "table", b: "table" };
const kindOf = (id) => kinds[id];
const S = (...ids) => ids.map((skill, i) => ({ id: "s" + i, skill, params: {}, enabled: true }));

test("defaultLoadId by extension", () => {
  assert.equal(defaultLoadId("/x/a.CSV"), "load-delimited");
  assert.equal(defaultLoadId("/x/a.parquet"), "load-parquet");
  assert.equal(defaultLoadId("/x/a.ndjson"), "load-json");
  assert.equal(defaultLoadId("/x/a.log"), "load-log");
  assert.equal(defaultLoadId("/x/a.unknown"), "load-delimited");
});

test("defaultParams uses declared defaults, lists start empty", () => {
  const skill = { params: [{ name: "n", type: "int", default: 3 }, { name: "l", type: "list", default: [] }, { name: "c", type: "column", default: null }, { name: "b", type: "bool", default: true }] };
  assert.deepEqual(defaultParams(skill), { n: 3, l: [], b: true });
});

test("insert range keeps text -> load -> table order", () => {
  const steps = S("fix", "dec", "a", "b");
  assert.deepEqual(insertRange(steps, kindOf, "text"), [0, 2]);
  assert.deepEqual(insertRange(steps, kindOf, "table"), [2, 4]);
  assert.deepEqual(insertRange(steps, kindOf, "load"), [2, 2]);
});

test("insertIndex clamps the 'after selected' position into the valid range", () => {
  const steps = S("fix", "a", "b");
  assert.equal(insertIndex(steps, kindOf, "table", 0), 1); // fix 뒤 = 1 (유효 범위 [1,3])
  assert.equal(insertIndex(steps, kindOf, "table", -1), 3); // 선택 없음 = 끝
  assert.equal(insertIndex(steps, kindOf, "text", 2), 1); // text는 table 앞으로 당겨짐 (범위 [0,1])
  assert.equal(insertIndex(steps, kindOf, "table", 1), 2);
});

test("withImplicitLoad inserts load before the first table step, only when missing", () => {
  const out = withImplicitLoad(S("fix", "a"), kindOf, "/d/x.csv");
  assert.deepEqual(out.map((s) => s.skill), ["fix", "load-delimited", "a"]);
  assert.equal(out[1].implicit, true);
  assert.equal(out[1].id, "load-auto");
  assert.deepEqual(withImplicitLoad(S("fix", "load", "a"), kindOf, "/d/x.csv").map((s) => s.skill), ["fix", "load", "a"]);
  assert.deepEqual(withImplicitLoad([], kindOf, "/d/x.parquet").map((s) => s.skill), ["load-parquet"]);
});

test("isVisible follows visible_if (value or list of values)", () => {
  assert.equal(isVisible({}, {}), true);
  assert.equal(isVisible({ visible_if: { m: "x" } }, { m: "x" }), true);
  assert.equal(isVisible({ visible_if: { m: "x" } }, { m: "y" }), false);
  assert.equal(isVisible({ visible_if: { m: ["x", "z"] } }, { m: "z" }), true);
});

test("columnDiff reports added, changed and removed columns", () => {
  const d = columnDiff([["a", "BIGINT"], ["b", "VARCHAR"], ["c", "DOUBLE"]], [["a", "BIGINT"], ["b", "DOUBLE"], ["d", "INTEGER"]]);
  assert.deepEqual([...d.added], ["d"]);
  assert.deepEqual([...d.changed], ["b"]);
  assert.deepEqual(d.removed, ["c"]);
  assert.deepEqual([...columnDiff([], [["a", "BIGINT"]]).added], []); // 이전 정보가 없으면 강조하지 않음
});

test("fmtCount and newStepId", () => {
  assert.equal(fmtCount(1234567), "1,234,567");
  assert.equal(fmtCount(null), "?");
  assert.equal(newStepId(S("a", "b")), "s2");
  assert.equal(newStepId([{ id: "s7" }, { id: "x" }]), "s8");
});

test("moveStep refuses moves that break the kind order", () => {
  const steps = S("fix", "a", "b");
  assert.deepEqual(moveStep(steps, kindOf, 2, -1).map((s) => s.id), ["s0", "s2", "s1"]);
  assert.equal(moveStep(steps, kindOf, 1, -1), null); // table이 text 앞으로 못 감
  assert.equal(moveStep(steps, kindOf, 2, 1), null); // 끝
});

test("formSig changes with dataset, skill, params and schema (stale card forms)", async () => {
  const { formSig } = await import("../prep_studio/static/js/logic.js");
  const it = { step: { skill: "sort", params: { by: [] } }, schemaIn: [["a", "BIGINT"]] };
  assert.equal(formSig("A", it), formSig("A", structuredClone(it)));
  assert.notEqual(formSig("A", it), formSig("B", it));
  assert.notEqual(formSig("A", it), formSig("A", { ...it, step: { ...it.step, skill: "derive-column" } }));
  assert.notEqual(formSig("A", it), formSig("A", { ...it, step: { ...it.step, params: { by: [{ column: "a" }] } } }));
  assert.notEqual(formSig("A", it), formSig("A", { ...it, schemaIn: [] }));
});
