import { get } from "./api.js";
import { buildForm } from "./form.js";
import { appendRows, filterColumns, renderTable } from "./table.js";
import { columnDiff, fmtCount, formSig, planCollapse } from "./logic.js";

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const NUMS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳";
const STATUS_TEXT = { ok: "완료", error: "오류", running: "실행 중", stale: "대기", blocked: "건너뜀", disabled: "비활성" };
const num = (i) => NUMS[i] || `${i + 1}.`;

function menu(ctx, it) {
  const d = el("details", "menu"), items = el("div", "items");
  d.append(el("summary", "", "⋮"), items);
  const mk = (label, fn, title) => { const b = el("button", "", label); b.type = "button"; if (title) b.title = title; b.onclick = () => { d.open = false; fn(); }; items.append(b); };
  if (!it.implicit) { mk("위로", () => ctx.actions.moveStep(it.id, -1)); mk("아래로", () => ctx.actions.moveStep(it.id, 1)); mk("복제", () => ctx.actions.duplicateStep(it.id), "이 단계 바로 뒤에 같은 단계를 한 번 더 (직렬)"); }
  if (it.skill?.kind === "table") mk("분기로 복제", () => ctx.actions.branchStep(it.id), "같은 입력에서 갈라지는 병렬 분기로 복제합니다 (파라미터만 바꿔 비교할 때)");
  if (it.skill?.kind !== "text") mk("여기서 분기 추가", () => ctx.actions.attachHere(it.id), "다음에 고른 스킬을 이 단계에서 갈라지는 새 분기로 추가합니다");
  return d;
}

// 파일(dataset)별 카드 접기 상태: { [datasetId]: { ids, c } } — 탭을 오가거나 새로고침해도 유지
const KEY = "prep-card-collapse";
let store; try { store = JSON.parse(localStorage.getItem(KEY)) || {}; } catch { store = {}; }
let curDs = null;
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(store)); } catch { /* 저장 실패는 무시 (이번 세션만 유지) */ } };
function paint(a, on) { a.classList.toggle("collapsed", on); a.querySelector(".collapse").textContent = on ? "펼치기" : "접기"; }
function setCollapsed(a, on) { paint(a, on); if (store[curDs]) { store[curDs].c[a.dataset.stepId] = on; save(); } }
export function setAllCollapsed(on) { document.querySelectorAll("#cards .card").forEach((a) => setCollapsed(a, on)); }

function buildCard(ctx, it) {
  const a = el("article", "card"); a.dataset.stepId = it.id;
  const head = el("header");
  const title = el("span", "card-title");
  head.append(el("span", "lane-dot"), el("span", "num"), el("span", "branch-tag"), title);
  if (!it.raw && !it.implicit) {  // 번호·제목 바로 오른쪽의 삭제 버튼 (자동 로드와 raw는 지울 수 없다)
    const rm = el("button", "remove", "삭제"); rm.type = "button"; rm.title = "이 단계를 삭제합니다 (뒤따르는 단계는 이 단계의 부모에 이어 붙습니다)";
    rm.onclick = () => ctx.actions.removeStep(it.id);
    head.append(rm);
  }
  head.append(el("span", "spacer"), el("span", "status-text"));
  if (!it.raw) {
    const tg = el("label", "toggle"), cb = el("input", "enabled"); cb.type = "checkbox";
    cb.onchange = () => ctx.actions.toggleStep(it.id, cb.checked);
    tg.append(cb, document.createTextNode(" 사용"));
    head.append(tg, menu(ctx, it));
  }
  if (!it.raw) {
    const sv = el("button", "save", "저장"); sv.type = "button"; sv.onclick = () => ctx.actions.exportStep(it.id);
    head.append(sv);
  }
  const col = el("button", "collapse", "접기"); col.type = "button";
  col.onclick = () => setCollapsed(a, !a.classList.contains("collapsed"));
  head.append(col);
  head.addEventListener("click", (e) => { if (!e.target.closest("button, input, summary, label")) ctx.actions.select(it.id, false); });
  const body = el("div", "body");
  body.append(el("div", "form-slot"), el("div", "summary"), el("ul", "warnings"), el("div", "error"), el("div", "preview"));
  a.append(head, body);
  a._title = title;
  return a;
}

