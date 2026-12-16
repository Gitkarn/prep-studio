import test from "node:test";
import assert from "node:assert/strict";
import { defaultLoadId, defaultParams, insertIndex, insertRange, withImplicitLoad, isVisible, planCollapse, columnDiff, fmtCount, newStepId, resolveParents, expand, compact, addAfter, removeFrom, branchCopy, moveChain, orderErrors, layoutTree, subtreeEnd, dfsOrder, moveSubtree } from "../prep_studio/static/js/logic.js";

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

test("formSig changes with dataset, skill, params and schema (stale card forms)", async () => {
  const { formSig } = await import("../prep_studio/static/js/logic.js");
  const it = { step: { skill: "sort", params: { by: [] } }, schemaIn: [["a", "BIGINT"]] };
  assert.equal(formSig("A", it), formSig("A", structuredClone(it)));
  assert.notEqual(formSig("A", it), formSig("B", it));
  assert.notEqual(formSig("A", it), formSig("A", { ...it, step: { ...it.step, skill: "derive-column" } }));
  assert.notEqual(formSig("A", it), formSig("A", { ...it, step: { ...it.step, params: { by: [{ column: "a" }] } } }));
  assert.notEqual(formSig("A", it), formSig("A", { ...it, schemaIn: [] }));
});

test("planCollapse: 처음 보는 파일은 마지막 카드만 펼치고, 단계가 없으면 전부 펼친다", () => {
  assert.deepEqual(planCollapse(undefined, ["raw", "load", "s0"], 1).c, { raw: true, load: true, s0: false });
  assert.deepEqual(planCollapse(undefined, ["raw", "load"], 0).c, { raw: false, load: false });
});

test("planCollapse: 카드가 추가되면 새 카드만 펼치고 나머지는 접는다", () => {
  const prev = { ids: ["raw", "load", "s0"], c: { raw: true, load: true, s0: false } };
  assert.deepEqual(planCollapse(prev, ["raw", "load", "s0", "s1"], 2).c, { raw: true, load: true, s0: true, s1: false });
  const opened = { ids: prev.ids, c: { raw: false, load: false, s0: false } };  // 사용자가 다 펼쳐 둔 상태에서도
  assert.deepEqual(planCollapse(opened, ["raw", "load", "s0", "s1"], 2).c, { raw: true, load: true, s0: true, s1: false });
  assert.deepEqual(planCollapse(prev, ["raw", "load", "sN", "s0"], 2).c, { raw: true, load: true, sN: false, s0: true });  // 중간 삽입
});

test("planCollapse: 같은 구조로 돌아오면 사용자가 정한 접기 상태를 그대로 유지한다", () => {
  const prev = { ids: ["raw", "load", "s0", "s1"], c: { raw: true, load: false, s0: true, s1: false } };
  assert.deepEqual(planCollapse(prev, prev.ids, 2), prev);
});

test("planCollapse: 마지막 카드를 지우면 새 마지막 카드를 펼치고 나머지 상태는 유지", () => {
  const prev = { ids: ["raw", "load", "s0", "s1"], c: { raw: true, load: false, s0: true, s1: false } };
  assert.deepEqual(planCollapse(prev, ["raw", "load", "s0"], 1).c, { raw: true, load: false, s0: false });
  assert.deepEqual(planCollapse(prev, ["raw", "load", "s1"], 1).c, { raw: true, load: false, s1: false });  // 중간 삭제는 유지
});

// ---- 분기(트리)
const tk = { fix: "text", load: "load", a: "table", b: "table" };
const K = (id) => tk[id];
const st = (id, skill, parent) => (parent === undefined ? { id, skill, params: {}, enabled: true } : { id, skill, params: {}, enabled: true, parent });
const ids = (a) => a.map((s) => s.id);
const par = (a) => Object.fromEntries(a.map((s) => [s.id, s.parent]));

test("resolveParents: 없으면 바로 앞, 명시한 부모는 앞에 있을 때만", () => {
  assert.deepEqual(resolveParents([st("a", "a"), st("b", "a"), st("c", "a", "a"), st("d", "a")]), [null, "a", "a", "c"]);
  assert.deepEqual(resolveParents([st("a", "a", "zz"), st("b", "a", "c"), st("c", "a")]), [null, "a", "b"]);
});

test("expand/compact: 선형 파이프라인은 그대로 돌아오고, 암시적 load는 저장되지 않는다", () => {
  const steps = [st("s0", "a"), st("s1", "a")];
  const full = expand(steps, K, "x.csv");
  assert.deepEqual(par(full), { "load-auto": null, s0: "load-auto", s1: "s0" });
  assert.deepEqual(compact(full), steps);
  const branched = [st("s0", "a"), st("b1", "a", "load-auto")];  // 암시적 load에서 갈라짐은 parent를 남긴다
  assert.deepEqual(compact(expand(branched, K, "x.csv")), branched);
});

