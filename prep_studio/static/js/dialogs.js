import { api, del, get, patch, post, put } from "./api.js";
import { fmtCount } from "./logic.js";

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const btn = (label, fn, cls = "") => { const b = el("button", cls, label); b.type = "button"; b.onclick = fn; return b; };
const fmtBytes = (n) => (n < 1024 ? `${n} B` : n < 1 << 20 ? `${(n / 1024).toFixed(1)} KB` : n < 1 << 30 ? `${(n / (1 << 20)).toFixed(1)} MB` : `${(n / (1 << 30)).toFixed(2)} GB`);
let X; // app.js가 넘겨주는 { S, toast, reloadDatasets, loadDataset, runNow, getPipeline }

export function modal(title, build) {
  const d = el("dialog"); d.append(el("h2", "", title));
  const close = () => { d.close(); d.remove(); };
  d.addEventListener("cancel", () => setTimeout(() => d.remove(), 0));
  document.body.append(d);
  build(d, close);
  d.showModal();
  return { dialog: d, close };
}
export const confirmBox = (msg, ok = "확인") => new Promise((res) => modal("확인", (d, close) => {
  d.append(el("p", "", msg));
  const a = el("div", "actions");
  a.append(btn("취소", () => { close(); res(false); }), btn(ok, () => { close(); res(true); }, "primary"));
  d.append(a);
  d.addEventListener("close", () => res(false));
}));

// ---- 파일 추가
function openAddFile() {
  modal("데이터 파일 추가", (d, close) => {
    const add = async (path) => {
      try { const ds = await post("/datasets", { path }); close(); await X.reloadDatasets(ds.id); } catch (e) { X.toast(e.message); }
    };
    const row = el("div", "row"), path = el("input"); path.type = "text"; path.placeholder = "/절대/경로/data.csv"; path.id = "add-path";
    path.onkeydown = (e) => { if (e.key === "Enter" && path.value.trim()) add(path.value.trim()); };
    row.append(path, btn("연결", () => path.value.trim() && add(path.value.trim()), "primary"));
    const hint = el("p", "hint", "파일은 복사하지 않고 그 자리에서 읽습니다 (원본은 수정되지 않습니다). 지원: csv · tsv · parquet · json · log · xlsx");
    const br = el("div", "browser"), cur = el("div", "cur");
    const go = async (p) => {
      try {
        const r = await get("/browse" + (p ? `?path=${encodeURIComponent(p)}` : ""));
        br.replaceChildren(cur); cur.textContent = r.path;
        if (r.parent) br.append(btn("📁 ..", () => go(r.parent)));
        for (const e of r.entries) {
          const full = r.path.replace(/[\\/]$/, "") + (r.path.includes("\\") ? "\\" : "/") + e.name;
          br.append(e.is_dir ? btn(`📁 ${e.name}`, () => go(full)) : btn(`${e.name}  (${fmtBytes(e.size)})`, () => { path.value = full; }));
        }
      } catch (e) { X.toast(e.message); }
    };
    const dropText = "여러 파일을 이 창에 한 번에 끌어다 놓으면 모두 추가합니다 (업로드 사본 생성, 큰 파일은 위의 경로 연결을 권장)";
    const drop = el("div", "dropzone", dropText);
    let uploading = false;
    d.ondragover = (e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); drop.classList.add("over"); } };
    d.ondragleave = (e) => { if (!d.contains(e.relatedTarget)) drop.classList.remove("over"); };
    d.ondrop = async (e) => {
      if (!e.dataTransfer.types.includes("Files")) return;
      e.preventDefault(); drop.classList.remove("over");
      if (uploading) return X.toast("업로드가 끝난 뒤 다시 놓아 주세요");
      const files = [...e.dataTransfer.files], failed = [];  // await 뒤에는 브라우저가 dataTransfer를 비울 수 있어 먼저 복사한다
      let last;
      uploading = true;
      for (const [i, f] of files.entries()) {
        drop.textContent = `업로드 중 ${i + 1}/${files.length}: ${f.name}`;
        const fd = new FormData(); fd.append("file", f);
        try { const r = await fetch("/api/datasets/upload", { method: "POST", body: fd }); if (!r.ok) throw new Error((await r.json()).detail); last = await r.json(); }
        catch (err) { failed.push(`${f.name}: ${err.message}`); }
      }
      uploading = false; drop.textContent = dropText;
      try { if (last) { close(); await X.reloadDatasets(last.id); } } catch (err) { failed.push(err.message); }
      if (failed.length) X.toast(`추가하지 못한 파일 ${failed.length}개 — ${failed.join(" / ")}`, 10000);
    };
    const rec = el("div", "browser"); rec.hidden = true;
    get("/recent").then((r) => { if (r.length) { rec.hidden = false; rec.append(el("div", "cur", "최근 파일")); r.slice(0, 8).forEach((x) => rec.append(btn(`${x.name} — ${x.path}`, () => add(x.path)))); } });
    const a = el("div", "actions"); a.append(btn("닫기", close));
    d.append(row, hint, br, drop, rec, a);
    go(null);
  });
}

