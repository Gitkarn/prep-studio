// DOM에 의존하지 않는 순수 로직 (tests/ui_logic.test.mjs 로 검증)
export const RANK = { text: 0, load: 1, table: 2 };
const DEFAULT_LOAD = { csv: "load-delimited", tsv: "load-delimited", txt: "load-delimited", parquet: "load-parquet", pq: "load-parquet", json: "load-json", ndjson: "load-json", log: "load-log" };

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

export function moveStep(steps, kindOf, idx, delta) {
  const j = idx + delta;
  if (j < 0 || j >= steps.length) return null;
  const out = [...steps];
  [out[idx], out[j]] = [out[j], out[idx]];
  for (let i = 1; i < out.length; i++) if (RANK[kindOf(out[i].skill)] < RANK[kindOf(out[i - 1].skill)]) return null;
  return out;
}

// 카드 폼을 다시 그려야 하는지 판단하는 서명: 데이터셋·스킬·파라미터·입력 스키마 중 하나라도 다르면 달라진다
export function formSig(datasetId, it) {
  return JSON.stringify([datasetId, it.step?.skill ?? null, it.step?.params ?? null, it.schemaIn ?? null, !!it.implicit]);
}
