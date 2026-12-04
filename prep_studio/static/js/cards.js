import { get } from "./api.js";
import { buildForm } from "./form.js";
import { appendRows, filterColumns, renderTable } from "./table.js";
import { columnDiff, fmtCount } from "./logic.js";

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const NUMS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳";
const STATUS_TEXT = { ok: "완료", error: "오류", running: "실행 중", stale: "대기", blocked: "건너뜀", disabled: "비활성" };
const num = (i) => NUMS[i] || `${i + 1}.`;

function menu(ctx, it) {
  const d = el("details", "menu"), items = el("div", "items");
  d.append(el("summary", "", "⋮"), items);
  const mk = (label, fn) => { const b = el("button", "", label); b.type = "button"; b.onclick = () => { d.open = false; fn(); }; items.append(b); };
  mk("위로", () => ctx.actions.moveStep(it.id, -1)); mk("아래로", () => ctx.actions.moveStep(it.id, 1));
  mk("복제", () => ctx.actions.duplicateStep(it.id)); mk("삭제", () => ctx.actions.removeStep(it.id));
  return d;
}

function buildCard(ctx, it) {
  const a = el("article", "card"); a.dataset.stepId = it.id;
  const head = el("header");
  const title = el("span", "card-title");
  head.append(el("span", "num"), title, el("span", "status-text"));
  if (!it.raw) {
    const tg = el("label", "toggle"), cb = el("input", "enabled"); cb.type = "checkbox";
    cb.onchange = () => ctx.actions.toggleStep(it.id, cb.checked);
    tg.append(cb, document.createTextNode(" 사용"));
    head.append(tg);
    if (!it.implicit) head.append(menu(ctx, it));
  }
  const col = el("button", "collapse", "접기"); col.type = "button";
  col.onclick = () => { a.classList.toggle("collapsed"); col.textContent = a.classList.contains("collapsed") ? "펼치기" : "접기"; };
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
  const parts = [];
  if (o.rows !== null && o.rows !== undefined) parts.push(`${fmtCount(o.rows)}행 × ${o.columns.length}열`);
  if (o.seconds) parts.push(`${o.seconds.toFixed(2)}초`);
  if (o.cached) parts.push("캐시");
  return parts.join(" · ");
}

function refreshOne(ctx, a, it, idx) {
  a.className = `card status-${it.status}${a.classList.contains("collapsed") ? " collapsed" : ""}${it.step && !it.step.enabled ? " disabled-step" : ""}${ctx.S.selected === it.id ? " selected" : ""}`;
  a._title.textContent = it.raw ? `raw · ${it.sub}` : `${it.implicit ? "로드 (자동)" : it.skill?.name || it.step.skill}`;
  a.querySelector(".num").textContent = it.raw ? "▶" : num(idx - 1);
  a.querySelector(".status-text").textContent = STATUS_TEXT[it.status] || "";
  const cb = a.querySelector(".enabled"); if (cb) cb.checked = it.step.enabled;
  const slot = a.querySelector(".form-slot");
  if (!it.raw && it.skill) {
    const sig = JSON.stringify(it.schemaIn) + (it.implicit ? "i" : "");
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
  if (!items.length) { host.append(el("div", "empty", "왼쪽에서 파일을 추가하세요")); return; }
  items.forEach((it, i) => {
    const a = old.get(it.id) && old.get(it.id)._built === it.implicit ? old.get(it.id) : buildCard(ctx, it);
    a._built = it.implicit; a.dataset.stepId = it.id;
    host.append(a);
    refreshOne(ctx, a, it, i);
  });
}

// 구조가 같으면 상태만 갱신 (입력 중인 폼을 다시 그리지 않는다)
export function refreshCards(ctx) {
  const host = document.getElementById("cards"), items = ctx.view();
  const cards = [...host.querySelectorAll(".card")];
  if (cards.length !== items.length || cards.some((c, i) => c.dataset.stepId !== items[i].id)) return renderCards(ctx);
  items.forEach((it, i) => refreshOne(ctx, cards[i], it, i));
}
