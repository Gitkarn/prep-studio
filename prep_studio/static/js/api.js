export async function api(method, path, body) {
  const r = await fetch("/api" + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  let data = null;
  try { data = await r.json(); } catch { /* 본문 없음 */ }
  if (!r.ok) {
    const d = data && data.detail;
    // FastAPI 검증 오류(422)는 {loc, msg} 객체 목록이다
    const fmt = (x) => (typeof x === "string" ? x : x && x.msg ? `${(x.loc || []).filter((k) => k !== "body").join(".")}: ${x.msg}` : JSON.stringify(x));
    const e = new Error(Array.isArray(d) ? d.map(fmt).join("; ") : typeof d === "object" && d ? fmt(d) : d || r.statusText);
    e.status = r.status;
    throw e;
  }
  return data;
}
export const get = (p) => api("GET", p);
export const post = (p, b) => api("POST", p, b || {});
export const put = (p, b) => api("PUT", p, b);
export const del = (p) => api("DELETE", p);
export const patch = (p, b) => api("PATCH", p, b);
