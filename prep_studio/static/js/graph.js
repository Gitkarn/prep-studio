const NS = "http://www.w3.org/2000/svg";
const W = 150, H = 54, GAP = 64, PAD = 16;
const ICON = { ok: "✓", error: "✕", running: "●", stale: "…", blocked: "⊘", disabled: "⏸" };
const mk = (tag, attrs = {}, text) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text !== undefined) e.textContent = text; return e; };
const cut = (s, n) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

// items: [{id,label,sub,status,edge}] — edge는 이 노드로 들어오는 간선의 라벨(행×열)
export function renderGraph(ctx, items) {
  const host = document.getElementById("graph");
  const svg = mk("svg", { width: PAD * 2 + items.length * W + (items.length - 1) * GAP, height: H + 40, role: "img", "aria-label": "파이프라인 단계" });
  items.forEach((it, i) => {
    const x = PAD + i * (W + GAP), y = 22;
    if (i > 0) {
      const x0 = x - GAP;
      svg.append(mk("path", { class: "edge", d: `M${x0} ${y + H / 2} L${x - 6} ${y + H / 2}` }), mk("path", { class: "edge", d: `M${x - 6} ${y + H / 2 - 4} L${x} ${y + H / 2} L${x - 6} ${y + H / 2 + 4}` }));
      if (it.edge) svg.append(mk("text", { class: "edge-label", x: x - GAP / 2, y: y + H / 2 - 6 }, it.edge));
    }
    const g = mk("g", { class: `node ${it.status}`, "data-step-id": it.id, tabindex: 0, role: "button", "aria-label": `${it.label} (${it.status})` });
    g.append(mk("rect", { x, y, width: W, height: H }), mk("text", { x: x + 10, y: y + 22 }, cut(it.label, 17)),
      mk("text", { class: "sub", x: x + 10, y: y + 40 }, cut(it.sub || "", 22)), mk("text", { class: "icon", x: x + W - 20, y: y + 22 }, ICON[it.status] || ""));
    g.onclick = () => ctx.actions.select(it.id, true);
    g.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ctx.actions.select(it.id, true); } }; // 이 노드에만 걸리는 접근성용 핸들러 (전역 단축키 아님)
    svg.append(g);
  });
  host.replaceChildren(svg);
  ctx.graphWidth = { W, GAP, PAD };
}

export function setActiveNode(id) {
  const host = document.getElementById("graph");
  host.querySelectorAll(".node").forEach((n) => n.classList.toggle("active", n.dataset.stepId === id));
  const n = host.querySelector(`.node[data-step-id="${CSS.escape(id)}"] rect`);
  if (n) { const x = +n.getAttribute("x"); host.scrollLeft = Math.max(0, x - host.clientWidth / 2 + W / 2); }
}
