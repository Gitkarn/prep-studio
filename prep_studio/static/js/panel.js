const ORDER = ["파싱", "정리", "변환", "시간/집계", "구조"];
const KIND = { text: "텍스트", load: "로드", table: "표" };

export function renderPanel(ctx) {
  const list = document.getElementById("skill-list");
  const q = document.getElementById("skill-search");
  const cats = [...new Set(ctx.S.skills.map((s) => s.category))].sort((a, b) => (ORDER.indexOf(a) + 99) % 99 - (ORDER.indexOf(b) + 99) % 99);
  list.replaceChildren();
  for (const c of cats) {
    const d = document.createElement("details"); d.className = "skill-cat"; d.open = true; d.dataset.cat = c;
    const s = document.createElement("summary"); s.textContent = c; d.append(s);
    for (const sk of ctx.S.skills.filter((x) => x.category === c)) {
      const b = document.createElement("button"); b.type = "button"; b.className = "skill-item"; b.dataset.skillId = sk.id;
      b.draggable = true; b.title = sk.description;
      const n = document.createElement("span"); n.textContent = sk.name;
      const k = document.createElement("span"); k.className = "kind"; k.textContent = KIND[sk.kind];
      b.append(n, k);
      b.onclick = () => ctx.actions.addStep(sk.id);
      b.ondragstart = (e) => { e.dataTransfer.setData("text/prep-skill", sk.id); e.dataTransfer.effectAllowed = "copy"; };
      d.append(b);
    }
    list.append(d);
  }
  const filter = () => {
    const needle = q.value.trim().toLowerCase();
    list.querySelectorAll(".skill-item").forEach((b) => {
      const sk = ctx.S.skillById[b.dataset.skillId];
      b.hidden = !!needle && !(sk.name + " " + sk.id + " " + sk.description).toLowerCase().includes(needle);
    });
    list.querySelectorAll("details.skill-cat").forEach((d) => {
      const any = [...d.querySelectorAll(".skill-item")].some((b) => !b.hidden);
      d.hidden = !any; if (needle) d.open = true;
    });
  };
  q.oninput = filter;
  filter();
}
