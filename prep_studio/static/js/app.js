import { del, get, post, put } from "./api.js";
import { addAfter, branchCopy, childrenOf, compact, defaultParams, dfsOrder, expand, fmtCount, insertIndex, layoutTree, moveChain, moveSubtree, newStepId, orderErrors, removeFrom, staleIds } from "./logic.js";
import { renderCards, refreshCards, setAllCollapsed } from "./cards.js";
import { renderGraph, setActiveNode } from "./graph.js";
import { renderPanel } from "./panel.js";
import { confirmBox, initDialogs, openDatasetEdit, openExport } from "./dialogs.js";

export const S = {
  skills: [], skillById: {}, datasets: [], active: null, dataset: null, linked: true,
  pipeline: { version: 1, steps: [] }, outcomes: { mode: null, steps: [] }, full: { mode: null, steps: [] }, sourceSig: null,
  mode: "sample", selected: null, attach: null, job: null, editSeq: 0,
};
const kindOf = (id) => S.skillById[id]?.kind ?? "table";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const basename = (p) => p.split(/[\\/]/).pop();

export function toast(msg, ms = 5000, action = null) {  // action: { label, fn } — 토스트 안의 버튼 (예: 되돌리기)
  const t = document.getElementById("toast"); t.textContent = msg; t.hidden = false;
  if (action) { const b = document.createElement("button"); b.type = "button"; b.textContent = action.label; b.onclick = () => { t.hidden = true; action.fn(); }; t.append(" ", b); }
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}

// ---- 화면에 보여줄 단계 목록 (raw + 파이프라인 단계 + 암시적 load)
export function view() {
  if (!S.dataset) return [];
  const byId = new Map((S.outcomes.steps || []).map((o) => [o.step_id, o]));
  const js = S.job ? new Map(S.job.steps.map((s) => [s.id, s])) : null;
  const running = S.job && ["queued", "running"].includes(S.job.status);
  const out = [{ id: "__raw__", raw: true, parent: null, sub: basename(S.dataset.source_path), status: S.linked ? "ok" : "error", outcome: null, schemaIn: [], prevCols: [] }];
  let pending = true;
  const path = S.dataset.source_path, full = expand(S.pipeline.steps, kindOf, path);
  const stale = staleIds(full, S.outcomes, kindOf, path, S.sourceSig), fullStale = staleIds(full, S.full, kindOf, path, S.sourceSig);
  const fullBy = new Map((S.full.steps || []).map((o) => [o.step_id, o]));
  const cols = new Map([["__raw__", []]]), rows = new Map();  // 단계 id -> 그 단계가 내놓는 컬럼·행 수 (분기마다 자기 부모의 것을 입력으로 본다)
  full.forEach((st) => {
    const o = byId.get(st.id) || null, pid = st.parent ?? "__raw__", inCols = cols.get(pid) || [];
    let status;
    if (running) {
      const j = js.get(st.id);
      if (j) status = j.status; else if (pending) { status = "running"; pending = false; } else status = "stale";
    } else status = stale.has(st.id) || !o ? "stale" : o.status;
    // 내보내기는 마지막 '전체 실행' 결과를 쓴다: 그 뒤 설정·원본이 바뀌었으면 다시 전체 실행해야 한다
    const fo = fullBy.get(st.id), needsFull = !fo || fullStale.has(st.id);
    const exportWhy = !fo ? "전체 실행 결과 없음" : needsFull ? "전체 실행 뒤 설정·원본이 바뀜 (다시 전체 실행 필요)"
      : fo.status === "error" ? "오류로 결과 없음" : fo.status === "blocked" ? "건너뜀" : !fo.out_path?.endsWith(".parquet") ? "텍스트 결과(표 아님)" : "";
    out.push({ id: st.id, step: st, parent: pid, implicit: !!st.implicit, skill: S.skillById[st.skill], status, outcome: o, schemaIn: inCols, prevCols: inCols,
      prevRows: rows.get(pid) ?? null, fullOutcome: fo || null, exportWhy, needsFull });
    cols.set(st.id, o && o.columns?.length ? o.columns : inCols);
    rows.set(st.id, o && o.rows !== null && o.rows !== undefined ? o.rows : rows.get(pid) ?? null);
  });
  const nodes = out.map((it) => ({ id: it.id, parent: it.parent })), lay = layoutTree(nodes);
  const pos = new Map(out.map((it) => [it.id, it]));
  out.splice(0, out.length, ...dfsOrder(nodes).map((id) => pos.get(id)));
  const idx = new Map(out.map((it, i) => [it.id, i]));
  out.forEach((it) => {
    const l = lay.get(it.id), pl = it.parent ? lay.get(it.parent) : null, pit = it.parent ? out[idx.get(it.parent)] : null;
    Object.assign(it, { depth: l.depth, lane: l.lane, hue: l.hue, branch: l.label, bdepth: l.bdepth,
      fork: l.label && l.label !== pl?.label ? idx.get(it.parent) : pit?.fork ?? null });
  });
  return out;
}
const ctx = { S, view, actions: {} };