// ---- 데이터셋 탭 편집 (이름 변경·삭제·다시 연결)
export function openDatasetEdit(id) {
  const ds = X.S.datasets.find((d) => d.id === id); if (!ds) return;
  modal(`데이터셋: ${ds.name}`, (d, close) => {
    const r1 = el("div", "row"), name = el("input"); name.type = "text"; name.value = ds.name; name.id = "ds-name";
    r1.append(el("label", "", "이름"), name, btn("저장", async () => { try { await patch(`/datasets/${id}`, { name: name.value }); close(); await X.reloadDatasets(); } catch (e) { X.toast(e.message); } }, "primary"));
    const r2 = el("div", "row"), np = el("input"); np.type = "text"; np.value = ds.source_path;
    r2.append(el("label", "", "원본 경로"), np, btn("다시 연결", async () => { try { await post(`/datasets/${id}/relink`, { path: np.value }); close(); await X.loadDataset(id); await X.reloadDatasets(id); } catch (e) { X.toast(e.message); } }));
    if (!ds.linked) d.append(el("p", "err-text", "원본 파일을 찾을 수 없습니다. 새 경로로 다시 연결하세요."));
    const a = el("div", "actions");
    a.append(btn("삭제", async () => {
      if (!(await confirmBox(`'${ds.name}'을(를) 목록에서 삭제할까요? 원본 파일은 그대로 남고, 이 파일의 단계 캐시는 함께 지웁니다.`, "삭제"))) return;
      try { await del(`/datasets/${id}`); close(); await X.reloadDatasets(); } catch (e) { X.toast(e.message); }
    }), btn("닫기", close));
    d.append(r1, r2, a);
  });
}

