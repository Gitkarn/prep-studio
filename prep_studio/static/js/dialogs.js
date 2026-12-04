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
    const hint = el("p", "hint", "파일은 복사하지 않고 그 자리에서 읽습니다 (원본은 수정되지 않습니다). 지원: csv · tsv · parquet · json · log");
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
    const drop = el("div", "dropzone", "여기에 파일을 끌어다 놓으면 업로드합니다 (큰 파일은 위의 경로 연결을 권장)");
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = async (e) => {
      e.preventDefault(); drop.classList.remove("over");
      let last;
      for (const f of e.dataTransfer.files) {
        const fd = new FormData(); fd.append("file", f);
        try { const r = await fetch("/api/datasets/upload", { method: "POST", body: fd }); if (!r.ok) throw new Error((await r.json()).detail); last = await r.json(); }
        catch (err) { X.toast(`${f.name}: ${err.message}`); }
      }
      if (last) { close(); await X.reloadDatasets(last.id); }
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
    a.append(btn("삭제", async () => { if (await confirmBox(`'${ds.name}'을(를) 목록에서 삭제할까요? 원본 파일은 그대로 남습니다.`, "삭제")) { await del(`/datasets/${id}`); close(); await X.reloadDatasets(); } }), btn("닫기", close));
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
    c.append(el("div", "", `${j.kind === "batch" ? "일괄" : "실행"} · ${STAT[j.status] || j.status}${j.mode ? ` (${j.mode === "full" ? "전체" : "샘플"})` : ""}`));
    if (j.kind === "batch") {
      const n = (j.children || []).length, k = j.counts || {};
      const fin = (k.done || 0) + (k.error || 0) + (k.cancelled || 0);
      if (n) { const p = el("progress"); p.max = n; p.value = fin; c.append(p); }
      c.append(el("div", "batch-counts", n ? `${k.done || 0} done · ${k.error || 0} error${k.cancelled ? ` · ${k.cancelled} cancelled` : ""} / ${n}` : `${(j.datasets || []).length}개 복사됨 (실행 안 함)`));
      for (const kid of j.children || []) {
        try {
          const kj = await get(`/jobs/${kid}`), nm = X.S.datasets.find((d) => d.id === kj.dataset_id)?.name || kj.dataset_id;
          const r = el("div", kj.status === "error" ? "err-text" : "", `${nm}: ${STAT[kj.status] || kj.status}${kj.error ? ` — ${kj.error}` : ""}${kj.outputs?.length ? ` → ${kj.outputs[0]}` : ""}`);
          r.className += " kid"; c.append(r);
        } catch { /* 삭제된 작업 */ }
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
function openExport() {
  const S = X.S; if (!S.dataset) return X.toast("먼저 데이터셋을 선택하세요");
  const steps = (S.outcomes.steps || []).filter((o) => o.out_path && o.out_path.endsWith(".parquet") && o.status !== "error");
  modal("내보내기", (d, close) => {
    if (S.outcomes.mode !== "full") {
      d.append(el("p", "", "내보내기는 전체 행 실행 결과만 저장합니다. 지금 결과는 샘플입니다."));
      const a = el("div", "actions");
      a.append(btn("닫기", close), btn("전체 실행 후 다시 열기", async () => { close(); await X.runNow("full"); if (X.S.outcomes.mode === "full") openExport(); }, "primary"));
      return d.append(a);
    }
    const sel = el("select"); sel.id = "export-step";
    steps.forEach((o) => { const op = el("option", "", `${o.step_id} — ${o.rows !== null ? fmtCount(o.rows) + "행" : ""}`); op.value = o.step_id; sel.append(op); });
    sel.value = steps.at(-1)?.step_id;
    const fmt = el("select"); fmt.id = "export-format"; ["parquet", "csv"].forEach((f) => { const o = el("option", "", f); o.value = f; fmt.append(o); });
    const dir = el("input"); dir.type = "text"; dir.id = "export-dir"; dir.placeholder = "비우면 workspace/outputs/<데이터셋>/";
    const name = el("input"); name.type = "text"; name.id = "export-name"; name.placeholder = "비우면 <원본이름>.prep";
    const msg = el("p", "hint");
    const go = async (overwrite) => {
      try {
        const r = await post(`/datasets/${S.active}/export`, { step_id: sel.value, format: fmt.value, dir: dir.value || null, name: name.value || null, overwrite });
        msg.className = "ok-text"; msg.id = "export-result"; msg.textContent = `저장됨: ${r.data_path}`;
      } catch (e) {
        if (e.status === 409 && !overwrite) { if (await confirmBox(`${e.message}\n같은 이름의 파일을 덮어쓸까요?`, "덮어쓰기")) return go(true); }
        else { msg.className = "err-text"; msg.textContent = e.message; }
      }
    };
    const row = (l, w) => { const r = el("div", "row"); r.append(el("label", "", l), w); return r; };
    d.append(row("단계", sel), row("형식", fmt), row("폴더", dir), row("이름", name), msg);
    const a = el("div", "actions"); a.append(btn("닫기", close), btn("내보내기", () => go(false), "primary")); d.append(a);
  });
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
    await X.loadDataset(S.active, { forceRun: true });
    X.toast(`${pl.steps.length}개 단계를 불러왔습니다`);
  } catch (e) { X.toast(`가져오기 실패: ${e.message}`); }
}

// ---- 설정·캐시
function openSettings() {
  modal("설정·캐시", async (d, close) => {
    const st = await get("/settings"), ca = await get("/cache");
    const n = el("input"); n.type = "number"; n.min = 1; n.value = st.sample_rows; n.id = "set-sample";
    const info = el("p", "", `캐시: ${fmtBytes(ca.size_bytes)} (${ca.files}개 파일)`); info.id = "cache-info";
    const row = el("div", "row"); row.append(el("label", "", "샘플 행 수"), n, btn("저장", async () => { await put("/settings", { sample_rows: Number(n.value) }); X.S.outcomes.sample_rows = Number(n.value); X.toast("저장했습니다. 다음 샘플 실행부터 적용됩니다"); }));
    const a = el("div", "actions");
    a.append(btn("이 데이터셋 캐시 삭제", async () => { const r = await del(`/cache?dataset_id=${X.S.active}`); info.textContent = `캐시: ${fmtBytes(r.size_bytes)} (${r.files}개 파일) — ${r.deleted}개 삭제`; }), btn("캐시 모두 삭제", async () => { if (await confirmBox("모든 단계 캐시를 삭제할까요? 다음 실행에서 다시 계산합니다.", "삭제")) { const r = await del("/cache"); info.textContent = `캐시: ${fmtBytes(r.size_bytes)} (${r.files}개 파일)`; } }), btn("닫기", close));
    d.append(row, info, a);
  });
}

export function initDialogs(x) {
  X = x;
  const $ = (id) => document.getElementById(id);
  $("btn-add-file").onclick = openAddFile;
  $("btn-batch").onclick = openBatch; $("btn-export").onclick = openExport; $("btn-jobs").onclick = () => openJobs();
  $("btn-settings").onclick = openSettings; $("btn-pipeline-export").onclick = exportPipeline;
  $("btn-pipeline-import").onclick = () => $("file-import").click();
  $("file-import").onchange = (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) importPipeline(f); };
}
