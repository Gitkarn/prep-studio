const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const NUM = /INT|DOUBLE|FLOAT|DECIMAL|REAL/;

function cell(v, type) {
  const td = el("td");
  if (v === null || v === undefined) { td.append(el("span", "null", "∅")); return td; }
  td.textContent = String(v);
  td.title = String(v);
  if (NUM.test(type)) td.className = "num";
  return td;
}

// data: /api/.../preview 의 table 응답. mark: {added:Set, changed:Set}
export function renderTable(data, mark = {}) {
  const wrap = el("div", "table-wrap");
  const t = el("table", "data");
  const head = el("tr");
  data.columns.forEach((c) => {
    const th = el("th", mark.added?.has(c.name) ? "col-added" : mark.changed?.has(c.name) ? "col-changed" : "");
    th.dataset.col = c.name;
    th.append(el("div", "cn", c.name), el("div", "ct", c.type));
    head.append(th);
  });
  const thead = el("thead"); thead.append(head); t.append(thead);
  const body = el("tbody");
  t._types = data.columns.map((c) => c.type);
  t._marks = data.columns.map((c) => (mark.added?.has(c.name) ? "col-added" : mark.changed?.has(c.name) ? "col-changed" : ""));
  t.append(body);
  appendRows(t, data);
  wrap.append(t);
  return wrap;
}

export function appendRows(table, data) {
  const body = table.tBodies[0];
  for (const row of data.rows) {
    const tr = el("tr");
    row.forEach((v, i) => { const td = cell(v, table._types[i]); if (table._marks[i]) td.classList.add(table._marks[i]); tr.append(td); });
    body.append(tr);
  }
}

// 컬럼 이름으로 거르기 (이미 불러온 컬럼 대상)
export function filterColumns(table, q) {
  const needle = q.trim().toLowerCase();
  const ths = [...table.tHead.rows[0].cells];
  ths.forEach((th, i) => {
    const hide = needle && !th.dataset.col.toLowerCase().includes(needle);
    th.hidden = !!hide;
    for (const tr of table.tBodies[0].rows) tr.cells[i].hidden = !!hide;
  });
}
