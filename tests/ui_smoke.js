// UI 스모크 테스트 (Playwright). 설치되어 있지 않으면 건너뛴다: node tests/ui_smoke.js
// 서버는 이 스크립트가 직접 띄운다 (임시 홈, 임의 포트).
const { spawn } = require("node:child_process");
const fs = require("node:fs"), os = require("node:os"), path = require("node:path");
let chromium;
try { ({ chromium } = require("playwright")); } catch { console.log("SKIP: playwright 미설치"); process.exit(0); }

const PORT = 8800 + Math.floor(Math.random() * 100);
const home = fs.mkdtempSync(path.join(os.tmpdir(), "prep-ui-"));
const csv = path.join(home, "a.csv");
fs.writeFileSync(csv, "time,freq,temp\n1,1600KHz,40.5\n2,1700KHz,41.0\n3,1800KHz,\n");
const others = ["b", "c"].map((n) => { const p = path.join(home, n + ".csv"); fs.writeFileSync(p, "time,freq,temp\n1,900KHz,30\n2,950KHz,31\n"); return p; });
const bad = path.join(home, "d.csv"); fs.writeFileSync(bad, "time,temp\n1,30\n2,31\n"); // freq 컬럼 없음
const py = fs.existsSync(".venv/bin/python") ? ".venv/bin/python" : "python3";
const srv = spawn(py, ["-m", "prep_studio", "--home", path.join(home, "ws"), "--port", String(PORT)], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const assert = (c, m) => { if (!c) throw new Error("FAIL: " + m); console.log("ok -", m); };

(async () => {
  let browser;
  try {
    for (let i = 0; i < 50; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/api/skills`)).ok) break; } catch {} await sleep(200); }
    await fetch(`http://127.0.0.1:${PORT}/api/datasets`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ path: csv }) });
    browser = await chromium.launch();
    const page = await browser.newPage();
    const errors = []; page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(`http://127.0.0.1:${PORT}/`);
    await page.waitForSelector('.card[data-step-id="load-auto"].status-ok');
    assert(await page.locator("#cards .card").count() === 2, "raw + 자동 load 카드");
    assert(await page.locator("#skill-list .skill-item").count() === 23, "스킬 패널 23개");
    await page.fill("#skill-search", "pivot-melt");
    assert(await page.locator("#skill-list .skill-item:visible").count() === 1, "검색이 1개로 좁힘");
    await page.fill("#skill-search", "");
    // 사용자 스킬 폴더에 파일을 두고 '스킬 새로고침' → 서버 재시작 없이 목록에 나타난다
    fs.mkdirSync(path.join(home, "ws", "skills"), { recursive: true });
    fs.writeFileSync(path.join(home, "ws", "skills", "mine.py"),
      "from prep_studio.skills.base import Skill\nclass S(Skill):\n    id='mine'; name='내 스킬'; category='정리'; kind='table'; version=1\nSKILL=S()\n");
    await page.click("#btn-reload-skills");
    await page.waitForFunction(() => document.querySelectorAll("#skill-list .skill-item").length === 24);
    assert(true, "스킬 새로고침으로 사용자 스킬 표시");
    await page.locator("#skill-list").getByText("단위 문자열", { exact: false }).first().click();
    await page.waitForSelector('.card[data-step-id="s0"]');
    await page.locator('.card[data-step-id="s0"] label[data-name="freq"] input').check();
    await page.waitForSelector('.card[data-step-id="s0"].status-ok .chip.chg', { timeout: 15000 });
    assert(true, "컬럼 선택 후 자동 샘플 실행, 변경 컬럼 칩 표시");
    assert(await page.locator("#graph g.node").count() === 3, "그래프 노드 3개");
    await page.locator('.card[data-step-id="s0"] .collapse').click();
    assert(await page.locator('.card[data-step-id="s0"].collapsed').count() === 1, "카드 접기");
    // ---- 일괄 적용: 3개 중 1개는 컬럼 누락
    await page.click("#btn-batch");
    await page.fill("#batch-targets", [...others, bad].join("\n"));
    await page.getByRole("button", { name: "사전 검사" }).click();
    await page.waitForSelector("#preflight-table");
    assert(await page.locator("#preflight-table tr.bad").count() === 1, "사전 검사: 1개 실패 표시");
    await page.click("#batch-run");
    await page.waitForSelector('#jobs-drawer .batch-counts:has-text("2 done · 1 error")', { timeout: 60000 });
    assert(await page.locator("#jobs-drawer .kid.err-text").count() === 1, "작업 서랍: 실패 사유 표시");
    assert(await page.locator("#dataset-tabs .tab").count() === 4, "원본 + 복사된 데이터셋 3개 탭");
    await page.click("#jobs-drawer button:has-text('닫기')");
    // '복사만'은 실행하지 않는다
    await page.click("#btn-batch");
    await page.fill("#batch-targets", others[0]);
    await page.getByRole("button", { name: "사전 검사" }).click(); await page.waitForSelector("#preflight-table");
    await page.click("#batch-copy");
    await page.waitForFunction(() => document.querySelectorAll("#dataset-tabs .tab").length === 5);
    assert((await (await fetch(`http://127.0.0.1:${PORT}/api/jobs`)).json()).filter((j) => j.kind === "batch").length === 2 &&
      (await (await fetch(`http://127.0.0.1:${PORT}/api/jobs`)).json()).filter((j) => j.parent && j.status !== "done" && j.status !== "error").length === 0, "복사만: 추가 실행 없음");
    await page.click("#jobs-drawer button:has-text('닫기')").catch(() => {});
    // ---- 내보내기: 원본 데이터셋 탭으로 돌아가 전체 실행 후 내보내기, 같은 이름 재내보내기는 덮어쓰기 확인
    await page.locator("#dataset-tabs .tab").first().click();
    await page.click("#btn-mode"); await page.waitForFunction(() => document.getElementById("btn-mode").textContent === "전체");
    await page.click("#btn-run"); await page.waitForFunction(() => document.getElementById("mode-badge").textContent.includes("전체"), null, { timeout: 30000 });
    await page.click("#btn-export"); await page.fill("#export-dir", path.join(home, "out")); await page.fill("#export-name", "r");
    await page.getByRole("button", { name: "내보내기", exact: true }).last().click(); await page.waitForSelector("#export-result");
    await page.getByRole("button", { name: "내보내기", exact: true }).last().click();
    await page.getByRole("button", { name: "덮어쓰기" }).waitFor();
    await page.getByRole("button", { name: "취소" }).click();
    await page.getByRole("button", { name: "닫기" }).last().click();
    // ---- 탭 전환 시 같은 단계 id(s0)라도 카드·폼이 새로 그려진다 (이전 데이터셋의 값이 남으면 안 됨)
    const api = (m, u, b) => fetch(`http://127.0.0.1:${PORT}/api${u}`, { method: m, headers: { "content-type": "application/json" }, body: b && JSON.stringify(b) }).then((r) => r.json());
    fs.copyFileSync(csv, path.join(home, "e.csv"));  // 원본과 컬럼·타입이 같아야 입력 스키마가 같다
    const other = await api("POST", "/datasets", { path: path.join(home, "e.csv"), name: "other-sort" });
    await api("PUT", `/datasets/${other.id}/pipeline`, { steps: [{ id: "s0", skill: "sort", params: { by: [{ column: "time" }] }, enabled: true }] });
    const { job_id } = await api("POST", `/datasets/${other.id}/run`, { mode: "sample" });  // 이미 실행돼 있어 입력 스키마가 같은 경우가 낡은 폼 버그의 조건
    while (!["done", "error"].includes((await api("GET", `/jobs/${job_id}`)).status)) await sleep(200);
    await page.reload();
    await page.locator("#dataset-tabs .tab").first().click();
    await page.waitForSelector('.card[data-step-id="s0"] label[data-name="speed"], .card[data-step-id="s0"] label[data-name="freq"]');
    await page.locator("#dataset-tabs .tab", { hasText: "other-sort" }).click();
    await page.waitForFunction(() => document.querySelector('.card[data-step-id="s0"] .card-title')?.textContent === "정렬");
    assert(await page.locator('.card[data-step-id="s0"] label[data-name="freq"]').count() === 0, "탭 전환 후 이전 데이터셋의 폼이 남지 않음");
    await page.locator("#dataset-tabs .tab").first().click();
    // ---- 파이프라인 JSON 내보내기 → 다시 가져오기: 단계 수 동일
    const n0 = (await (await fetch(`http://127.0.0.1:${PORT}/api/datasets`)).json())[0].id;
    const before = (await (await fetch(`http://127.0.0.1:${PORT}/api/datasets/${n0}/pipeline`)).json()).steps.length;
    const [dl] = await Promise.all([page.waitForEvent("download"), page.click("#btn-pipeline-export")]);
    const f = path.join(home, "p.json"); await dl.saveAs(f);
    await page.locator("#file-import").setInputFiles(f);
    await page.waitForSelector("#toast:has-text('불러왔습니다')");
    const after = (await (await fetch(`http://127.0.0.1:${PORT}/api/datasets/${n0}/pipeline`)).json()).steps.length;
    assert(before === after && after === JSON.parse(fs.readFileSync(f, "utf8")).steps.length, "파이프라인 내보내기→가져오기 단계 수 동일");
    assert(errors.length === 0, "페이지 오류 없음 " + errors.join("|"));
  } finally { await browser?.close(); srv.kill(); fs.rmSync(home, { recursive: true, force: true }); }
})().catch((e) => { console.error(e.message); srv.kill(); process.exit(1); });