// ---- 일괄 적용
function openBatch() {
  const src = X.S.dataset; if (!src) return X.toast("먼저 데이터셋을 선택하세요");
  modal(`일괄 적용 — '${src.name}'의 파이프라인`, (d, close) => {
    const ta = el("textarea"); ta.id = "batch-targets"; ta.placeholder = "한 줄에 파일 하나. 와일드카드 가능: /data/run_*.csv";
    const res = el("div"), actions = el("div", "actions");
    let checked = false;
    const targets = () => ta.value.split("\n").map((s) => s.trim()).filter(Boolean);
    const pre = btn("사전 검사", async () => {
      if (!targets().length) return X.toast("대상 파일을 입력하세요");
      res.textContent = "검사 중…";
      try {
        const rows = await post("/batch/preflight", { source_dataset_id: src.id, targets: targets() });
        const t = el("table", "plain"); t.id = "preflight-table";
        t.innerHTML = "<thead><tr><th>파일</th><th>결과</th><th>사유</th></tr></thead>";
        const tb = el("tbody");
        rows.forEach((r) => { const tr = el("tr", r.ok ? "ok" : "bad"); tr.append(el("td", "", r.path), el("td", r.ok ? "ok-text" : "err-text", r.ok ? "통과" : "실패"), el("td", "", r.error ? (r.step_id ? `${r.step_id}: ` : "") + r.error : "")); tb.append(tr); });
        t.append(tb); res.replaceChildren(t, el("p", "hint", `${rows.filter((r) => r.ok).length}/${rows.length}개 통과 — 실패한 파일은 실행 시에도 실패로 기록됩니다.`));
        checked = true; go1.disabled = go2.disabled = !rows.length;
      } catch (e) { res.textContent = ""; X.toast(e.message); }
    });
    const submit = async (action) => {
      try {
        const { job_id } = await post("/batch", { source_dataset_id: src.id, targets: targets(), action });
        close(); await X.reloadDatasets(); openJobs(job_id);
      } catch (e) { X.toast(e.message); }
    };
    const go1 = btn("복사만", () => submit("copy")), go2 = btn("복사 후 실행", () => submit("copy_run"), "primary");
    go1.id = "batch-copy"; go2.id = "batch-run"; go1.disabled = go2.disabled = true;
    ta.oninput = () => { go1.disabled = go2.disabled = true; checked = false; };
    const prow = el("div", "row"); prow.append(pre);
    d.append(el("p", "hint", "현재 데이터셋의 파이프라인을 대상 파일 각각의 새 데이터셋으로 복사합니다. '복사만'은 단계를 복사해 파일별로 따로 조정할 수 있게 하고, '복사 후 실행'은 전체 행을 실행해 결과를 저장합니다."), ta, prow, res); actions.append(btn("닫기", close), go1, go2); d.append(actions);
  });
}

// ---- 작업 서랍 (폴링 1초)
let drawerTimer = null, focusJob = null;
export function openJobs(jobId) {
  focusJob = jobId || null;
  const dr = document.getElementById("jobs-drawer");
  dr.hidden = false; renderJobs(); clearInterval(drawerTimer); drawerTimer = setInterval(renderJobs, 1000);
}
function closeJobs() { document.getElementById("jobs-drawer").hidden = true; clearInterval(drawerTimer); }
const STAT = { queued: "대기", running: "실행 중", done: "완료", error: "오류", cancelled: "취소됨" };
async function renderJobs() {
  const dr = document.getElementById("jobs-drawer"); if (dr.hidden) return;
  let jobs;
  try { jobs = (await get("/jobs")).filter((j) => j.kind === "batch" || (j.mode === "full" && !j.parent)).slice(0, 30); } catch { return; }
  const box = el("div");
  const head = el("div", "row"); head.append(el("strong", "", "작업"), btn("닫기", closeJobs)); box.append(head);
  if (!jobs.length) box.append(el("p", "hint", "아직 작업이 없습니다"));
  for (const j of jobs) {
    const c = el("div", "job"); c.dataset.jobId = j.id;
    const live = ["queued", "running"].includes(j.status);
    const title = el("div", "", `${j.kind === "batch" ? "일괄" : "실행"} · ${STAT[j.status] || j.status}${j.mode ? ` (${j.mode === "full" ? "전체" : "샘플"})` : ""}`);
    if (j.warnings) title.append(" ", el("span", "chip", `⚠ ${j.warnings}`));
    c.append(title);
    if (j.kind === "batch") {
      const n = (j.children || []).length, k = j.counts || {};
      const fin = (k.done || 0) + (k.error || 0) + (k.cancelled || 0);
      if (n) { const p = el("progress"); p.max = n; p.value = fin; c.append(p); }
      c.append(el("div", "batch-counts", n ? `${k.done || 0} done · ${k.error || 0} error${k.cancelled ? ` · ${k.cancelled} cancelled` : ""} / ${n}` : `${(j.datasets || []).length}개 복사됨 (실행 안 함)`));
      for (const kj of j.kids || []) {  // 서버가 자식 상태를 함께 준다 (자식마다 따로 묻지 않음)
        const nm = X.S.datasets.find((d) => d.id === kj.dataset_id)?.name || kj.dataset_id;
        const r = el("div", kj.status === "error" ? "err-text" : "", `${nm}: ${STAT[kj.status] || kj.status}${kj.error ? ` — ${kj.error}` : ""}${kj.outputs?.length ? ` → ${kj.outputs.join(", ")}` : ""}`);
        r.className += " kid"; c.append(r);
      }
      for (const s of j.skipped || []) c.append(el("div", "err-text kid", `${s.path}: ${s.error}`));
    } else {
      if (j.error) c.append(el("div", "err-text", j.error));
    }
    if (live) c.append(btn("취소", async () => { await post(`/jobs/${j.id}/cancel`); renderJobs(); }));
    if (j.id === focusJob) c.style.borderColor = "var(--accent)";
    box.append(c);
  }
  dr.replaceChildren(...box.childNodes);
}

