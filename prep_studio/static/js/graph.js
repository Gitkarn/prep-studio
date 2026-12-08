const NS = "http://www.w3.org/2000/svg";
const W = 150, H = 54, GAP = 64, PAD = 16;
const ICON = { ok: "✓", error: "✕", running: "●", stale: "…", blocked: "⊘", disabled: "⏸" };
const mk = (tag, attrs = {}, text) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text !== undefined) e.textContent = text; return e; };
const cut = (s, n) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

// items: [{id,parent,depth,lane,hue,branch,label,sub,status,edge}] — edge는 부모→이 노드 간선의 라벨(행×열).
// x는 깊이, y는 분기 줄(lane)이다. 분기는 부모 노드에서 갈라져 나오는 곡선으로 그린다.
const VG = 18;
let dragging = false, deferred = null;  // 끄는 중에는 다시 그리지 않고, 놓은 뒤 마지막 상태로 그린다
export function renderGraph(ctx, items) {
  if (dragging) { deferred = [ctx, items]; return; }
  const host = document.getElementById("graph");
  const maxD = Math.max(0, ...items.map((i) => i.depth)), lanes = Math.max(1, ...items.map((i) => i.lane + 1));
  const pos = new Map(items.map((it) => [it.id, { x: PAD + it.depth * (W + GAP), y: 22 + it.lane * (H + VG) }]));
  const svg = mk("svg", { width: PAD * 2 + (maxD + 1) * W + maxD * GAP, height: 22 + lanes * (H + VG) + 4, role: "img", "aria-label": "파이프라인 단계" });
  const lane = (it) => (it.hue >= 0 ? `var(--lane${it.hue % 6})` : "var(--muted)");
  items.forEach((it) => {
    const { x, y } = pos.get(it.id), par = it.parent && pos.get(it.parent);
    if (par) {
      const x0 = par.x + W, y0 = par.y + H / 2, y1 = y + H / 2, xm = (x0 + x) / 2;
      svg.append(mk("path", { class: "edge", d: `M${x0} ${y0} C${xm} ${y0} ${xm} ${y1} ${x - 6} ${y1}`, style: `stroke:${lane(it)}` }),
        mk("path", { class: "edge", d: `M${x - 6} ${y1 - 4} L${x} ${y1} L${x - 6} ${y1 + 4}`, style: `stroke:${lane(it)}` }));
      if (it.edge) svg.append(mk("text", { class: "edge-label", x: x - GAP / 2, y: y1 - 6 }, it.edge));
    }
  });
  items.forEach((it) => {
    const { x, y } = pos.get(it.id);
    const g = mk("g", { class: `node ${it.status}`, "data-step-id": it.id, tabindex: 0, role: "button", "aria-label": `${it.label}${it.branch ? ` 분기 ${it.branch}` : ""} (${it.status})` });
    g.append(mk("rect", { x, y, width: W, height: H }), mk("text", { x: x + 10, y: y + 22 }, cut(it.label, 17)),
      mk("text", { class: "sub", x: x + 10, y: y + 40 }, cut(it.sub || "", it.branch ? 16 : 22)), mk("text", { class: "icon", x: x + W - 20, y: y + 22 }, ICON[it.status] || ""));
    if (it.branch) g.append(mk("rect", { class: "lane-bar", x: x + 1, y: y + 8, width: 4, height: H - 16, rx: 2, style: `fill:${lane(it)}` }), mk("text", { class: "tag", x: x + W - 10, y: y + 40 }, it.branch));
    let moved = false;  // 끌기 직후에 click이 노드 선택으로 이어지지 않게 한다
    g.onclick = () => { if (!moved) ctx.actions.select(it.id, true); };
    g.onkeydown = (e) => {  // 이 노드에만 걸리는 접근성용 핸들러 (전역 단축키 아님)
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ctx.actions.select(it.id, true); }
      else if ((e.key === "Delete" || e.key === "Backspace") && it.del) { e.preventDefault(); ctx.actions.removeStep(it.id); }
    };
    if (it.del) {  // 삭제: 노드 오른쪽 위 모서리의 작은 버튼 (선택·마우스 올림·키보드 포커스일 때 보인다)
      const b = mk("g", { class: "node-del", role: "button", "aria-label": `${it.label} 삭제`, tabindex: 0 });
      const cx = x + W - 2, cy = y + 2;
      b.append(mk("title", {}, "이 단계 삭제"), mk("circle", { cx, cy, r: 9 }), mk("path", { d: `M${cx - 3.5} ${cy - 3.5} L${cx + 3.5} ${cy + 3.5} M${cx + 3.5} ${cy - 3.5} L${cx - 3.5} ${cy + 3.5}` }));
      b.onpointerdown = (e) => e.stopPropagation();
      b.onclick = (e) => { e.stopPropagation(); ctx.actions.removeStep(it.id); };
      b.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); ctx.actions.removeStep(it.id); } };
      g.append(b);
    }
    if (it.drag) {  // 이동: 다른 노드 위로 끌어다 놓으면 그 노드의 뒤(새 분기)로 옮겨진다
      g.classList.add("draggable");
      g.onpointerdown = (e) => {
        if (e.button !== 0) return;
        const sx = e.clientX, sy = e.clientY; let on = false, over = null;
        const clear = () => host.querySelectorAll(".drop-ok,.drop-no").forEach((n) => n.classList.remove("drop-ok", "drop-no"));
        const move = (ev) => {
          const dx = ev.clientX - sx, dy = ev.clientY - sy;
          if (!on && Math.hypot(dx, dy) < 6) return;
          if (!on) { on = true; dragging = true; g.classList.add("dragging"); }
          g.setAttribute("transform", `translate(${dx} ${dy})`);
          const t = document.elementFromPoint(ev.clientX, ev.clientY)?.closest("g.node");
          over = t && t !== g ? t.dataset.stepId : null;
          clear();
          if (over) host.querySelector(`.node[data-step-id="${CSS.escape(over)}"]`)?.classList.add(ctx.actions.canMoveNode(it.id, over) ? "drop-ok" : "drop-no");
        };
        const up = () => {
          window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
          if (!on) return;
          moved = true; setTimeout(() => { moved = false; }, 0);
          dragging = false;
          g.removeAttribute("transform"); g.classList.remove("dragging"); clear();
          if (over && ctx.actions.canMoveNode(it.id, over)) { deferred = null; ctx.actions.moveNode(it.id, over); }
          else if (deferred) { const [c, i] = deferred; deferred = null; renderGraph(c, i); }
        };
        window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
      };
    }
    svg.append(g);
  });
  host.replaceChildren(svg);
  ctx.graphWidth = { W, GAP, PAD };
}

let lastActive = null;
export function setActiveNode(id) {
  const host = document.getElementById("graph");
  host.querySelectorAll(".node").forEach((n) => n.classList.toggle("active", n.dataset.stepId === id));
  const n = host.querySelector(`.node[data-step-id="${CSS.escape(id)}"] rect`);
  if (n && id !== lastActive) {  // 활성 노드가 바뀔 때만 스크롤: 실행 중 갱신마다 그래프가 제자리로 튀지 않게
    lastActive = id;
    const x = +n.getAttribute("x"), y = +n.getAttribute("y");
    host.scrollLeft = Math.max(0, x - host.clientWidth / 2 + W / 2);
    host.scrollTop = Math.max(0, y - host.clientHeight / 2 + H / 2);
  }
}