export function refreshStatus() {
  const items = view(), edgeSrc = new Map();  // 단계 id -> 간선 라벨에 쓸 (행×열) 출력: 텍스트 단계는 부모 것을 이어받는다
  const nodes = items.map((it, i) => {
    const o = it.outcome, up = edgeSrc.get(it.parent);
    edgeSrc.set(it.id, o && (o.rows !== null || o.out_path) ? o : up);
    return { id: it.id, del: !it.raw && !it.implicit, drag: !it.implicit && it.skill?.kind === "table", parent: it.parent, depth: it.depth, lane: it.lane, hue: it.hue, branch: it.branch, status: it.status,
      label: it.raw ? "raw" : `${i}. ${it.implicit ? "로드(자동)" : it.skill?.name || it.step.skill}`,
      sub: it.raw ? it.sub : o && o.rows !== null && o.rows !== undefined && it.status !== "stale" ? `${fmtCount(o.rows)}행×${o.columns.length}열` : o?.out_path && it.status !== "stale" ? "텍스트" : "",
      edge: up && up.rows !== null && up.rows !== undefined ? `${fmtCount(up.rows)}×${up.columns.length}` : "" };
  });
  renderGraph(ctx, nodes);
  setActiveNode(S.selected || "__raw__");
  refreshCards(ctx);
  renderAttachBar(items);
  const badge = document.getElementById("mode-badge");
  badge.textContent = S.outcomes.mode === "sample" ? `샘플 ${fmtCount(S.outcomes.sample_rows)}행${S.outcomes.sample_method === "random" ? " (무작위)" : ""}` : S.outcomes.mode === "full" ? "전체 실행 결과" : "";
  document.getElementById("btn-mode").textContent = S.mode === "sample" ? "샘플" : "전체";
  document.getElementById("btn-cancel-run").hidden = !(S.job?.id && ["queued", "running"].includes(S.job.status));
}

// "여기서 분기" 상태 안내: 다음에 고른 스킬이 이 단계에서 갈라지는 새 분기가 된다
function renderAttachBar(items) {
  const bar = document.getElementById("attach-info"), i = items.findIndex((it) => it.id === S.attach);
  if (i < 0) { S.attach = null; bar.hidden = true; return; }
  bar.hidden = false;
  bar.replaceChildren(document.createTextNode(`${i}번 단계에서 분기: 왼쪽에서 스킬을 고르면 새 분기로 추가됩니다 `));
  const x = document.createElement("button"); x.type = "button"; x.textContent = "해제"; x.onclick = () => { S.attach = null; refreshStatus(); };
  bar.append(x);
}

function renderStructure() { renderCards(ctx); refreshStatus(); observeCards(); }