// ---- 내보내기
// 현재 탭의 모든 카드를 한 줄씩 보여 주고, 체크한 카드마다 형식·폴더·이름을 정해 저장한다.
// 카드의 '저장' 버튼은 그 카드만 체크된 채로 이 창을 연다.
export function openExport(preselect) {
  const S = X.S; if (!S.dataset) return X.toast("먼저 데이터셋을 선택하세요");
  const datasetId = S.active, expectedFinishedAt = S.full.finished_at;
  // 내보내기는 마지막 '전체 실행' 결과를 쓴다 (샘플 실행이 그 뒤에 있었어도). 그 뒤 바뀐 단계는 다시 전체 실행해야 한다
  const rows = X.view().map((it, i) => ({ it, i, o: it.fullOutcome, reason: it.exportWhy })).filter(({ it }) => !it.raw);
  const ok = rows.filter((r) => !r.reason);
  const want = new Set(Array.isArray(preselect) && preselect.length ? preselect : ok.length ? [ok.at(-1).it.id] : []);
  const stem = S.dataset.source_path.split(/[\\/]/).pop().replace(/\.[^.]+$/, "");
  const rerun = async (close) => { close(); await X.runNow("full"); if (X.S.full.mode === "full") openExport([...want]); };
  const m = modal("내보내기", (d, close) => {
    if (S.full.mode !== "full") {
      d.append(el("p", "", "내보내기는 전체 행 실행 결과만 저장합니다. 아직 전체 실행을 하지 않았습니다."));
      const a = el("div", "actions");
      a.append(btn("닫기", close), btn("전체 실행 후 다시 열기", () => rerun(close), "primary"));
      return d.append(a);
    }
    const outdated = rows.filter((r) => r.it.needsFull).length;
    if (outdated) d.append(el("p", "hint", `전체 실행 뒤 설정이나 원본이 바뀐 단계 ${outdated}개는 다시 전체 실행해야 내보낼 수 있습니다.`));
    const grid = el("div", "export-grid"); grid.id = "export-grid";
    const all = el("input"); all.type = "checkbox"; all.id = "export-all"; all.title = "모두 선택/해제";
    grid.append(all, el("div", "head", "단계 (체크하면 오른쪽 칸을 설정할 수 있습니다)"), el("div", "head", "형식"), el("div", "head", "폴더"), el("div", "head", "이름"));
    const R = rows.map((r) => {
      const { it, i, o } = r, cb = el("input"); cb.type = "checkbox"; cb.dataset.stepId = it.id; cb.disabled = !!r.reason; cb.checked = !r.reason && want.has(it.id);
      const label = el("label", "export-label" + (r.reason ? " off" : "")); cb.id = `export-cb-${it.id}`; label.htmlFor = cb.id;
      const name = `${i}. ${it.implicit ? "로드(자동)" : it.skill?.name || it.step.skill}`;
      label.append(el("strong", "", name));
      if (it.branch) label.append(el("span", "branch-tag", `분기 ${it.branch}`));
      label.append(el("span", "hint", r.reason ? ` ${r.reason}` : ` ${fmtCount(o.rows)}행 × ${o.columns.length}열 · ${it.id}${o.status === "disabled" ? " · 비활성 단계: 앞 단계와 같은 표" : ""}`));
      const fmt = el("select"); ["parquet", "csv"].forEach((f) => { const op = el("option", "", f); op.value = f; fmt.append(op); });
      const dir = el("input"); dir.type = "text"; dir.placeholder = "기본: workspace/outputs/…";
      const nm = el("input"); nm.type = "text"; nm.value = `${stem}.${it.id}`; nm.title = "저장 파일은 <이름>.prep.<형식> 으로 만들어집니다";
      const msg = el("div", "export-msg"); msg.dataset.stepId = it.id;
      const sync = () => { [fmt, dir, nm].forEach((x) => { x.disabled = !cb.checked; }); };
      cb.onchange = () => { sync(); count(); }; sync();
      grid.append(cb, label, fmt, dir, nm, msg);
      return { it, cb, fmt, dir, nm, msg, r, sync };
    });
    const go = el("button", "primary"); go.type = "button";
    const count = () => { const n = R.filter((x) => x.cb.checked).length; go.textContent = `선택한 ${n}개 내보내기`; go.disabled = !n; all.checked = n > 0 && n === ok.length; };
    all.onchange = () => { const on = all.checked; R.forEach((x) => { if (!x.r.reason) { x.cb.checked = on; x.sync(); } }); count(); };  // on을 먼저 잡아 둔다: count()가 all을 다시 계산하므로
    // 한꺼번에 설정: 체크된 줄 전부에 같은 형식·폴더를 채운다
    const bulk = el("div", "row"), bf = el("select"), bd = el("input");
    ["parquet", "csv"].forEach((f) => { const op = el("option", "", f); op.value = f; bf.append(op); });
    bd.type = "text"; bd.placeholder = "폴더 (비우면 기본)"; bd.id = "export-bulk-dir";
    bulk.append(el("label", "", "선택한 줄 모두에"), bf, bd, btn("형식·폴더 적용", () => R.forEach((x) => { if (x.cb.checked) { x.fmt.value = bf.value; x.dir.value = bd.value; } })));
    const run = async (x, overwrite) => {
      x.msg.className = "export-msg"; x.msg.textContent = "저장 중…";
      try {
        const r = await post(`/datasets/${datasetId}/export`, { step_id: x.it.id, expected_finished_at: expectedFinishedAt, format: x.fmt.value, dir: x.dir.value || null, name: x.nm.value || null, overwrite });
        x.msg.className = "export-msg ok-text"; x.msg.textContent = `저장됨: ${r.data_path}`; return true;
      } catch (e) {
        x.msg.className = "export-msg err-text"; x.msg.textContent = e.message;
        if (e.status === 409 && !overwrite) x.msg.append(" ", btn("덮어쓰기", async () => { await run(x, true); }));
        return false;
      }
    };
    go.onclick = async () => {
      const sel = R.filter((x) => x.cb.checked), seen = new Map();
      R.forEach((x) => { x.msg.className = "export-msg"; x.msg.textContent = ""; });
      for (const x of sel) {  // 같은 폴더·형식·이름이 겹치면 서로 덮어쓰게 되므로 먼저 막는다
        const k = `${x.dir.value}|${x.fmt.value}|${x.nm.value}`;
        if (seen.has(k)) { x.msg.className = "export-msg err-text"; x.msg.textContent = "다른 줄과 폴더·형식·이름이 같습니다. 이름을 바꿔 주세요"; return; }
        seen.set(k, 1);
      }
      go.disabled = true;
      for (const x of sel) await run(x, false);
      count();
    };
    d.append(bulk, grid);
    const a = el("div", "actions"); a.append(btn("닫기", close));
    if (outdated) a.append(btn("전체 실행 후 다시 열기", () => rerun(close)));
    a.append(go); d.append(a);
    count();
  });
  m.dialog.classList.add("wide");
}

