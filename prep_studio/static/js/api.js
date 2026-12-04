export async function api(method, path, body) {
  const r = await fetch("/api" + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  let data = null;
  try { data = await r.json(); } catch { /* 본문 없음 */ }
  if (!r.ok) {
    const d = data && data.detail;
    const e = new Error(Array.isArray(d) ? d.join("; ") : d || r.statusText);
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
