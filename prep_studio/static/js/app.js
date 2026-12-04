import { get, post, put } from "./api.js";
import { defaultParams, fmtCount, insertIndex, moveStep as moveSteps, newStepId, withImplicitLoad } from "./logic.js";
import { renderCards, refreshCards } from "./cards.js";
import { renderGraph, setActiveNode } from "./graph.js";
import { renderPanel } from "./panel.js";
import { initDialogs, openDatasetEdit } from "./dialogs.js";

export const S = {
  skills: [], skillById: {}, datasets: [], active: null, dataset: null, linked: true,
  pipeline: { version: 1, steps: [] }, outcomes: { mode: null, steps: [] },
  mode: "sample", selected: null, job: null, dirty: false, running: false, rerun: null, editSeq: 0,
};
const kindOf = (id) => S.skillById[id]?.kind ?? "table";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const basename = (p) => p.split(/[\\/]/).pop();

export function toast(msg, ms = 5000) {
  const t = document.getElementById("toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}

// ---- 화면에 보여줄 단계 목록 (raw + 파이프라인 단계 + 암시적 load)
export function view() {
  if (!S.dataset) return [];
  const byId = new Map((S.outcomes.steps || []).map((o) => [o.step_id, o]));
  const js = S.job ? new Map(S.job.steps.map((s) => [s.id, s])) : null;
  const running = S.job && ["queued", "running"].includes(S.job.status);
  const out = [{ id: "__raw__", raw: true, sub: basename(S.dataset.source_path), status: S.linked ? "ok" : "error", outcome: null, schemaIn: [], prevCols: [] }];
  let pending = true, lastCols = [];
  withImplicitLoad(S.pipeline.steps, kindOf, S.dataset.source_path).forEach((st) => {
    const o = byId.get(st.id) || null;
    let status;
    if (running) {
      const j = js.get(st.id);
      if (j) status = j.status; else if (pending) { status = "running"; pending = false; } else status = "stale";
    } else status = S.dirty || !o ? "stale" : o.status;
    out.push({ id: st.id, step: st, implicit: !!st.implicit, skill: S.skillById[st.skill], status, outcome: o, schemaIn: lastCols, prevCols: lastCols });
    if (o && o.columns?.length) lastCols = o.columns;
  });
  return out;
}
const ctx = { S, view, actions: {} };

export function refreshStatus() {
  const items = view();
  let prevOut = null;
  const nodes = items.map((it, i) => {
    const o = it.outcome;
    const node = { id: it.id, status: it.status, label: it.raw ? "raw" : `${i}. ${it.implicit ? "로드(자동)" : it.skill?.name || it.step.skill}`,
      sub: it.raw ? it.sub : o && o.rows !== null && o.rows !== undefined && it.status !== "stale" ? `${fmtCount(o.rows)}행×${o.columns.length}열` : o?.out_path && it.status !== "stale" ? "텍스트" : "",
      edge: prevOut && prevOut.rows !== null && prevOut.rows !== undefined ? `${fmtCount(prevOut.rows)}×${prevOut.columns.length}` : "" };
    if (o && (o.rows !== null || o.out_path)) prevOut = o;
    return node;
  });
  renderGraph(ctx, nodes);
  setActiveNode(S.selected || "__raw__");
  refreshCards(ctx);
  const badge = document.getElementById("mode-badge");
  badge.textContent = S.outcomes.mode === "sample" ? `샘플 ${fmtCount(S.outcomes.sample_rows)}행` : S.outcomes.mode === "full" ? "전체 실행 결과" : "";
  document.getElementById("btn-mode").textContent = S.mode === "sample" ? "샘플" : "전체";
}

function renderStructure() { renderCards(ctx); refreshStatus(); observeCards(); }

// ---- 파이프라인 편집
let putTimer;
function commit() {
  S.dirty = true; S.editSeq++;
  renderStructure();
  clearTimeout(putTimer);
  putTimer = setTimeout(async () => {
    try { await put(`/datasets/${S.active}/pipeline`, S.pipeline); } catch (e) { toast(e.message); return; }
    if (S.mode === "sample") runNow("sample");
  }, 500);
}
const stepIdx = (id) => S.pipeline.steps.findIndex((s) => s.id === id);

ctx.actions.addStep = (skillId, at) => {
  const sk = S.skillById[skillId], steps = S.pipeline.steps;
  const step = { id: newStepId(steps), skill: skillId, params: defaultParams(sk), enabled: true };
  if (sk.kind === "load" && steps.some((s) => kindOf(s.skill) === "load")) steps.splice(steps.findIndex((s) => kindOf(s.skill) === "load"), 1, step);
  else steps.splice(insertIndex(steps, kindOf, sk.kind, at ?? stepIdx(S.selected)), 0, step);
  S.selected = step.id; commit();
  document.querySelector(`.card[data-step-id="${step.id}"]`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
};
ctx.actions.removeStep = (id) => { S.pipeline.steps.splice(stepIdx(id), 1); if (S.selected === id) S.selected = null; commit(); };
ctx.actions.toggleStep = (id, on) => { const s = S.pipeline.steps.find((x) => x.id === id); if (s) { s.enabled = on; commit(); } };
ctx.actions.duplicateStep = (id) => {
  const i = stepIdx(id), s = S.pipeline.steps[i];
  if (kindOf(s.skill) === "load") return toast("load 스킬은 하나만 쓸 수 있습니다");
  S.pipeline.steps.splice(i + 1, 0, { ...structuredClone(s), id: newStepId(S.pipeline.steps) }); commit();
};
ctx.actions.moveStep = (id, d) => {
  const r = moveSteps(S.pipeline.steps, kindOf, stepIdx(id), d);
  if (!r) return toast("이 위치로는 옮길 수 없습니다 (순서: 텍스트 → 로드 → 표)");
  S.pipeline.steps = r; commit();
};
ctx.actions.setParam = (id, name, value) => {
  let st = S.pipeline.steps.find((s) => s.id === id);
  if (!st) { // 자동 load를 수정하면 실제 단계로 만든다
    const imp = withImplicitLoad(S.pipeline.steps, kindOf, S.dataset.source_path).find((s) => s.id === id && s.implicit);
    if (!imp) return;
    st = { id: newStepId(S.pipeline.steps), skill: imp.skill, params: defaultParams(S.skillById[imp.skill]), enabled: true };
    S.pipeline.steps.splice(S.pipeline.steps.findIndex((s) => kindOf(s.skill) === "table") < 0 ? S.pipeline.steps.length : S.pipeline.steps.findIndex((s) => kindOf(s.skill) === "table"), 0, st);
  }
  if (value === undefined) delete st.params[name]; else st.params[name] = value;
  S.dirty = true; S.editSeq++;
  clearTimeout(putTimer);
  putTimer = setTimeout(async () => {  // 폼은 다시 그리지 않는다 (입력 포커스 유지)
    try { await put(`/datasets/${S.active}/pipeline`, S.pipeline); } catch (e) { toast(e.message); return; }
    refreshStatus();
    if (S.mode === "sample") runNow("sample");
  }, 500);
  refreshStatus();
};
ctx.actions.select = (id, scroll) => {
  S.selected = id === "__raw__" ? null : id;
  setActiveNode(id);
  document.querySelectorAll(".card").forEach((c) => c.classList.toggle("selected", c.dataset.stepId === id));
  if (scroll) document.querySelector(`.card[data-step-id="${CSS.escape(id)}"]`)?.scrollIntoView({ behavior: "smooth", block: "start" });
};

// ---- 실행
export async function runNow(mode) {
  if (!S.active) return;
  if (S.running) { S.rerun = mode; return; }
  S.running = true;
  const seq = S.editSeq;
  try {
    const { job_id } = await post(`/datasets/${S.active}/run`, { mode });
    S.job = { status: "queued", steps: [] }; refreshStatus();
    let j;
    for (;;) {
      j = await get(`/jobs/${job_id}`); S.job = j; refreshStatus();
      if (["done", "error", "cancelled"].includes(j.status)) break;
      await sleep(400);
    }
    S.outcomes = (await get(`/datasets/${S.active}`)).outcomes;
    S.dirty = S.editSeq !== seq;
    if (j.status === "error" && j.error) toast(`오류: ${j.error}`);
  } catch (e) { toast(e.message); }
  finally { S.running = false; S.job = null; refreshStatus(); if (S.rerun) { const m = S.rerun; S.rerun = null; runNow(m); } }
}

// ---- 데이터셋
function renderTabs() {
  const host = document.getElementById("dataset-tabs"); host.replaceChildren();
  for (const d of S.datasets) {
    const b = document.createElement("button"); b.type = "button"; b.className = "tab"; b.role = "tab"; b.dataset.datasetId = d.id;
    b.setAttribute("aria-selected", String(d.id === S.active)); b.textContent = (d.linked === false ? "⚠ " : "") + d.name; b.title = d.source_path;
    b.onclick = () => loadDataset(d.id);
    b.ondblclick = () => openDatasetEdit(d.id);
    host.append(b);
    if (d.id === S.active) { const e = document.createElement("button"); e.type = "button"; e.className = "tab-edit"; e.title = "이름 변경 · 삭제 · 다시 연결"; e.textContent = "⋯"; e.onclick = () => openDatasetEdit(d.id); host.append(e); }
  }
}
export async function loadDataset(id, { forceRun = false } = {}) {
  const d = await get(`/datasets/${id}`);
  S.active = id; S.dataset = d.dataset; S.linked = d.linked; S.pipeline = d.pipeline; S.outcomes = d.outcomes;
  S.selected = null; S.dirty = false; S.job = null;
  renderTabs(); renderStructure();
  if ((forceRun || !d.outcomes.steps.length) && d.linked && S.mode === "sample") runNow("sample");
}
export async function reloadDatasets(selectId) {
  S.datasets = await get("/datasets");
  if (selectId || !S.datasets.some((d) => d.id === S.active)) {
    const id = selectId || S.datasets[0]?.id;
    if (id) return loadDataset(id);
    S.active = null; S.dataset = null; renderTabs(); renderStructure();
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
  const saved = localStorage.getItem("prep-theme"); if (saved) document.documentElement.dataset.theme = saved;
  document.getElementById("btn-theme").onclick = () => {
    const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = t; localStorage.setItem("prep-theme", t);
  };
  document.getElementById("btn-mode").onclick = () => { S.mode = S.mode === "sample" ? "full" : "sample"; refreshStatus(); if (S.mode === "sample") runNow("sample"); };
  document.getElementById("btn-run").onclick = () => runNow(S.mode);
  document.getElementById("btn-reload-skills").onclick = async () => { try { await loadSkills(true); toast("스킬을 다시 읽었습니다"); } catch (e) { toast(e.message); } };
  const cards = document.getElementById("cards");
  cards.ondragover = (e) => { if (e.dataTransfer.types.includes("text/prep-skill")) e.preventDefault(); };
  cards.ondrop = (e) => {
    const id = e.dataTransfer.getData("text/prep-skill"); if (!id) return;
    e.preventDefault();
    const card = e.target.closest(".card"); let at;
    if (card) { const i = stepIdx(card.dataset.stepId), r = card.getBoundingClientRect(); if (i >= 0) at = e.clientY > r.top + r.height / 2 ? i : i - 1; }
    ctx.actions.addStep(id, at);
  };
  initDialogs({ S, toast, reloadDatasets, loadDataset, runNow });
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