function summaryText(it) {
  if (it.raw) return "원본 파일 (읽기 전용)";
  const o = it.outcome;
  if (it.status === "running") return "실행 중…";
  if (!o) return "아직 실행하지 않았습니다";
  const parts = it.status === "stale" ? ["이전 실행 결과 (설정이 바뀌어 다시 실행 필요)"] : [];
  if (o.rows !== null && o.rows !== undefined) {
    const d = it.prevRows === null || it.prevRows === undefined ? 0 : o.rows - it.prevRows;  // 입력 대비 행 증감 (필터·조인·중복 제거를 한눈에)
    parts.push(`${fmtCount(o.rows)}행${d ? ` (${d > 0 ? "+" : "−"}${fmtCount(Math.abs(d))})` : ""} × ${o.columns.length}열`);
  }
  if (o.seconds) parts.push(`${o.seconds.toFixed(2)}초`);
  if (o.cached) parts.push("캐시");
  return parts.join(" · ");
}

function refreshOne(ctx, a, it, idx) {
  a.className = `card status-${it.status}${a.classList.contains("collapsed") ? " collapsed" : ""}${it.step && !it.step.enabled ? " disabled-step" : ""}${ctx.S.selected === it.id ? " selected" : ""}${ctx.S.attach === it.id ? " attach-target" : ""}`;
  a.style.setProperty("--bd", it.bdepth);
  a.style.setProperty("--lane", it.hue >= 0 ? `var(--lane${it.hue % 6})` : "transparent");
  a.querySelector(".lane-dot").hidden = it.hue < 0;
  const tag = a.querySelector(".branch-tag");
  tag.textContent = it.branch ? `분기 ${it.branch}` : ""; tag.title = it.branch && it.fork ? `${num(it.fork - 1)}에서 갈라진 분기 ${it.branch}` : "";
  a._title.textContent = it.raw ? `raw · ${it.sub}` : `${it.implicit ? "로드 (자동)" : it.skill?.name || it.step.skill}`;
  const n = a.querySelector(".num"); n.textContent = it.raw ? "▶" : num(idx - 1); n.title = it.raw ? "" : `단계 id: ${it.id} (일괄 적용 결과 파일명에 쓰입니다)`;
  a.querySelector(".status-text").textContent = STATUS_TEXT[it.status] || "";
  const cb = a.querySelector(".enabled"); if (cb) cb.checked = it.step.enabled;
  const sv = a.querySelector(".save");
  if (sv) {  // 이 카드의 결과 표를 바로 저장: 표 결과가 있을 때만
    // 전체 실행이 필요할 뿐이면 눌러서 창에서 바로 전체 실행할 수 있게 둔다
    const why = it.exportWhy;
    sv.disabled = !!why && !it.needsFull; sv.title = why ? `${it.needsFull ? "먼저 전체 실행이 필요합니다" : "저장할 수 없음"}: ${why}` : "이 단계의 마지막 전체 실행 결과 표를 파일로 저장 (형식·폴더·이름을 정합니다)";
  }
  const slot = a.querySelector(".form-slot");
  if (!it.raw && it.skill) {
    const sig = formSig(ctx.S.active, it);
    if (a._sig !== sig && !slot.contains(document.activeElement)) {
      a._sig = sig;
      slot.replaceChildren(buildForm(it.skill, it.step.params, it.schemaIn, (n, v) => ctx.actions.setParam(it.id, n, v)));
    }
  }
  const sum = a.querySelector(".summary"); sum.replaceChildren(document.createTextNode(summaryText(it)));
  const o = it.outcome;
  if (o && o.columns?.length && it.prevCols.length) {
    const d = columnDiff(it.prevCols, o.columns);
    d.added.forEach((c) => sum.append(el("span", "chip add", `+${c}`)));
    d.changed.forEach((c) => sum.append(el("span", "chip chg", `~${c}`)));
    d.removed.forEach((c) => sum.append(el("span", "chip del", `−${c}`)));
  }
  const w = a.querySelector(".warnings"); w.replaceChildren(...((o && it.status !== "stale" ? o.warnings : []) || []).map((t) => el("li", "", t)));
  a.querySelector(".error").textContent = it.status === "error" && o?.error ? o.error : "";
  if (it.raw) loadRaw(ctx, a); else if (o && (it.status === "ok" || it.status === "disabled") && o.out_path) loadPreview(ctx, a, it);
  else if (it.status === "error" || it.status === "blocked") { a._pkey = null; a.querySelector(".preview").replaceChildren(); }
}

