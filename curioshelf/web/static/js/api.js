/** Thin fetch wrapper for /api/v1 — shared by UI and easy to call from agents. */

const BASE = "/api/v1";

async function request(method, path, body) {
  const opts = {
    method,
    headers: { Accept: "application/json" },
  };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(`${BASE}${path}`, opts);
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
  cmsClose: () => request("POST", "/cms/close"),
  cmsLs: (body) => request("POST", "/cms/ls", body),
  cmsShow: (body) => request("POST", "/cms/show", body),
  cmsMediaAdd: (body) => request("POST", "/cms/media-add", body),
  cmsOps: () => request("GET", "/cms/ops"),
  cmsExecute: (body) => request("POST", "/cms/execute", body),
  cmsUniverses: (repo_root) => {
    const q = repo_root ? `?repo_root=${encodeURIComponent(repo_root)}` : "";
    return request("GET", `/cms/universes${q}`);
  },
};
