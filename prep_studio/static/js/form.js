import { isVisible } from "./logic.js";

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const csv = (s) => s.split(",").map((x) => x.trim()).filter(Boolean);

function widget(p, value, schema, set) {
  const names = schema.map(([n]) => n);
  switch (p.type) {
    case "bool": {
      const i = el("input"); i.type = "checkbox"; i.checked = !!value;
      i.onchange = () => set(i.checked);
      return i;
    }
    case "int": case "float": {
      const i = el("input"); i.type = "number"; i.step = p.type === "int" ? "1" : "any"; i.value = value ?? "";
      i.oninput = () => set(i.value === "" ? undefined : Number(i.value));
      return i;
    }
    case "enum": {
      const s = el("select");
      (p.options || []).forEach((o) => { const op = el("option", "", p.labels?.[o] ?? (o === "\t" ? "탭" : o)); op.value = o; s.append(op); });
      s.value = value ?? p.default ?? "";
      s.onchange = () => set(s.value);
      return s;
    }
    case "column": {
      if (!names.length) return textInput(value ?? "", (v) => set(v || undefined));
      const s = el("select"), gone = value && !names.includes(value);  // 앞 단계가 바뀌어 없어진 컬럼도 보이게 남긴다
      ["", ...names, ...(gone ? [value] : [])].forEach((n) => { const op = el("option", "", n === value && gone ? `${n} (입력에 없음)` : n || "(선택 안 함)"); op.value = n; s.append(op); });
      s.classList.toggle("missing", !!gone); if (gone) s.title = `'${value}' 컬럼이 지금 입력에 없습니다`;
      s.value = value ?? "";
      s.onchange = () => set(s.value || undefined);
      return s;
    }
    case "columns": {
      if (!names.length) return textInput((value || []).join(", "), (v) => set(csv(v)), "쉼표로 구분");
      const box = el("div"), q = el("input"), list = el("div", "checklist");
      q.type = "search"; q.placeholder = "컬럼 검색"; q.hidden = names.length < 8;
      const cur = new Set(value || []), all = [...names, ...[...cur].filter((x) => !names.includes(x))];  // 없어진 선택 컬럼은 '입력에 없음'으로 맨 뒤에
      all.forEach((n) => {
        const l = el("label", names.includes(n) ? "" : "missing"), c = el("input"); c.type = "checkbox"; c.checked = cur.has(n);
        c.onchange = () => { c.checked ? cur.add(n) : cur.delete(n); set(all.filter((x) => cur.has(x))); };
        l.append(c, document.createTextNode(names.includes(n) ? n : `${n} (입력에 없음)`)); l.dataset.name = n; list.append(l);
        if (!names.includes(n)) l.title = "이 컬럼은 지금 입력에 없습니다. 체크를 해제하면 목록에서 빠집니다";
      });
      q.oninput = () => list.querySelectorAll("label").forEach((l) => { l.hidden = !!q.value && !l.dataset.name.toLowerCase().includes(q.value.toLowerCase()); });
      // 전체 선택/해제: 검색으로 걸러진 상태면 보이는 컬럼에만 적용한다 (한 번의 변경으로 저장)
      const bulk = (on) => {
        list.querySelectorAll("label").forEach((l) => { if (!l.hidden) { l.firstChild.checked = on; on ? cur.add(l.dataset.name) : cur.delete(l.dataset.name); } });
        set(all.filter((x) => cur.has(x)));
      };
      const tools = el("div", "checklist-tools"), mkBtn = (t, on) => { const b = el("button", "link", t); b.type = "button"; b.onclick = () => bulk(on); return b; };
      tools.append(mkBtn("전체 선택", true), mkBtn("전체 해제", false));
      box.append(q, tools, list);
      return box;
    }
    case "strs": return textInput((value || []).join(", "), (v) => set(csv(v)), "쉼표로 구분");
    case "list": return listWidget(p, value || [], schema, set);
    default: return textInput(value ?? "", (v) => set(v), "", p.type !== "str");
  }
}

function textInput(value, onInput, placeholder = "", mono = false) {
  const i = el("input", mono ? "mono" : ""); i.type = "text"; i.value = value; i.placeholder = placeholder;
  i.oninput = () => onInput(i.value);
  return i;
}

function listWidget(p, rows, schema, set) {
  const box = el("div", "list-rows");
  const draw = () => {
    box.replaceChildren();
    rows.forEach((row, idx) => {
      const r = el("div", "list-row");
      (p.item || []).forEach((ip) => {
        const w = widget(ip, row[ip.name], schema, (v) => { if (v === undefined) delete row[ip.name]; else row[ip.name] = v; set(rows.map((x) => ({ ...x }))); });
        w.title = ip.label || ip.name; if (w.placeholder !== undefined && !w.placeholder) w.placeholder = ip.label || ip.name;
        r.append(w);
      });
      const rm = el("button", "", "✕"); rm.type = "button"; rm.title = "삭제"; rm.onclick = () => { rows.splice(idx, 1); set(rows.map((x) => ({ ...x }))); draw(); };
      r.append(rm); box.append(r);
    });
    const add = el("button", "", "＋ 추가"); add.type = "button";
    add.onclick = () => { const row = {}; (p.item || []).forEach((ip) => { if (ip.default !== null && ip.default !== undefined) row[ip.name] = ip.default; }); rows.push(row); set(rows.map((x) => ({ ...x }))); draw(); };
    box.append(add);
  };
  draw();
  return box;
}

// skill: /api/skills 항목, values: step.params(그대로 수정하지 않고 onChange로 알린다), schema: [[name,type],...]
export function buildForm(skill, values, schema, onChange) {
  const form = el("div", "param-form");
  const cur = { ...values };
  const rows = [];
  const refresh = () => rows.forEach(([p, row]) => { row.hidden = !isVisible(p, cur); });
  for (const p of skill.params) {
    const row = el("div", "param"); row.dataset.param = p.name;
    const label = el("label", "", p.label || p.name);
    const w = widget(p, cur[p.name], schema, (v) => {
      if (v === undefined) delete cur[p.name]; else cur[p.name] = v;
      refresh(); onChange(p.name, v);
    });
    row.append(label, w);
    if (p.help) row.append(el("div", "help", p.help));
    rows.push([p, row]); form.append(row);
  }
  refresh();
  return form;
}
