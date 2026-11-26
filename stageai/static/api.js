// Thin fetch wrapper: JSON in/out, readable errors ({code, message, fix}).
export class ApiError extends Error {
  constructor(status, body) {
    const e = body?.error || {};
    super(e.message || `Request failed (${status})`);
    this.status = status;
    this.code = e.code || 'http_' + status;
    this.fix = e.fix || '';
  }
}

async function handle(res) {
  if (res.ok) {
    const type = res.headers.get('content-type') || '';
    return type.includes('application/json') ? res.json() : res;
  }
  let body = null;
  try { body = await res.json(); } catch { /* not JSON */ }
  if (!body?.error && body?.detail) {
    const d = Array.isArray(body.detail) ? body.detail[0] : body.detail;
    body = { error: { code: 'invalid_data', message: typeof d === 'string' ? d : `${(d.loc || []).slice(1).join('.')}: ${d.msg}` } };
  }
  throw new ApiError(res.status, body);
}

export const api = {
  get: (url) => fetch(url).then(handle),
  json: (method, url, data) => fetch(url, { method, headers: { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data) }).then(handle),
  raw: (url, body, type = 'application/octet-stream') => fetch(url, { method: 'POST', headers: { 'Content-Type': type }, body }).then(handle),
  form: (url, form) => fetch(url, { method: 'POST', body: form }).then(handle),
  blob: async (url, opts) => { const r = await fetch(url, opts); if (!r.ok) await handle(r); return r; },
};

export const assetUrl = (pid, name) => `/api/projects/${pid}/assets/${encodeURIComponent(name)}`;