async function loadRaw(ctx, a) {
  const key = ctx.S.active + "|" + ctx.S.dataset.source_path;
  if (a._pkey === key) return;
  a._pkey = key;
  const box = a.querySelector(".preview"); box.textContent = "불러오는 중…";
  try { show(box, await get(`/datasets/${ctx.S.active}/raw`), {}, ctx, null); } catch (e) { box.textContent = e.message; }
}

async function loadPreview(ctx, a, it) {
  const key = it.outcome.cache_key + "|" + it.outcome.out_path;
  if (a._pkey === key) return;
  a._pkey = key;
  const box = a.querySelector(".preview"); box.textContent = "불러오는 중…";
  try { show(box, await get(`/datasets/${ctx.S.active}/steps/${it.id}/preview`), columnDiff(it.prevCols, it.outcome.columns), ctx, it); }
  catch (e) { box.textContent = e.message; }
}

function show(box, data, mark, ctx, it) {
  box.replaceChildren();
  if (data.kind === "text") { const pre = el("pre", "", data.lines.join("\n")); box.append(pre); return; }
  const tools = el("div", "preview-tools"), q = el("input"), more = el("button", "", "더 보기"), info = el("span");
  q.type = "search"; q.placeholder = "컬럼 검색"; q.hidden = data.total_columns < 8; more.type = "button";
  const tbl = renderTable(data, mark), t = tbl.querySelector("table");
  const upd = () => { const n = t.tBodies[0].rows.length; info.textContent = `${fmtCount(n)} / ${fmtCount(data.total_rows)}행` + (data.total_columns > data.columns.length ? ` · 컬럼 ${data.columns.length}/${data.total_columns}개만 표시` : ""); more.hidden = n >= data.total_rows; };
  q.oninput = () => filterColumns(t, q.value);
  more.onclick = async () => {
    const off = t.tBodies[0].rows.length;
    const url = it ? `/datasets/${ctx.S.active}/steps/${it.id}/preview?offset=${off}` : null;
    if (!url) return;
    appendRows(t, await get(url)); filterColumns(t, q.value); upd();
  };
  more.hidden = !it;
  tools.append(q, info, more); box.append(tools, tbl); upd();
  if (!it) more.hidden = true;
}

export function renderCards(ctx) {
  const host = document.getElementById("cards"), items = ctx.view();
  const old = new Map([...host.querySelectorAll(".card")].map((c) => [c.dataset.stepId, c]));
  host.replaceChildren();
  if (!items.length) { host.append(el("div", "empty", "위쪽 '＋ 파일 추가'로 데이터 파일을 여세요")); return; }
  curDs = ctx.S.active;
  const plan = store[curDs] = planCollapse(store[curDs], items.map((it) => it.id), items.filter((it) => !it.raw && !it.implicit).length);
  save();
  items.forEach((it, i) => {
    const a = old.get(it.id) && old.get(it.id)._built === it.implicit ? old.get(it.id) : buildCard(ctx, it);
    a._built = it.implicit; a.dataset.stepId = it.id;
    host.append(a);
    refreshOne(ctx, a, it, i);
    paint(a, plan.c[it.id]);
  });
}

// 구조가 같으면 상태만 갱신 (입력 중인 폼을 다시 그리지 않는다)
export function refreshCards(ctx) {
  const host = document.getElementById("cards"), items = ctx.view();
  const cards = [...host.querySelectorAll(".card")];
  if (cards.length !== items.length || cards.some((c, i) => c.dataset.stepId !== items[i].id)) return renderCards(ctx);
  items.forEach((it, i) => refreshOne(ctx, cards[i], it, i));
}
