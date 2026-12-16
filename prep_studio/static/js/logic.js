// DOM에 의존하지 않는 순수 로직 (tests/ui_logic.test.mjs 로 검증)
export const RANK = { text: 0, load: 1, table: 2 };
const DEFAULT_LOAD = { csv: "load-delimited", tsv: "load-delimited", txt: "load-delimited", parquet: "load-parquet", pq: "load-parquet", json: "load-json", ndjson: "load-json", log: "load-log", xlsx: "load-excel" };

// 카드 접기 상태 계획. prev={ids,c}|undefined, c[id]=true면 접힘. 반환값을 그대로 저장한다.
// 처음 보는 파일: 마지막 카드만 펼침(단계가 없으면 전부 펼침) / 카드 추가: 새 카드만 펼치고 나머지는 접음
// 그 외(탭 복귀·새로고침): 저장된 상태 유지. 마지막 카드를 지운 경우만 새 마지막 카드를 펼침.
export function planCollapse(prev, ids, stepCount) {
  const last = ids[ids.length - 1], c = {};
  if (!prev) ids.forEach((id) => { c[id] = stepCount > 0 && id !== last; });
  else {
    const added = ids.filter((id) => !prev.ids.includes(id)), fresh = added[added.length - 1];
    ids.forEach((id) => { c[id] = fresh !== undefined ? id !== fresh : prev.c[id] ?? false; });
    if (fresh === undefined && last !== prev.ids[prev.ids.length - 1]) c[last] = false;
  }
  return { ids, c };
}

export function defaultLoadId(path) {
  const ext = (path.split(".").pop() || "").toLowerCase();
  return DEFAULT_LOAD[ext] || "load-delimited";
}

export function defaultParams(skill) {
  const out = {};
  for (const p of skill.params) {
    if (p.type === "list") out[p.name] = [];
    else if (p.default !== null && p.default !== undefined) out[p.name] = Array.isArray(p.default) ? [...p.default] : p.default;
  }
  return out;
}

// steps는 text → load → table 순으로 정렬돼 있다. kind가 들어갈 수 있는 위치는 [lo, hi].
export function insertRange(steps, kindOf, kind) {
  const r = RANK[kind];
  return [steps.filter((s) => RANK[kindOf(s.skill)] < r).length, steps.filter((s) => RANK[kindOf(s.skill)] <= r).length];
}

export function insertIndex(steps, kindOf, kind, afterIdx) {
  const [lo, hi] = insertRange(steps, kindOf, kind);
  const want = afterIdx >= 0 ? afterIdx + 1 : steps.length;
  return Math.min(hi, Math.max(lo, want));
}

// 서버의 with_default_load와 같은 규칙: load 스킬이 없으면 첫 table 앞(없으면 끝)에 기본 load를 끼워 보여준다.
export function withImplicitLoad(steps, kindOf, sourcePath) {
  if (steps.some((s) => kindOf(s.skill) === "load")) return steps;
  const out = [...steps];
  let pos = out.findIndex((s) => kindOf(s.skill) === "table");
  if (pos < 0) pos = out.length;
  out.splice(pos, 0, { id: "load-auto", skill: defaultLoadId(sourcePath), params: {}, enabled: true, implicit: true });
  return out;
}

export function isVisible(param, values) {
  const v = param.visible_if;
  if (!v) return true;
  return Object.entries(v).every(([k, want]) => (Array.isArray(want) ? want.includes(values[k]) : values[k] === want));
}

export function columnDiff(prev, cur) {
  const d = { added: new Set(), changed: new Set(), removed: [] };
  if (!prev || !prev.length) return d;
  const pm = new Map(prev.map(([n, t]) => [n, t]));
  const cm = new Set(cur.map(([n]) => n));
  for (const [n, t] of cur) {
    if (!pm.has(n)) d.added.add(n);
    else if (pm.get(n) !== t) d.changed.add(n);
  }
  d.removed = prev.map(([n]) => n).filter((n) => !cm.has(n));
  return d;
}

export const fmtCount = (n) => (n === null || n === undefined ? "?" : Number(n).toLocaleString("en-US"));

export function newStepId(steps) {
  const max = Math.max(-1, ...steps.map((s) => (/^s(\d+)$/.exec(s.id) ? Number(RegExp.$1) : -1)));
  return "s" + (max + 1);
}

// 카드 폼을 다시 그려야 하는지 판단하는 서명: 데이터셋·스킬·파라미터·입력 스키마 중 하나라도 다르면 달라진다
export function formSig(datasetId, it) {
  return JSON.stringify([datasetId, it.step?.skill ?? null, it.step?.params ?? null, it.schemaIn ?? null, !!it.implicit]);
}