test("addAfter: 자식 하나면 사이에 끼움, 리프면 이어 붙임, branch/자식 여럿이면 새 분기", () => {
  const full = expand([st("s0", "a"), st("s1", "a")], K, "x.csv");
  assert.deepEqual(par(addAfter(full, st("n", "a"), "s0")), { "load-auto": null, s0: "load-auto", n: "s0", s1: "n" });  // 선형 삽입
  assert.deepEqual(ids(addAfter(full, st("n", "a"), "s0")), ["load-auto", "s0", "n", "s1"]);
  assert.deepEqual(par(addAfter(full, st("n", "a"), "s1")).n, "s1");                          // 리프 뒤
  const br = addAfter(full, st("n", "a"), "s0", true);                                         // 강제 분기: s1 유지
  assert.deepEqual([par(br).s1, par(br).n, ids(br).join()], ["s0", "s0", "load-auto,s0,s1,n"]);
  const three = addAfter(br, st("m", "a"), "s0");                                              // 자식 2개 → 또 분기
  assert.deepEqual([par(three).s1, par(three).n, par(three).m], ["s0", "s0", "s0"]);
});

test("분기 서브트리는 붙어 있다: 분기 뒤에 이어 붙이면 그 분기 바로 뒤", () => {
  let f = expand([st("s0", "a")], K, "x.csv");
  f = addAfter(f, st("b1", "a"), "s0", true);
  f = addAfter(f, st("b2", "a"), "s0", true);
  f = addAfter(f, st("b1x", "a"), "b1");
  assert.deepEqual(ids(f), ["load-auto", "s0", "b1", "b1x", "b2"]);
  assert.equal(subtreeEnd(f, "b1"), 4);
});

test("removeFrom: 자식은 삭제된 단계의 부모로 올라간다", () => {
  let f = expand([st("s0", "a"), st("b1", "a", "s0"), st("b2", "a", "s0")], K, "x.csv");
  assert.deepEqual(par(removeFrom(f, "s0")), { "load-auto": null, b1: "load-auto", b2: "load-auto" });
});

test("branchCopy: 같은 부모의 형제로, 원본 서브트리 뒤에", () => {
  const f = expand([st("s0", "a"), st("s1", "a")], K, "x.csv");
  const r = branchCopy(f, "s1", st("c", "a"));
  assert.deepEqual([ids(r).join(), par(r).c], ["load-auto,s0,s1,c", "s0"]);
});

test("moveChain: 부모-자식 한 쌍만 자리를 바꾼다 (분기가 있으면 null)", () => {
  const f = expand([st("s0", "a"), st("s1", "a"), st("s2", "a")], K, "x.csv");
  const up = moveChain(f, "s2", -1);
  assert.deepEqual([ids(up).join(), par(up).s2, par(up).s1], ["load-auto,s0,s2,s1", "s0", "s2"]);
  const down = moveChain(f, "s0", 1);
  assert.deepEqual([ids(down).join(), par(down).s1, par(down).s0, par(down).s2], ["load-auto,s1,s0,s2", "load-auto", "s1", "s0"]);
  assert.equal(moveChain(f, "s0", -1), null);   // 위는 암시적 load
  assert.equal(moveChain(f, "s2", 1), null);    // 아래가 없음
  const br = addAfter(f, st("b", "a"), "s0", true);
  assert.equal(moveChain(br, "s1", -1), null);  // s0의 자식이 둘
});

test("orderErrors: 경로 기준 순서·load 개수·text 분기", () => {
  const f = (...x) => expand(x, K, "x.csv");
  assert.deepEqual(orderErrors(f(st("a", "a"), st("b", "a", "load-auto")), K), []);
  assert.ok(orderErrors(f(st("l", "load"), st("t", "fix")), K).length);                       // load 뒤 text
  assert.ok(orderErrors(f(st("t", "fix"), st("a", "a"), st("b", "a", "t")), K).length);       // text 뒤 분기
  assert.ok(orderErrors(f(st("l", "load"), st("l2", "load")), K).length);                     // load 둘
});

