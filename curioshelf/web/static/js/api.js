/** Thin fetch wrapper for /api/v1 — shared by UI and easy to call from agents. */

// A multi-project server serves each project under /api/v1/projects/<name>; the UI picks one with ?project=<name>
// (the hub's chooser links to it). The hub itself serves a project chooser at / when no project is given.
function chosenProject() {
  return new URLSearchParams(window.location.search).get("project") || "";
}
const PROJECT = chosenProject();
const BASE = PROJECT ? `/api/v1/projects/${encodeURIComponent(PROJECT)}` : "/api/v1";

const TOKEN_KEY = "curioshelf.token";

function storedToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || "";
  } catch {
    return "";
  }
}

function askForToken() {
  const t = window.prompt("This CurioShelf needs an access token (curioshelf-web issue-token):");
  if (!t) return false;
  try {
    localStorage.setItem(TOKEN_KEY, t.trim());
  } catch {
    /* private mode: token lasts for this request only */
  }
  return true;
}

async function request(method, path, body, retried = false) {
  const opts = {
    method,
    headers: { Accept: "application/json" },
  };
  const token = storedToken();
  if (token) opts.headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(`${BASE}${path}`, opts);
  if (res.status === 401 && !retried) {
    try {
      localStorage.removeItem(TOKEN_KEY);
    } catch {
      /* ignore */
    }
    if (askForToken()) return request(method, path, body, true);
  }
  const text = await res.text();
  let data;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    const detail = data.detail || data.error || res.statusText;
    const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

const _blobs = new Map();
function blobUrl(sha) {
  if (!_blobs.has(sha)) {
    const headers = {};
    const token = storedToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    _blobs.set(
      sha,
      fetch(`${BASE}/blobs/${sha}`, { headers })
        .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(`blob ${r.status}`))))
        .then((b) => URL.createObjectURL(b))
    );
  }
  return _blobs.get(sha);
}

function qs(params) {
  const parts = [];
  for (const [k, v] of Object.entries(params || {})) {
    if (v === undefined || v === null || v === "") continue;
    parts.push(`${encodeURIComponent(k)}=${encodeURIComponent(v)}`);
  }
  return parts.length ? `?${parts.join("&")}` : "";
}

export const api = {
  health: () => request("GET", "/health"),
  status: () => request("GET", "/status"),
  createProject: (body) => request("POST", "/project/create", body),
  openProject: (path) => request("POST", "/project/open", { path }),
  saveProject: () => request("POST", "/project/save"),
  closeProject: () => request("POST", "/project/close"),
  sources: () => request("GET", "/sources"),
  importSource: (file_path) => request("POST", "/sources/import", { file_path }),
  objects: () => request("GET", "/objects"),
  createObject: (body) => request("POST", "/objects", body),
  assignTemplate: (body) => request("POST", "/objects/assign-template", body),
  createSlice: (body) => request("POST", "/objects/slices", body),
  templates: () => request("GET", "/templates"),
  createTemplate: (body) => request("POST", "/templates", body),
  cmsOpen: (body) => request("POST", "/cms/open", body),
  cmsOpenRun: (body) => request("POST", "/cms/open-run", body),
  cmsClose: () => request("POST", "/cms/close"),
  cmsLs: (body) => request("POST", "/cms/ls", body),
  cmsShow: (body) => request("POST", "/cms/show", body),
  cmsMediaAdd: (body) => request("POST", "/cms/media-add", body),
  cmsOps: () => request("GET", "/cms/ops"),
  cmsExecute: (body) => request("POST", "/cms/execute", body),
  cmsUniverses: (repo_root) => request("GET", `/cms/universes${qs({ repo_root })}`),
  cmsEntities: (params) => request("GET", `/cms/entities${qs(params)}`),
  cmsEntity: (id, rev = "main") =>
    request("GET", `/cms/entities/${encodeURIComponent(id)}${qs({ rev })}`),
  cmsRefs: (params) => request("GET", `/cms/refs${qs(params)}`),
  cmsWorkAreas: () => request("GET", "/cms/work-areas"),
  cmsRuns: (repo_root) => request("GET", `/cms/runs${qs({ repo_root })}`),
  /** Studio desk verbs — same surface as StudioHarness (no Chromium). */
  studioObserve: () => request("GET", "/studio/observe"),
  studioVerbs: () => request("GET", "/studio/verbs"),
  catalogue: () => request("GET", "/catalogue"),
  changesets: (params) => request("GET", `/changesets${qs(params)}`),
  changeset: (id) => request("GET", `/changesets/${encodeURIComponent(id)}`),
  /** A blob as an object URL (fetched with the token, so it works with token auth as well as mutual TLS). */
  blobUrl: (sha) => blobUrl(sha),
  studioDo: (verb, params = {}) => request("POST", "/studio/do", { verb, params }),
  toolsList: (group) => request("GET", `/tools${qs({ group })}`),
  toolsExecute: (name, params = {}) =>
    request("POST", "/tools/execute", { name, params }),
};
