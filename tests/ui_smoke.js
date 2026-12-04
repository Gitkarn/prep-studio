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
    await page.locator("#skill-list").getByText("단위 문자열", { exact: false }).first().click();
    await page.waitForSelector('.card[data-step-id="s0"]');
    await page.locator('.card[data-step-id="s0"] label[data-name="freq"] input').check();
    await page.waitForSelector('.card[data-step-id="s0"].status-ok .chip.chg', { timeout: 15000 });
    assert(true, "컬럼 선택 후 자동 샘플 실행, 변경 컬럼 칩 표시");
    assert(await page.locator("#graph g.node").count() === 3, "그래프 노드 3개");
    await page.locator('.card[data-step-id="s0"] .collapse').click();
    assert(await page.locator('.card[data-step-id="s0"].collapsed').count() === 1, "카드 접기");
    assert(errors.length === 0, "페이지 오류 없음 " + errors.join("|"));
  } finally { await browser?.close(); srv.kill(); fs.rmSync(home, { recursive: true, force: true }); }
})().catch((e) => { console.error(e.message); srv.kill(); process.exit(1); });