test("layoutTree: depth·lane·분기 이름·색", () => {
  const n = [{ id: "r", parent: null }, { id: "l", parent: "r" }, { id: "a", parent: "l" }, { id: "b1", parent: "a" }, { id: "b1x", parent: "b1" },
    { id: "b2", parent: "a" }, { id: "b2a", parent: "b2" }, { id: "b2b", parent: "b2" }];
  const m = layoutTree(n), g = (id, k) => m.get(id)[k];
  assert.deepEqual(["r", "l", "a", "b1", "b1x"].map((i) => g(i, "depth")), [0, 1, 2, 3, 4]);
  assert.deepEqual(["r", "l", "a", "b1x"].map((i) => g(i, "label")), ["", "", "", "B1"]);
  assert.deepEqual(["b2", "b2a", "b2b"].map((i) => g(i, "label")), ["B2", "B2.1", "B2.2"]);
  assert.deepEqual(["b1x", "b2a", "b2b"].map((i) => g(i, "lane")), [0, 1, 2]);
  assert.deepEqual(["r", "a", "b1", "b2"].map((i) => g(i, "lane")), [0, 0, 0, 1]);  // 부모는 첫 자식과 같은 줄
  assert.equal(g("l", "hue"), -1);
  assert.notEqual(g("b1", "hue"), g("b2", "hue"));
});

test("dfsOrder: 목록 순서가 섞여 있어도 분기가 부모 뒤에 붙는다", () => {
  const n = [{ id: "r", parent: null }, { id: "a", parent: "r" }, { id: "b1", parent: "a" }, { id: "b2", parent: "a" }, { id: "b1x", parent: "b1" }];
  assert.deepEqual(dfsOrder(n), ["r", "a", "b1", "b1x", "b2"]);
});

test("moveSubtree: 노드와 뒤따르는 단계를 대상의 마지막 자식으로 옮긴다", () => {
  const f = expand([st("s0", "a"), st("s1", "a"), st("s2", "a", "s0"), st("s3", "a")], K, "x.csv");  // s0→s1, s0→s2→s3
  const r = moveSubtree(f, "s2", "s1");
  assert.deepEqual([ids(r).join(), par(r).s2, par(r).s3], ["load-auto,s0,s1,s2,s3", "s1", "s2"]);
  assert.equal(moveSubtree(f, "s2", "s3"), null);   // 자기 자손 밑으로는 못 감
  assert.equal(moveSubtree(f, "s2", "s0"), null);   // 이미 s0의 마지막 자식 → 달라지는 것 없음
  const up = moveSubtree(f, "s1", "load-auto");     // 자동 로드 밑으로 (새 분기)
  assert.deepEqual([par(up).s1, par(up).s0], ["load-auto", "load-auto"]);
});

test("staleIds: 바뀐 단계와 그 뒤 단계, 결과 없는 단계, 원본 변경", async () => {
  const { staleIds, expand } = await import("../prep_studio/static/js/logic.js");
  const kindOf = (id) => (id.startsWith("load") ? "load" : "table");
  const steps = [{ id: "s0", skill: "sort", params: { by: [{ column: "a" }] } }, { id: "s1", skill: "noop", params: {} }, { id: "s2", skill: "noop", params: { x: 1, y: 2 }, parent: "s0" }];
  const ran = { pipeline: { steps: structuredClone(steps) }, source: { size: 5, mtime_ns: 9 },
    steps: ["load-auto", "s0", "s1", "s2"].map((step_id) => ({ step_id })) };
  const sig = { size: 5, mtime_ns: 9 };
  const cur = (st) => expand(st, kindOf, "d.csv");
  assert.deepEqual([...staleIds(cur(steps), ran, kindOf, "d.csv", sig)], []);
  const reordered = structuredClone(steps); reordered[2].params = { y: 2, x: 1 };  // 키 순서만 다름
  assert.deepEqual([...staleIds(cur(reordered), ran, kindOf, "d.csv", sig)], []);
  const edited = structuredClone(steps); edited[0].params.by[0].column = "b";
  assert.deepEqual([...staleIds(cur(edited), ran, kindOf, "d.csv", sig)].sort(), ["s0", "s1", "s2"]);
  const added = [...structuredClone(steps), { id: "s3", skill: "noop", params: {}, parent: "s1" }];
  assert.deepEqual([...staleIds(cur(added), ran, kindOf, "d.csv", sig)], ["s3"]);
  const reused = structuredClone(steps); reused[2].skill = "sort";  // 같은 id, 다른 스킬
  assert.deepEqual([...staleIds(cur(reused), ran, kindOf, "d.csv", sig)], ["s2"]);
  assert.equal(staleIds(cur(steps), ran, kindOf, "d.csv", { size: 6, mtime_ns: 9 }).size, 4);
  assert.equal(staleIds(cur(steps), ran, kindOf, "d.csv", { ...sig, ctime_ns: 10 }).size, 4);
});