// ---- 분기(트리) 편집. 서버의 resolve_parents / check_order와 같은 규칙이다 (tests/test_branching.py ↔ tests/ui_logic.test.mjs)
// 저장 형태(steps)는 "parent가 없으면 목록에서 바로 앞 단계"인 희소 표현이고, 편집은 항상 expand → 수정 → compact 로 한다.

// 각 단계의 실제 부모 id (첫 단계는 null). 부모는 목록에서 앞에 있어야 하고, 아니면 바로 앞 단계로 본다.
export function resolveParents(steps) {
  const seen = new Set();
  return steps.map((s, i) => {
    const par = s.parent && seen.has(s.parent) ? s.parent : i ? steps[i - 1].id : null;
    seen.add(s.id);
    return par;
  });
}

// 암시적 load를 끼우고 모든 단계에 부모를 명시한 사본
export function expand(steps, kindOf, sourcePath) {
  const full = withImplicitLoad(steps, kindOf, sourcePath), ps = resolveParents(full);
  return full.map((s, i) => ({ ...s, parent: ps[i] }));
}

// 저장용: 암시적 load를 빼고, 부모가 바로 앞 단계와 같으면 parent를 생략한다
export function compact(full) {
  const out = [];
  full.forEach((s, i) => {
    if (s.implicit) return;
    const { implicit, parent, ...rest } = s; // eslint-disable-line no-unused-vars
    if (parent !== (i ? full[i - 1].id : null)) rest.parent = parent;
    out.push(rest);
  });
  return out;
}

export const childrenOf = (full, id) => full.filter((s) => s.parent === id);

// id의 서브트리가 목록에서 끝나는 위치(다음 인덱스)
export function subtreeEnd(full, id) {
  const inTree = new Set([id]);
  let end = full.findIndex((s) => s.id === id) + 1;
  for (let i = end; i < full.length; i++) if (inTree.has(full[i].parent)) { inTree.add(full[i].id); end = i + 1; }
  return end;
}

// parentId 뒤에 step을 넣는다. branch=false이고 parentId의 자식이 정확히 하나면 그 사이에 끼워 넣고(선형 삽입),
// 자식이 없으면 이어 붙이고, 그 밖에는 새 분기가 된다. 서브트리 바로 뒤에 놓아 같은 분기가 붙어 있게 한다.
export function addAfter(full, step, parentId, branch = false) {
  const out = full.map((s) => ({ ...s })), kids = childrenOf(out, parentId);
  const node = { ...step, parent: parentId };
  if (!branch && kids.length === 1) {
    kids[0].parent = step.id;
    out.splice(out.findIndex((s) => s.id === parentId) + 1, 0, node);
  } else out.splice(subtreeEnd(out, parentId), 0, node);
  return out;
}

// 삭제: 자식은 삭제된 단계의 부모로 올린다
export function removeFrom(full, id) {
  const gone = full.find((s) => s.id === id);
  return full.filter((s) => s.id !== id).map((s) => (s.parent === id ? { ...s, parent: gone.parent } : { ...s }));
}

// 같은 부모 밑의 형제 분기로 복제 (원본 서브트리 뒤에 놓는다)
export function branchCopy(full, id, copy) {
  const out = full.map((s) => ({ ...s })), src = out.find((s) => s.id === id);
  out.splice(subtreeEnd(out, id), 0, { ...copy, parent: src.parent });
  return out;
}

// 바로 위/아래로 옮기기: 부모-자식 한 쌍(부모의 자식이 하나뿐)만 자리를 바꾼다. 불가능하면 null.
export function moveChain(full, id, delta) {
  const cur = full.find((s) => s.id === id);
  const [upper, lower] = delta < 0 ? [full.find((s) => s.id === cur.parent), cur] : [cur, childrenOf(full, id)[0]];
  if (!upper || !lower || upper.implicit || lower.implicit || childrenOf(full, upper.id).length !== 1) return null;
  const out = full.map((s) => {
    if (s.id === lower.id) return { ...s, parent: upper.parent };
    if (s.id === upper.id) return { ...s, parent: lower.id };
    return s.parent === lower.id ? { ...s, parent: upper.id } : { ...s };
  });
  const a = out.findIndex((s) => s.id === upper.id), b = out.findIndex((s) => s.id === lower.id);
  [out[a], out[b]] = [out[b], out[a]];
  return out;
}

