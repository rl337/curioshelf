import { api } from "./api.js";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => {
    el.textContent = "";
  }, 3200);
}

function setStatus(data) {
  const bar = $("#status-bar");
  const p = data.project || {};
  const c = data.counts || {};
  if (!p.loaded) {
    bar.textContent = "No project" + (data.cms_open ? " · CMS open" : "");
    return;
  }
  bar.textContent = [
    p.name || "project",
    `${c.sources || 0} src`,
    `${c.objects || 0} obj`,
    `${c.templates || 0} tmpl`,
    data.cms_open ? "CMS open" : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

function showTab(name) {
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  $$(".panel").forEach((p) => {
    const on = p.id === `panel-${name}`;
    p.hidden = !on;
    p.classList.toggle("active", on);
  });
}

async function refresh() {
  const st = await api.status();
  setStatus(st);
  await Promise.all([renderSources(), renderTemplates(), renderObjects()]);
  return st;
}

async function renderSources() {
  const { sources } = await api.sources();
  const body = $("#sources-body");
  body.innerHTML = "";
  for (const s of sources) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${esc(s.id)}</td><td>${esc(s.file_path)}</td><td>${esc(s.file_type)}</td><td>${s.width}×${s.height}</td><td>${(s.slices || []).length}</td>`;
    body.appendChild(tr);
  }
}

async function renderTemplates() {
  const { templates } = await api.templates();
  const list = $("#templates-list");
  list.innerHTML = "";
  const sel = $("#object-template");
  const current = sel.value;
  sel.innerHTML = `<option value="">— none —</option>`;
  for (const t of templates) {
    const card = document.createElement("article");
    card.className = "card";
    card.dataset.testid = `template-${t.name}`;
    card.innerHTML = `<h3>${esc(t.name)}</h3><div class="meta">${esc(t.description || "")}</div><div class="meta">views: ${(t.required_views || []).map(esc).join(", ")}</div>`;
    list.appendChild(card);
    const opt = document.createElement("option");
    opt.value = t.name;
    opt.textContent = t.name;
    sel.appendChild(opt);
  }
  if ([...sel.options].some((o) => o.value === current)) sel.value = current;
}

async function renderObjects() {
  const { objects } = await api.objects();
  const list = $("#objects-list");
  list.innerHTML = "";
  for (const o of objects) {
    const comp = o.completeness || {};
    const keys = Object.keys(comp);
    const done = keys.filter((k) => comp[k]).length;
    const pct = keys.length ? Math.round((100 * done) / keys.length) : 0;
    const card = document.createElement("article");
    card.className = "card";
    card.dataset.testid = `object-${o.id}`;
    card.innerHTML = `
      <h3>${esc(o.name)}</h3>
      <div class="meta">id ${esc(o.id)} · template ${esc(o.template_name || "—")}</div>
      <div class="meta">missing: ${(o.missing_views || []).map(esc).join(", ") || "none"}</div>
      <div class="progress" title="${pct}%"><span style="width:${pct}%"></span></div>`;
    list.appendChild(card);
  }
}

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function log(el, data) {
  el.textContent = typeof data === "string" ? data : JSON.stringify(data, null, 2);
}

function wire() {
  $$(".tab").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));
  $("#btn-refresh").addEventListener("click", () => refresh().then(() => toast("Refreshed")));

  $("#form-create").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await api.createProject({
        name: fd.get("name"),
        path: fd.get("path") || null,
        author: fd.get("author") || "",
        mode: fd.get("mode"),
        universe_id: fd.get("universe_id") || null,
      });
      log($("#project-log"), res);
      setStatus(res);
      toast("Project created");
      await refresh();
    } catch (err) {
      log($("#project-log"), String(err));
    }
  });

  $("#form-open").addEventListener("submit", async (e) => {
    e.preventDefault();
    const path = new FormData(e.target).get("path");
    try {
      const res = await api.openProject(path);
      log($("#project-log"), res);
      setStatus(res);
      toast("Project opened");
      await refresh();
    } catch (err) {
      log($("#project-log"), String(err));
    }
  });

  $("#btn-save").addEventListener("click", async () => {
    try {
      const res = await api.saveProject();
      log($("#project-log"), res);
      toast("Saved");
    } catch (err) {
      log($("#project-log"), String(err));
    }
  });

  $("#btn-close").addEventListener("click", async () => {
    const res = await api.closeProject();
    log($("#project-log"), res);
    setStatus(res);
    await refresh();
    toast("Closed");
  });

  $("#form-import").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file_path = new FormData(e.target).get("file_path");
    try {
      await api.importSource(file_path);
      toast("Source imported");
      await renderSources();
      await refresh();
    } catch (err) {
      toast(String(err));
    }
  });

  $("#form-template").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const views = String(fd.get("required_views") || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    try {
      await api.createTemplate({
        name: fd.get("name"),
        description: fd.get("description") || "",
        required_views: views,
      });
      toast("Template created");
      await renderTemplates();
      await refresh();
    } catch (err) {
      toast(String(err));
    }
  });

  $("#form-object").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api.createObject({
        name: fd.get("name"),
        template_name: fd.get("template_name") || null,
      });
      toast("Object created");
      await renderObjects();
      await refresh();
    } catch (err) {
      toast(String(err));
    }
  });

  $("#form-cms-open").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await api.cmsOpen({
        universe: fd.get("universe"),
        repo_root: fd.get("repo_root") || null,
        principal: fd.get("principal") || "rafe.eggleston",
      });
      log($("#cms-log"), res);
      setStatus(res);
      toast("CMS open");
    } catch (err) {
      log($("#cms-log"), String(err));
    }
  });

  $("#btn-cms-close").addEventListener("click", async () => {
    const res = await api.cmsClose();
    log($("#cms-log"), res);
    setStatus(await api.status());
    toast("CMS closed");
  });

  $("#btn-cms-list-uni").addEventListener("click", async () => {
    const root = new FormData($("#form-cms-open")).get("repo_root");
    try {
      const res = await api.cmsUniverses(root || null);
      log($("#cms-log"), res);
    } catch (err) {
      log($("#cms-log"), String(err));
    }
  });

  $("#form-cms-ls").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await api.cmsLs({
        rev: fd.get("rev") || "main",
        type: fd.get("type") || null,
      });
      log($("#cms-log"), res);
    } catch (err) {
      log($("#cms-log"), String(err));
    }
  });

  $("#form-cms-show").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await api.cmsShow({
        rev: fd.get("rev") || "main",
        record_id: fd.get("record_id"),
      });
      log($("#cms-log"), res);
    } catch (err) {
      log($("#cms-log"), String(err));
    }
  });

  $("#form-cms-op").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    let params = {};
    try {
      params = JSON.parse(fd.get("params") || "{}");
    } catch (err) {
      log($("#cms-log"), `params JSON: ${err}`);
      return;
    }
    try {
      const res = await api.cmsExecute({ name: fd.get("name"), params });
      log($("#cms-log"), res);
    } catch (err) {
      log($("#cms-log"), String(err));
    }
  });
}

async function boot() {
  wire();
  try {
    await api.health();
    const ops = await api.cmsOps();
    const dl = $("#cms-op-names");
    for (const op of ops.ops || []) {
      const o = document.createElement("option");
      o.value = op.name;
      dl.appendChild(o);
    }
    await refresh();
  } catch (err) {
    toast(`API unavailable: ${err}`);
  }
}

boot();