// ---- 파이프라인 가져오기/내보내기
function exportPipeline() {
  const S = X.S; if (!S.dataset) return;
  const blob = new Blob([JSON.stringify(S.pipeline, null, 2)], { type: "application/json" });
  const a = el("a"); a.href = URL.createObjectURL(blob); a.download = `${S.dataset.name.replace(/\.[^.]+$/, "")}.pipeline.json`;
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
async function importPipeline(file) {
  const S = X.S;
  try {
    const pl = JSON.parse(await file.text());
    if (!Array.isArray(pl.steps)) throw new Error("파이프라인 JSON이 아닙니다 (steps 배열 없음)");
    await put(`/datasets/${S.active}/pipeline`, { version: pl.version || 1, steps: pl.steps });
    X.remember();  // Ctrl+Z 한 번으로 가져오기 전 파이프라인으로
    await X.loadDataset(S.active, { forceRun: true });
    X.toast(`${pl.steps.length}개 단계를 불러왔습니다`);
  } catch (e) { X.toast(`가져오기 실패: ${e.message}`); }
}

// ---- 설정·캐시
async function openSettings() {
  let st, ca;
  try { [st, ca] = await Promise.all([get("/settings"), get("/cache")]); } catch (e) { return X.toast(e.message); }
  modal("설정·캐시", (d, close) => {
    const num = (id, v, ph = "") => { const i = el("input"); i.type = "number"; i.min = 1; i.id = id; i.value = v ?? ""; i.placeholder = ph; return i; };
    const n = num("set-sample", st.sample_rows), pv = num("set-preview", st.preview_rows), mw = num("set-workers", st.max_workers, "자동");
    const sm = el("select"); sm.id = "set-sample-method";
    [["head", "앞부분"], ["random", "무작위 (원래 순서 유지, 파일 전체를 읽어 조금 느림)"]].forEach(([v, t]) => { const o = el("option", "", t); o.value = v; sm.append(o); });
    sm.value = st.sample_method || "head";
    const ml = el("input"); ml.type = "text"; ml.id = "set-memory"; ml.value = st.memory_limit || ""; ml.placeholder = "자동 (예: 4GB)";
    const grid = el("div", "settings-grid");
    [["샘플 행 수", n], ["샘플 방식", sm], ["미리보기 행 수", pv], ["일괄 실행 동시 작업 수", mw], ["작업당 메모리 한도", ml]].forEach(([t, w]) => grid.append(el("label", "", t), w));
    const save = btn("저장", async () => {
      const body = { sample_rows: Number(n.value), sample_method: sm.value, preview_rows: Number(pv.value),
        max_workers: mw.value ? Number(mw.value) : null, memory_limit: ml.value.trim() || null };
      try { await put("/settings", body); } catch (e) { return X.toast(e.message); }
      X.toast("저장했습니다");
      if (X.S.mode === "sample" && X.S.active) X.runNow("sample");  // 바뀐 샘플 설정을 바로 반영
    }, "primary");
    const info = el("p", "", `캐시: ${fmtBytes(ca.size_bytes)} (${ca.files}개 파일)`); info.id = "cache-info";
    const row = el("div", "row"); row.append(save);
    const a = el("div", "actions");
    const clear = async (path) => { try { const r = await del(path); info.textContent = `캐시: ${fmtBytes(r.size_bytes)} (${r.files}개 파일) — ${r.deleted}개 삭제`; } catch (e) { X.toast(e.message); } };
    a.append(btn("이 데이터셋 캐시 삭제", () => X.S.active && clear(`/cache?dataset_id=${X.S.active}`)), btn("전체 캐시 정리", async () => { if (await confirmBox("공유 중이거나 실행에 사용 중인 캐시를 제외하고 삭제할까요?", "삭제")) clear("/cache"); }), btn("닫기", close));
    d.append(grid, row, info, a);
  });
}

export function initDialogs(x) {
  X = x;
  const $ = (id) => document.getElementById(id);
  $("btn-add-file").onclick = openAddFile;
  $("btn-batch").onclick = openBatch; $("btn-export").onclick = () => openExport(); $("btn-jobs").onclick = () => openJobs();
  $("btn-settings").onclick = openSettings; $("btn-pipeline-export").onclick = exportPipeline;
  $("btn-pipeline-import").onclick = () => $("file-import").click();
  $("file-import").onchange = (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) importPipeline(f); };
}