// ---- 파이프라인 편집
// 저장은 500ms 디바운스한다. 예약 시점의 데이터셋 id와 파이프라인 사본을 잡아 두므로 탭을 바꿔도 다른 데이터셋에 덮어쓰지 않고,
// 탭 전환·실행 직전에는 flushPending()으로 대기 중인 저장을 먼저 끝낸다.
let putTimer, pending = null;
function schedulePut() {
  clearTimeout(putTimer);
  pending = { id: S.active, body: structuredClone(S.pipeline) };
  putTimer = setTimeout(() => flushPending(), 500);
}
export async function flushPending({ run = true } = {}) {
  clearTimeout(putTimer);
  const p = pending; pending = null;
  if (!p) return true;
  try { await put(`/datasets/${p.id}/pipeline`, p.body); } catch (e) {
    if (!pending && !(e.status >= 400 && e.status < 500)) pending = p;  // 네트워크·서버 오류면 다음 저장 때 다시 보낸다
    toast(`파이프라인을 저장하지 못했습니다: ${e.message}`); return false;
  }
  if (p.id === S.active) { refreshStatus(); if (run && S.mode === "sample") runNow("sample"); }
  return true;
}
// 탭을 닫거나 새로고침할 때 아직 보내지 않은 편집을 잃지 않는다 (keepalive 요청은 페이지가 닫혀도 끝까지 간다)
window.addEventListener("beforeunload", () => {
  if (pending) fetch(`/api/datasets/${pending.id}/pipeline`, { method: "PUT", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify(pending.body) });
});

// 되돌리기: 데이터셋별 편집 전 스냅숏 스택. 같은 파라미터를 연달아 입력하면 한 번으로 친다
const history = new Map();
let snap = [], lastKey = null;
function remember(key = null) {
  if (key && key === lastKey) return;
  lastKey = key;
  const h = history.get(S.active) || []; h.push(snap); if (h.length > 100) h.shift(); history.set(S.active, h);
}
const resetHistory = () => { snap = structuredClone(S.pipeline.steps); lastKey = null; };
function undo() {
  const h = history.get(S.active);
  if (!h?.length) return toast("되돌릴 편집이 없습니다", 2000);
  S.pipeline.steps = h.pop(); resetHistory();
  if (!S.pipeline.steps.some((s) => s.id === S.selected)) S.selected = null;
  S.attach = null; S.editSeq++; renderStructure(); schedulePut();
  toast("되돌렸습니다", 2000);
}
function commit() {
  remember(); snap = structuredClone(S.pipeline.steps);
  S.editSeq++;
  renderStructure();
  schedulePut();
}
const undoToast = (msg) => toast(`${msg} (Ctrl+Z로 되돌리기)`, 8000, { label: "되돌리기", fn: undo });
const nextId = () => newStepId([...S.pipeline.steps, ...[...S.outcomes.steps || [], ...S.full.steps || []].map((o) => ({ id: o.step_id }))]);  // 지운 단계의 id(와 그 옛 결과)를 다시 쓰지 않는다
const stepIdx = (id) => S.pipeline.steps.findIndex((s) => s.id === id);
const fullTree = () => expand(S.pipeline.steps, kindOf, S.dataset.source_path);
const apply = (f) => { const errs = orderErrors(f, kindOf); if (errs.length) { toast(errs[0]); return false; } S.pipeline.steps = compact(f); return true; };
const remapParent = (steps, from, to) => steps.forEach((s) => { if (s.parent === from) s.parent = to; });