// 경로마다 text* → load(≤1) → table* 이고 text 뒤에서는 분기 불가. 위반 사유 목록 (서버 check_order와 같은 규칙)
export function orderErrors(full, kindOf) {
  const errs = [], top = new Map(), kids = new Map();
  full.forEach((s, i) => {
    const k = kindOf(s.skill), [last, loads] = top.get(s.parent) || [0, 0];
    if (RANK[k] < last) errs.push(`${i + 1}번째 단계(${s.skill}): 순서는 text → load → table 입니다`);
    if (loads + (k === "load") > 1 && !errs.includes("load 스킬은 하나만 쓸 수 있습니다")) errs.push("load 스킬은 하나만 쓸 수 있습니다");
    top.set(s.id, [Math.max(last, RANK[k]), loads + (k === "load")]);
    kids.set(s.parent, (kids.get(s.parent) || 0) + 1);
  });
  full.forEach((s) => { if ((kids.get(s.id) || 0) > 1 && kindOf(s.skill) === "text") errs.push(`단계 '${s.id}': text 스킬 뒤에서는 분기할 수 없습니다`); });
  return errs;
}

// 그래프/카드용 배치. nodes: [{id, parent}] (parent=null이면 루트), 목록 순서가 위상 순서.
// depth: 루트로부터의 거리(x), lane: 세로 줄(y), label: 분기 이름(B1, B2.1 …; 줄기는 ""), hue: 분기 색 번호(줄기는 -1), bdepth: 분기 중첩 깊이
export function layoutTree(nodes) {
  const kids = new Map(), info = new Map();
  nodes.forEach((n) => { if (!kids.has(n.parent)) kids.set(n.parent, []); kids.get(n.parent).push(n.id); });
  let lane = 0, hues = 0;
  const walk = (id, depth, label, hue, bdepth) => {
    const ks = kids.get(id) || [], me = { depth, label, hue, bdepth, lane: 0 };
    info.set(id, me);
    ks.forEach((k, i) => {
      if (ks.length > 1) { const l = label ? `${label}.${i + 1}` : `B${i + 1}`; walk(k, depth + 1, l, hues++, bdepth + 1); } else walk(k, depth + 1, label, hue, bdepth);
    });
    me.lane = ks.length ? info.get(ks[0]).lane : lane++;
  };
  (kids.get(null) || []).forEach((r) => walk(r, 0, "", -1, 0));
  return info;
}

// 화면 표시 순서: 부모 바로 뒤에 그 서브트리가 모이는 깊이우선 순서 (직접 편집·가져온 JSON의 목록 순서가 섞여 있어도 분기가 흩어지지 않는다)
export function dfsOrder(nodes) {
  const kids = new Map(), out = [];
  nodes.forEach((n) => { if (!kids.has(n.parent)) kids.set(n.parent, []); kids.get(n.parent).push(n.id); });
  const walk = (id) => { out.push(id); (kids.get(id) || []).forEach(walk); };
  (kids.get(null) || []).forEach(walk);
  return out;
}

// 노드 이동: id와 그 뒤따르는 단계(서브트리)를 통째로 targetId의 마지막 자식으로 옮긴다. 자기 자신/자손 밑이거나 달라지는 것이 없으면 null.
export function moveSubtree(full, id, targetId) {
  const sub = new Set([id]);
  full.forEach((s) => { if (sub.has(s.parent)) sub.add(s.id); });
  if (sub.has(targetId)) return null;
  const rest = full.filter((s) => !sub.has(s.id)).map((s) => ({ ...s }));
  const moved = full.filter((s) => sub.has(s.id)).map((s) => ({ ...s }));
  moved[0].parent = targetId;
  rest.splice(subtreeEnd(rest, targetId), 0, ...moved);
  return rest.every((s, i) => s.id === full[i].id && s.parent === full[i].parent) ? null : rest;
}

// 키 순서와 무관한 JSON (서버가 저장한 파라미터와 화면의 파라미터를 비교할 때)
export const stableStr = (v) => JSON.stringify(v, (k, x) => (x && typeof x === "object" && !Array.isArray(x)
  ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))) : x));
const sigOf = (s) => stableStr([s.skill, s.params || {}, s.enabled !== false, s.parent ?? null]);

// 마지막 실행 이후 결과가 낡은 단계 id: 실행 당시 파이프라인(outcomes.pipeline)과 정의가 다르거나, 결과가 없거나,
// 부모가 낡았거나, 원본 파일이 실행 뒤 바뀐 경우. full은 expand()한 현재 단계(부모 명시, 위상 순서)
export function staleIds(full, outcomes, kindOf, sourcePath, sourceSig) {
  const out = new Set(), done = new Set((outcomes?.steps || []).map((o) => o.step_id));
  const ran = outcomes?.pipeline ? new Map(expand(outcomes.pipeline.steps || [], kindOf, sourcePath).map((s) => [s.id, sigOf(s)])) : null;
  const src = outcomes?.source, srcChanged = !!(src && sourceSig && (src.size !== sourceSig.size || src.mtime_ns !== sourceSig.mtime_ns || src.ctime_ns !== sourceSig.ctime_ns));
  for (const s of full) {
    if (srcChanged || !done.has(s.id) || (ran && ran.get(s.id) !== sigOf(s)) || (s.parent && out.has(s.parent))) out.add(s.id);
  }
  return out;
}
