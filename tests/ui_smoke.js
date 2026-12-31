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
    assert(await page.locator("#skill-list .skill-item").count() === 24, "스킬 패널 24개");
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
    const boxes = page.locator('.card[data-step-id="s0"] .checklist input[type=checkbox]');
    await page.locator('.card[data-step-id="s0"]').getByRole("button", { name: "전체 선택" }).first().click();
    assert((await boxes.count()) > 0 && (await page.locator('.card[data-step-id="s0"] .checklist input:checked').count()) === (await boxes.count()), "스킬 폼: 전체 선택");
    await page.locator('.card[data-step-id="s0"]').getByRole("button", { name: "전체 해제" }).first().click();
    assert((await page.locator('.card[data-step-id="s0"] .checklist input:checked').count()) === 0, "스킬 폼: 전체 해제");
    await page.locator('.card[data-step-id="s0"] label[data-name="freq"] input').check();
    await page.waitForSelector('.card[data-step-id="s0"].status-ok .chip.chg', { timeout: 15000 });
    assert(await page.locator("#graph g.node").count() === 3, "그래프 노드 3개");
    const cardState = () => page.$$eval("#cards .card", (cs) => cs.map((c) => c.dataset.stepId + ":" + (c.classList.contains("collapsed") ? "c" : "o")).join(","));
    assert((await cardState()) === "__raw__:c,load-auto:c,s0:o", "새 단계가 추가되면 그 카드만 펼치고 이전 카드는 자동으로 접힘: " + await cardState());
    await page.locator('.card[data-step-id="s0"] .collapse').click();
    assert(await page.locator('.card[data-step-id="s0"].collapsed').count() === 1, "카드 접기");
    await page.click("#btn-expand-all");
    assert(await page.locator("#cards .card.collapsed").count() === 0, "모두 펼치기");
    await page.click("#btn-collapse-all");
    assert(await page.locator("#cards .card:not(.collapsed)").count() === 0, "모두 접기");
    assert((await page.locator('.card[data-step-id="s0"] .collapse').textContent()) === "펼치기", "모두 접기 후 개별 버튼 라벨 동기화");
    await page.click("#btn-expand-all");
    for (const t of ["light", "dracula", "nord", "dark"]) {
      await page.selectOption("#theme-select", t);
      assert((await page.evaluate(() => document.documentElement.dataset.theme)) === t, "테마 전환: " + t);
    }
    await page.selectOption("#theme-select", "nord"); await page.reload();
    await page.waitForSelector('.card[data-step-id="load-auto"]');
    assert((await page.evaluate(() => document.documentElement.dataset.theme)) === "nord", "테마가 새로고침 후에도 유지");
    assert((await page.inputValue("#theme-select")) === "nord", "테마 선택 UI도 저장값을 반영");
    await page.selectOption("#theme-select", "dark");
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
    // 카드의 '저장' 버튼: 그 카드만 체크된 내보내기 창이 열린다
    await page.locator('.card[data-step-id="s0"] .save').click(); await page.waitForSelector("#export-grid");
    assert((await page.$$eval("#export-grid input[data-step-id]:checked", (c) => c.map((x) => x.dataset.stepId).join())) === "s0", "카드 저장 버튼: 그 카드만 선택된 상태로 열림");
    await page.getByRole("button", { name: "닫기" }).last().click();
    // 상단 내보내기: 기본은 마지막 카드 하나. 폴더·이름을 정해 저장 → 같은 이름 재저장은 줄 안에서 덮어쓰기 확인
    await page.click("#btn-export"); await page.waitForSelector("#export-grid");
    await page.fill("#export-bulk-dir", path.join(home, "out")); await page.getByRole("button", { name: "형식·폴더 적용" }).click();
    await page.locator("#export-grid input[type=text]:not([disabled])").nth(1).fill("r");
    await page.getByRole("button", { name: /선택한 1개 내보내기/ }).click(); await page.waitForSelector(".export-msg.ok-text");
    assert(fs.existsSync(path.join(home, "out", "r.prep.parquet")), "선택한 폴더·이름으로 저장됨");
    await page.getByRole("button", { name: /선택한 1개 내보내기/ }).click();
    await page.getByRole("button", { name: "덮어쓰기" }).click(); await page.waitForSelector(".export-msg.ok-text");
    // 전체 선택: 모든 카드를 각자 이름으로 한 번에 저장, 같은 이름이 겹치면 막는다
    await page.check("#export-all");
    const nChecked = await page.locator("#export-grid input[data-step-id]:checked").count();
    assert(nChecked >= 2, "전체 선택: 표 결과가 있는 모든 카드가 체크됨 (" + nChecked + ")");
    await page.getByRole("button", { name: "형식·폴더 적용" }).click();  // 체크된 모든 줄에 같은 폴더
    await page.locator("#export-grid input[type=text]:not([disabled])").nth(1).fill("same"); await page.locator("#export-grid input[type=text]:not([disabled])").nth(3).fill("same");
    await page.getByRole("button", { name: /내보내기$/ }).last().click();
    assert((await page.locator(".export-msg.err-text").allTextContents()).some((t) => t.includes("이름이 같습니다")), "같은 폴더·형식·이름이 겹치면 막음");
    await page.locator("#export-grid input[type=text]:not([disabled])").nth(3).fill("other");
    await page.getByRole("button", { name: /내보내기$/ }).last().click();
    await page.waitForFunction((n) => document.querySelectorAll(".export-msg.ok-text").length === n, nChecked, { timeout: 30000 });
    assert(fs.readdirSync(path.join(home, "out")).filter((f) => f.endsWith(".parquet")).length >= nChecked, "체크한 카드 수만큼 파일이 저장됨");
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
    // ---- 파일마다 카드 접기 상태 기억: 1-접기 2-펼치기 3-접기 → 다른 탭에 다녀와도, 새로고침해도 유지
    await page.waitForSelector('.card[data-step-id="s0"]');
    await page.click("#btn-expand-all");
    await page.locator('.card[data-step-id="__raw__"] .collapse').click();
    await page.locator('.card[data-step-id="s0"] .collapse').click();
    const mine = await cardState();
    assert(/__raw__:c,load-auto:o,s0:c/.test(mine), "탭 A에서 접기/펼치기/접기 설정: " + mine);
    await page.locator("#dataset-tabs .tab", { hasText: "other-sort" }).click();
    await page.waitForFunction(() => document.querySelector('.card[data-step-id="s0"] .card-title')?.textContent === "정렬");
    assert(/^__raw__:c,load-auto:c,s0:o$/.test(await cardState()), "처음 연 탭은 마지막 카드만 펼침: " + await cardState());
    await page.locator('.card[data-step-id="s0"] .collapse').click();
    await page.locator("#dataset-tabs .tab").first().click();
    await page.waitForFunction(() => !document.querySelector('.card[data-step-id="s0"] .card-title')?.textContent.includes("정렬"));
    assert((await cardState()) === mine, "탭을 다녀온 뒤에도 접기 상태 유지: " + await cardState());
    await page.reload(); await page.waitForSelector('.card[data-step-id="s0"]');
    assert((await cardState()) === mine, "새로고침 뒤에도 접기 상태 유지");
    await page.locator("#dataset-tabs .tab", { hasText: "other-sort" }).click();
    await page.waitForFunction(() => document.querySelector('.card[data-step-id="s0"] .card-title')?.textContent === "정렬");
    assert(/s0:c$/.test(await cardState()), "다른 탭의 상태는 서로 독립");
    await page.locator("#dataset-tabs .tab").first().click();
    await page.click("#btn-expand-all");
    // ---- 파이프라인 JSON 내보내기 → 다시 가져오기: 단계 수 동일
    const n0 = (await (await fetch(`http://127.0.0.1:${PORT}/api/datasets`)).json())[0].id;
    const before = (await (await fetch(`http://127.0.0.1:${PORT}/api/datasets/${n0}/pipeline`)).json()).steps.length;
    const [dl] = await Promise.all([page.waitForEvent("download"), page.click("#btn-pipeline-export")]);
    const f = path.join(home, "p.json"); await dl.saveAs(f);
    await page.locator("#file-import").setInputFiles(f);
    await page.waitForSelector("#toast:has-text('불러왔습니다')");
    const after = (await (await fetch(`http://127.0.0.1:${PORT}/api/datasets/${n0}/pipeline`)).json()).steps.length;
    assert(before === after && after === JSON.parse(fs.readFileSync(f, "utf8")).steps.length, "파이프라인 내보내기→가져오기 단계 수 동일");
    // ---- 버전 표시 · 파일 탭
    assert((await page.textContent("#app-version")) === "v" + (await api("GET", "/version")).version, "좌상단에 버전 표시");
    assert(await page.locator("#dataset-tabs .tab-item.active").count() === 1 && (await page.locator("#dataset-tabs .tab-item.active .tab-ext").textContent()).toLowerCase() === "csv", "활성 탭 하나 + 확장자 표시");
    // ---- 분기: A에서 B1/B2로 갈라지는 병렬 파이프라인
    fs.copyFileSync(csv, path.join(home, "br.csv"));
    const br = await api("POST", "/datasets", { path: path.join(home, "br.csv"), name: "branchy" });
    await api("PUT", `/datasets/${br.id}/pipeline`, { steps: [{ id: "s0", skill: "sort", params: { by: [{ column: "time" }] }, enabled: true }] });
    await page.reload();
    await page.locator("#dataset-tabs .tab", { hasText: "branchy" }).click();
    await page.waitForSelector('.card[data-step-id="s0"]');
    const saved = async () => { await sleep(900); return (await api("GET", `/datasets/${br.id}/pipeline`)).steps.map((x) => `${x.id}<${x.parent ?? ""}`).join(); };
    const tags = () => page.$$eval(".branch-tag", (e) => e.map((x) => x.textContent).filter(Boolean).join());
    await page.locator('.card[data-step-id="s0"] details.menu summary').click();
    await page.getByRole("button", { name: "분기로 복제" }).click();
    assert((await saved()) === "s0<,s1<load-auto" && (await page.locator("#graph g.node").count()) === 4, "분기로 복제: 같은 부모(자동 로드)에서 갈라진 형제 단계");
    assert((await tags()) === "분기 B1,분기 B2", "카드에 분기 태그: " + await tags());
    assert(await page.locator('.card[data-step-id="s0"] > header .remove').count() === 1 && await page.locator('.card[data-step-id="load-auto"] .remove, .card[data-step-id="__raw__"] .remove').count() === 0, "삭제 버튼: 일반 단계에만 (자동 로드·raw 제외)");
    assert((await cardState()) === "__raw__:c,load-auto:c,s0:c,s1:o", "분기 추가 시 새 카드만 펼침: " + await cardState());
    await page.locator('.card[data-step-id="load-auto"] details.menu summary').click();
    await page.getByRole("button", { name: "여기서 분기 추가" }).click();
    assert(await page.locator("#attach-info").isVisible(), "분기 지정 안내 표시");
    await page.locator("#skill-list .skill-item", { hasText: "정렬" }).first().click();
    assert((await saved()) === "s0<,s1<load-auto,s2<load-auto" && !(await page.locator("#attach-info").isVisible()), "카드 메뉴로 지정한 분기 추가 (지정은 한 번 쓰면 해제)");
    assert(await page.locator("#graph g.node").count() === 5 && (await tags()) === "분기 B1,분기 B2,분기 B3", "그래프 노드 5개, 분기 3개");
    // 실행: 실패한 분기(s2: 정렬 기준 없음)가 형제 분기를 막지 않는다
    const jobsBefore = (await api("GET", "/jobs")).filter((j) => j.dataset_id === br.id).length;
    await page.click("#btn-run");  // 이전 자동 실행의 오류 표시가 남아 있을 수 있으니, 새 작업이 끝날 때까지 기다린 뒤 화면을 본다
    while (true) { const js = (await api("GET", "/jobs")).filter((j) => j.dataset_id === br.id); if (js.length > jobsBefore && js.every((j) => ["done", "error", "cancelled"].includes(j.status))) break; await sleep(200); }
    await page.waitForFunction(() => !document.querySelector(".card.status-running, .card.status-stale") && document.querySelector('.card[data-step-id="s2"].status-error'), null, { timeout: 30000 });
    assert(await page.locator('.card[data-step-id="s0"].status-ok, .card[data-step-id="s1"].status-ok').count() === 2, "한 분기가 실패해도 다른 분기는 완료");
    assert(await page.locator('#graph g.node.error').count() === 1, "그래프에서 실패 노드만 오류 표시");
    await page.locator('.card[data-step-id="s1"] > header .remove').click();
    assert((await saved()) === "s0<,s2<load-auto", "분기 삭제");
    // 내보내기 목록에서 분기를 구별할 수 있다 (카드 번호 · 스킬 이름 · 분기 · id)
    if ((await page.textContent("#btn-mode")) !== "전체") await page.click("#btn-mode");
    await page.click("#btn-run"); await page.waitForFunction(() => document.getElementById("mode-badge").textContent.includes("전체"), null, { timeout: 30000 });
    await page.click("#btn-export"); await page.waitForSelector("#export-grid");
    const labels = await page.locator(".export-label").allTextContents();
    assert(labels.some((t) => /2\. 정렬분기 B1.*s0/.test(t)), "내보내기 목록에 카드 번호·분기·id 표시: " + JSON.stringify(labels));
    assert(labels.some((t) => t.includes("오류로 결과 없음")) && (await page.locator('#export-grid input[data-step-id="s2"]').isDisabled()), "결과가 없는 카드는 이유와 함께 비활성");
    await page.getByRole("button", { name: "닫기" }).last().click();
    // ---- 그래프에서 노드 이동(끌어다 놓기)·삭제, 모든 카드 삭제
    const center = async (id) => { const bb = await page.locator(`#graph .node[data-step-id="${id}"] rect`).first().boundingBox(); return { x: bb.x + bb.width / 2, y: bb.y + bb.height / 2 }; };
    const [from, to] = [await center("s2"), await center("s0")];
    await page.mouse.move(from.x, from.y); await page.mouse.down(); await page.mouse.move((from.x + to.x) / 2, (from.y + to.y) / 2, { steps: 5 }); await page.mouse.move(to.x, to.y, { steps: 5 });
    assert(await page.locator("#graph .node.drop-ok").count() === 1, "끌어서 놓을 수 있는 대상 노드가 강조됨");
    await page.mouse.up();
    assert((await saved()) === "s0<,s2<", "노드를 끌어다 놓아 이동: s2가 s0 뒤로 (분기 → 직렬)");
    await page.locator('#graph .node[data-step-id="s2"]').hover(); await page.locator('#graph .node[data-step-id="s2"] .node-del').click();
    assert((await saved()) === "s0<", "그래프 노드의 삭제 버튼");
    assert(await page.locator('#graph .node[data-step-id="load-auto"] .node-del, #graph .node[data-step-id="__raw__"] .node-del').count() === 0, "자동 로드·raw 노드에는 삭제 버튼 없음");
    await page.click("#btn-clear-all"); await page.locator("dialog button.primary", { hasText: "모두 삭제" }).click();
    assert((await saved()) === "" && await page.locator("#cards .card").count() === 2, "모든 카드 삭제: 단계가 비고 raw·자동 로드만 남음");
    assert(errors.length === 0, "분기 시나리오 중 페이지 오류 없음 " + errors.join("|"));

    // ---- 낡은 결과 표시 · 샘플 뒤 내보내기 · 되돌리기 · id 재사용 · 없는 컬럼 표시 (2026-12 리뷰)
    const rv = await api("POST", "/datasets", { path: csv });
    await api("PUT", `/datasets/${rv.id}/pipeline`, { steps: [{ id: "s0", skill: "sort", params: { by: [{ column: "time" }] } }, { id: "s1", skill: "columns", params: { select: ["time", "zz"] } }] });
    await page.reload(); await page.locator(`.tab[data-dataset-id="${rv.id}"]`).click();
    await page.waitForSelector('.card[data-step-id="s1"].status-error');  // 없는 컬럼 zz를 골라 둔 상태
    assert(await page.locator('.card[data-step-id="s1"] .checklist label.missing').count() === 1, "앞 단계에 없는 선택 컬럼은 '입력에 없음'으로 보임");
    await page.click("#btn-mode"); await page.click("#btn-run"); await page.waitForSelector("#mode-badge:has-text('전체')");
    await page.click("#btn-mode"); await page.waitForSelector("#mode-badge:has-text('샘플')");
    await page.click("#btn-export");
    assert(await page.locator("#export-grid").count() === 1, "샘플 실행 뒤에도 마지막 전체 실행 결과로 내보낼 수 있음");
    await page.keyboard.press("Escape");
    await page.click("#btn-mode");  // 전체 모드: 편집해도 자동 실행하지 않는다
    const c0 = page.locator('.card[data-step-id="s0"]');
    if (await c0.evaluate((c) => c.classList.contains("collapsed"))) await c0.locator(".collapse").click();
    await c0.locator('.list-row select[title="방향"]').selectOption("desc"); await sleep(900);
    assert(await page.locator('.card[data-step-id="s0"] .status-text').textContent() === "대기" && await page.locator('.card[data-step-id="s1"] .status-text').textContent() === "대기", "바뀐 단계와 뒤 단계는 '대기'");
    await page.click("#btn-export");
    assert(await page.locator("#export-cb-s0").isDisabled() && (await page.locator("dialog").textContent()).includes("다시 전체 실행"), "전체 실행 뒤 바뀐 단계는 내보내기 불가 + 안내");
    await page.keyboard.press("Escape");
    await page.locator('.card[data-step-id="s1"] .remove').click();
    assert(await page.locator("#toast button").textContent() === "되돌리기", "삭제 알림에 되돌리기 버튼");
    await page.locator("#graph").click({ position: { x: 2, y: 2 } }); await page.keyboard.press("Control+z");
    assert(await page.locator('.card[data-step-id="s1"]').count() === 1, "Ctrl+Z로 삭제 되돌림");
    await page.locator('.card[data-step-id="s1"] .remove').click();
    await page.locator('.skill-item[data-skill-id="drop-duplicates"]').click();
    assert(await page.locator('.card[data-step-id="s2"]').count() === 1, "새 단계는 지운 단계의 id(옛 결과)를 재사용하지 않음");
    await page.click("#btn-mode");
    // ---- 여러 파일 끌어다 놓기: 실제 OS 드롭과 같은 CDP 이벤트로, 점선 칸이 아닌 창 위쪽에 놓는다
    const nTabs = await page.locator("#dataset-tabs .tab").count();
    await page.click("#btn-add-file");
    const h2 = await page.locator("dialog h2").boundingBox(), cdp = await page.context().newCDPSession(page);
    for (const type of ["dragEnter", "dragOver", "drop"])
      await cdp.send("Input.dispatchDragEvent", { type, x: h2.x + 5, y: h2.y + 5, data: { items: [], files: [csv, ...others], dragOperationsMask: 1 } });
    await page.waitForFunction((n) => document.querySelectorAll("#dataset-tabs .tab").length === n, nTabs + 3, { timeout: 15000 });
    assert(await page.locator("dialog").count() === 0, "파일 3개를 창에 한 번에 끌어다 놓아 모두 추가");
    // ---- 모두 닫기: 취소하면 그대로, 확인하면 전부 닫히고 원본은 남는다
    await page.click("#btn-close-all"); await page.locator("dialog").getByRole("button", { name: "취소" }).click();
    assert((await api("GET", "/datasets")).length === nTabs + 3, "모두 닫기 취소: 변화 없음");
    await page.locator('.skill-item[data-skill-id="drop-duplicates"]').click();  // 저장 대기 중인 편집이 있는 상태에서 닫는다
    await page.click("#btn-close-all"); await page.locator("dialog button.primary", { hasText: "모두 닫기" }).click();
    await page.waitForSelector("#toast:has-text('닫았습니다')"); await sleep(900);
    assert(await page.locator("#dataset-tabs .tab, #cards .card").count() === 0 && (await api("GET", "/datasets")).length === 0, "모두 닫기: 탭·카드·데이터셋이 모두 비워짐");
    assert((await page.textContent("#mode-badge")) === "" && await page.locator("#btn-cancel-run, #btn-close-all").filter({ visible: true }).count() === 0, "모두 닫은 뒤 이전 실행 상태가 남지 않음");
    assert((await page.textContent("#toast")).includes("닫았습니다") && fs.existsSync(csv) && fs.readdirSync(path.join(home, "ws", "uploads")).length === 0, "오류 알림 없음, 원본 유지, 업로드 사본 삭제");
    assert(errors.length === 0, "페이지 오류 없음 " + errors.join("|"));
  } finally { await browser?.close(); srv.kill(); fs.rmSync(home, { recursive: true, force: true }); }
})().catch((e) => { console.error(e.message); srv.kill(); process.exit(1); });