// opts.afterId: 이 단계 뒤에 추가(없으면 '여기서 분기' 지정 → 선택한 카드 → 마지막), opts.branch: 새 분기로 강제
ctx.actions.addStep = (skillId, opts = {}) => {
  if (!S.dataset) return toast("먼저 위쪽 '＋ 파일 추가'로 데이터 파일을 여세요");
  const sk = S.skillById[skillId], steps = S.pipeline.steps;
  const step = { id: nextId(), skill: skillId, params: defaultParams(sk), enabled: true };
  const target = opts.afterId ?? S.attach ?? S.selected, branch = opts.branch ?? !!S.attach;
  if (sk.kind === "table") {
    const f = fullTree();
    let p = f.find((s) => s.id === target) || f[f.length - 1];
    if (kindOf(p.skill) === "text") p = f.find((s) => kindOf(s.skill) === "load");  // text 뒤에는 붙일 수 없어 load에 붙인다
    if (!apply(addAfter(f, step, p.id, branch))) return;
  } else {
    if (S.attach) return toast("분기에는 표 스킬만 추가할 수 있습니다 (텍스트·로드 스킬은 분기 전에 둡니다)");
    const old = sk.kind === "load" ? steps.find((s) => kindOf(s.skill) === "load") : null;
    if (old) { steps.splice(steps.indexOf(old), 1, step); remapParent(steps, old.id, step.id); }
    else {
      steps.splice(insertIndex(steps, kindOf, sk.kind, stepIdx(target)), 0, step);
      if (sk.kind === "load") remapParent(steps, "load-auto", step.id);
    }
  }
  S.attach = null; S.selected = step.id; commit();
  document.querySelector(`.card[data-step-id="${CSS.escape(step.id)}"]`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
};
ctx.actions.removeStep = (id) => {
  const f = fullTree(), gone = f.find((s) => s.id === id), kids = new Set(childrenOf(f, id).map((s) => s.id));
  const r = removeFrom(f, id);
  if (kindOf(gone.skill) === "load") r.forEach((s) => { if (kids.has(s.id)) s.parent = "load-auto"; });  // 로드를 지우면 자동 로드가 그 자리를 이어받는다
  if (!apply(r)) return;
  if (S.selected === id) S.selected = null;
  if (S.attach === id) S.attach = null;
  commit();
  undoToast(`'${S.skillById[gone.skill]?.name || gone.skill}' 단계를 삭제했습니다`);
};
ctx.actions.toggleStep = (id, on) => { const s = S.pipeline.steps.find((x) => x.id === id); if (s) { s.enabled = on; commit(); } };
ctx.actions.duplicateStep = (id) => {
  const f = fullTree(), s = f.find((x) => x.id === id);
  if (kindOf(s.skill) === "load") return toast("load 스킬은 하나만 쓸 수 있습니다");
  if (apply(addAfter(f, { ...structuredClone(s), id: nextId() }, id))) commit();
};
ctx.actions.branchStep = (id) => {  // 같은 부모에서 갈라지는 형제 분기로 복제
  const f = fullTree(), s = f.find((x) => x.id === id);
  if (kindOf(s.skill) !== "table") return toast("분기로 복제할 수 있는 것은 표 스킬뿐입니다");
  const copy = { ...structuredClone(s), id: nextId() };
  if (apply(branchCopy(f, id, copy))) { S.selected = copy.id; commit(); }
};
// 그래프에서 노드를 다른 노드 위로 끌어다 놓기: 그 노드(와 뒤따르는 단계)가 대상 노드의 새 분기/뒤로 옮겨진다
const movePlan = (id, to) => {
  const f = fullTree(), n = f.find((s) => s.id === id), t = f.find((s) => s.id === to);
  if (!n || !t || n.implicit || kindOf(n.skill) !== "table" || kindOf(t.skill) === "text") return null;
  const r = moveSubtree(f, id, to);
  return r && !orderErrors(r, kindOf).length ? r : null;
};
ctx.actions.canMoveNode = (id, to) => !!movePlan(id, to);
ctx.actions.moveNode = (id, to) => { const r = movePlan(id, to); if (r && apply(r)) { S.selected = id; commit(); } };
ctx.actions.clearAll = async () => {
  if (!S.pipeline.steps.length) return toast("삭제할 단계가 없습니다");
  const n = S.pipeline.steps.length;
  if (!(await confirmBox(`이 파일의 전처리 단계 ${n}개를 모두 삭제할까요? (원본 파일은 그대로입니다. Ctrl+Z로 되돌릴 수 있습니다)`, "모두 삭제"))) return;
  S.pipeline.steps = []; S.selected = null; S.attach = null; commit();
  undoToast(`단계 ${n}개를 모두 삭제했습니다`);
};
// 작업 파일 모두 닫기: 탭 하나를 삭제할 때와 같은 API를 파일마다 부른다
async function closeAllDatasets() {
  const ids = S.datasets.map((d) => d.id);
  if (!ids.length) return;
  if (!(await confirmBox(`작업 파일 ${ids.length}개를 모두 닫을까요? 원본 파일과 내보낸 결과는 그대로 남지만, 각 파일의 전처리 단계·캐시·업로드 사본은 삭제되며 되돌릴 수 없습니다. 실행 중인 작업은 중지합니다.`, "모두 닫기"))) return;
  const btn = document.getElementById("btn-close-all"), failed = [];
  btn.disabled = true;
  try {
    await flushPending({ run: false });  // 대기 중인 저장이 삭제된 데이터셋으로 가지 않게 먼저 끝낸다
    for (const j of await get("/jobs")) if (ids.includes(j.dataset_id) && ["queued", "running"].includes(j.status)) await post(`/jobs/${j.id}/cancel`);
    S.active = null;  // 진행 중이던 실행 루프가 화면을 더 건드리지 않게 한다
    for (const id of ids) { try { await del(`/datasets/${id}`); } catch (e) { if (e.status !== 404) failed.push(e.message); } }
    await reloadDatasets();
    toast(failed.length ? `닫지 못한 파일 ${failed.length}개: ${failed[0]}` : `작업 파일 ${ids.length}개를 닫았습니다`);
  } catch (e) { toast(e.message); }
  finally { btn.disabled = false; }
}
ctx.actions.exportStep = (id) => openExport([id]);
ctx.actions.attachHere = (id) => { S.attach = S.attach === id ? null : id; S.selected = id; refreshStatus(); };
ctx.actions.moveStep = (id, d) => {
  const r = moveChain(fullTree(), id, d);
  if (!r) return toast("이 위치로는 옮길 수 없습니다 (맨 위/아래이거나, 분기가 갈라지는 단계 근처입니다)");
  if (apply(r)) commit();
};
ctx.actions.setParam = (id, name, value) => {
  let st = S.pipeline.steps.find((s) => s.id === id);
  if (!st) { // 자동 load를 수정하면 실제 단계로 만든다 (그 load를 부모로 둔 분기도 새 id로 옮긴다)
    const f = fullTree(), i = f.findIndex((s) => s.id === id && s.implicit);
    if (i < 0) return;
    const nid = nextId();
    f[i] = { ...f[i], id: nid, implicit: false, params: defaultParams(S.skillById[f[i].skill]) };
    f.forEach((s) => { if (s.parent === id) s.parent = nid; });
    S.pipeline.steps = compact(f); st = S.pipeline.steps.find((s) => s.id === nid);
  }
  if (value === undefined) delete st.params[name]; else st.params[name] = value;
  remember(`${st.id}:${name}`); snap = structuredClone(S.pipeline.steps);
  S.editSeq++;
  schedulePut();  // 폼은 다시 그리지 않는다 (입력 포커스 유지)
  refreshStatus();
};
ctx.actions.select = (id, scroll) => {
  S.selected = id === "__raw__" ? null : id;
  setActiveNode(id);
  document.querySelectorAll(".card").forEach((c) => c.classList.toggle("selected", c.dataset.stepId === id));
  if (scroll) document.querySelector(`.card[data-step-id="${CSS.escape(id)}"]`)?.scrollIntoView({ behavior: "smooth", block: "start" });
};

// ---- 실행
const running = new Set(), rerun = new Map();  // 데이터셋별로 진행 중인 실행 / 끝난 뒤 다시 돌릴 모드
export async function runNow(mode) {
  if (!S.active) return;
  const id = S.active;
  if (running.has(id)) { rerun.set(id, mode); return; }
  running.add(id);
  const here = () => S.active === id;  // 실행 중 탭을 바꿔도 다른 데이터셋 화면을 건드리지 않는다
  try {
    await flushPending({ run: false });  // 방금 한 편집이 아직 저장 전이면 먼저 저장
    const { job_id } = await post(`/datasets/${id}/run`, { mode });
    if (here()) { S.job = { id: job_id, status: "queued", steps: [] }; refreshStatus(); }
    let j;
    for (;;) {
      j = await get(`/jobs/${job_id}`);
      if (here()) { S.job = j; refreshStatus(); }
      if (["done", "error", "cancelled"].includes(j.status)) break;
      await sleep(400);
    }
    if (here()) applyResults(await get(`/datasets/${id}`));
    if (j.status === "error" && j.error) toast(`오류: ${j.error}`);
  } catch (e) { toast(e.message); }
  finally {
    running.delete(id);
    if (here()) { S.job = null; refreshStatus(); }
    if (rerun.has(id)) { const m = rerun.get(id); rerun.delete(id); if (here()) runNow(m); }
  }
}

// ---- 데이터셋
function renderTabs() {
  const host = document.getElementById("dataset-tabs"); host.replaceChildren();
  document.getElementById("btn-close-all").hidden = !S.datasets.length;
  for (const d of S.datasets) {
    const on = d.id === S.active, item = document.createElement("div");
    item.className = `tab-item${on ? " active" : ""}${d.linked === false ? " unlinked" : ""}`;
    const b = document.createElement("button"); b.type = "button"; b.className = "tab"; b.role = "tab"; b.dataset.datasetId = d.id;
    b.setAttribute("aria-selected", String(on)); b.title = d.source_path;
    const ext = (d.source_path.split(".").pop() || "").slice(0, 7);
    const name = document.createElement("span"); name.className = "tab-name"; name.textContent = (d.linked === false ? "⚠ " : "") + d.name;
    const tag = document.createElement("span"); tag.className = "tab-ext"; tag.textContent = ext;
    b.append(tag, name);
    b.onclick = () => loadDataset(d.id);
    b.ondblclick = () => openDatasetEdit(d.id);
    item.append(b);
    if (on) { const e = document.createElement("button"); e.type = "button"; e.className = "tab-edit"; e.title = "이름 변경 · 삭제 · 다시 연결"; e.textContent = "⋯"; e.onclick = () => openDatasetEdit(d.id); item.append(e); }
    host.append(item);
  }
}
function applyResults(d) { S.outcomes = d.outcomes; S.full = d.full_outcomes || { mode: null, steps: [] }; S.sourceSig = d.source_sig ?? null; }
export async function loadDataset(id, { forceRun = false } = {}) {
  await flushPending({ run: false });  // 떠나는 데이터셋의 대기 중 편집을 잃지 않는다
  const d = await get(`/datasets/${id}`);
  S.active = id; S.dataset = d.dataset; S.linked = d.linked; S.pipeline = d.pipeline; applyResults(d);
  S.selected = null; S.attach = null; S.job = null; resetHistory();
  document.getElementById("cards").replaceChildren();  // 카드·폼은 데이터셋마다 새로 만든다
  renderTabs(); renderStructure();
  // 결과가 없거나 낡았으면(다른 탭에서 실행이 중단됐거나 원본이 바뀜) 샘플을 다시 돌린다. 바뀌지 않은 단계는 캐시라 빠르다
  if (d.linked && S.mode === "sample" && (forceRun || view().some((it) => !it.raw && it.status === "stale"))) runNow("sample");
}
export async function reloadDatasets(selectId) {
  S.datasets = await get("/datasets");
  if (selectId || !S.datasets.some((d) => d.id === S.active)) {
    const id = selectId || S.datasets[0]?.id;
    if (id) return loadDataset(id);
    Object.assign(S, { active: null, dataset: null, pipeline: { version: 1, steps: [] }, selected: null, attach: null, job: null });
    applyResults({ outcomes: { mode: null, steps: [] } }); resetHistory();
    renderTabs(); renderStructure();
  } else renderTabs();
}

// ---- 카드 ↔ 그래프 연동
let observer;
function observeCards() {
  observer?.disconnect();
  observer = new IntersectionObserver((entries) => {
    const best = entries.filter((e) => e.isIntersecting).sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
    if (best) setActiveNode(best.target.dataset.stepId);
  }, { root: document.getElementById("cards"), threshold: [0.1, 0.4, 0.8] });
  document.querySelectorAll("#cards .card").forEach((c) => observer.observe(c));
}

// ---- 시작
async function init() {
  get("/version").then((v) => { document.getElementById("app-version").textContent = "v" + v.version; }).catch(() => {
    // 화면(정적 파일)은 최신인데 서버가 옛 코드로 계속 떠 있으면 이 API가 없다: 조용히 숨기지 말고 알려 준다
    const b = document.getElementById("app-version"); b.textContent = "서버 재시작 필요"; b.title = "화면은 최신 버전인데 서버가 이전 코드로 실행 중입니다. 서버를 껐다가 다시 시작하세요";
  });
  const sel = document.getElementById("theme-select");
  sel.value = document.documentElement.dataset.theme;
  sel.onchange = () => { document.documentElement.dataset.theme = sel.value; localStorage.setItem("prep-theme", sel.value); };
  document.getElementById("btn-clear-all").onclick = () => ctx.actions.clearAll();
  document.getElementById("btn-close-all").onclick = closeAllDatasets;
  document.getElementById("btn-collapse-all").onclick = () => setAllCollapsed(true);
  document.getElementById("btn-expand-all").onclick = () => setAllCollapsed(false);
  document.getElementById("btn-mode").onclick = () => { S.mode = S.mode === "sample" ? "full" : "sample"; refreshStatus(); if (S.mode === "sample") runNow("sample"); };
  document.getElementById("btn-run").onclick = () => runNow(S.mode);
  document.getElementById("btn-cancel-run").onclick = async () => { if (S.job?.id) { try { await post(`/jobs/${S.job.id}/cancel`); } catch (e) { toast(e.message); } } };
  document.addEventListener("keydown", (e) => {  // Ctrl+Z: 입력 칸 밖에서만 (입력 칸에서는 브라우저의 글자 되돌리기)
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.key.toLowerCase() !== "z") return;
    // 글자를 입력하는 칸에서는 브라우저의 글자 되돌리기 (체크박스 등은 이 앱의 되돌리기)
    if (e.target.closest?.("textarea, select, [contenteditable], input:not([type=checkbox]):not([type=radio]):not([type=button])") || document.querySelector("dialog[open]")) return;
    e.preventDefault(); undo();
  });
  document.getElementById("btn-reload-skills").onclick = async () => { try { await loadSkills(true); toast("스킬을 다시 읽었습니다"); } catch (e) { toast(e.message); } };
  const cards = document.getElementById("cards");
  cards.ondragover = (e) => { if (e.dataTransfer.types.includes("text/prep-skill")) e.preventDefault(); };
  cards.ondrop = (e) => {
    const id = e.dataTransfer.getData("text/prep-skill"); if (!id) return;
    e.preventDefault();
    const card = e.target.closest(".card"); let afterId;
    if (card && card.dataset.stepId !== "__raw__") {
      const cid = card.dataset.stepId, r = card.getBoundingClientRect(), it = view().find((x) => x.id === cid);
      afterId = e.clientY > r.top + r.height / 2 || it.parent === "__raw__" ? cid : it.parent;  // 위쪽 절반이면 이 카드 앞(= 부모 뒤)
    }
    ctx.actions.addStep(id, { afterId, branch: false });
  };
  initDialogs({ S, view, toast, reloadDatasets, loadDataset, runNow, refreshStatus, remember });
  await loadSkills();
  await reloadDatasets();
}
async function loadSkills(reload = false) {
  const r = reload ? await post("/skills/reload") : await get("/skills");
  S.skills = r.skills; S.skillById = Object.fromEntries(r.skills.map((s) => [s.id, s]));
  renderPanel(ctx);
  if (Object.keys(r.errors).length) toast("불러오지 못한 스킬: " + Object.keys(r.errors).join(", "));
}
init().catch((e) => toast(e.message));
