import { api } from "./api.js";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

/** Structure desk — Sanity-style type list for FOLK checkout + VCS record kinds. */
const STRUCTURE = [
  { section: "Checkout", items: [
    { id: "all", label: "All entities", kind: null },
    { id: "character", label: "Characters", kind: "character" },
    { id: "setting", label: "Settings", kind: "setting" },
    { id: "prop", label: "Props", kind: "prop" },
    { id: "group", label: "Groups", kind: "group" },
  ]},
  { section: "VCS records", items: [
    { id: "agent", label: "Agents", kind: "agent" },
    { id: "place", label: "Places", kind: "place" },
    { id: "thing", label: "Things", kind: "thing" },
    { id: "look", label: "Looks", kind: "look" },
    { id: "concept", label: "Concepts", kind: "concept" },
    { id: "collective", label: "Collectives", kind: "collective" },
    { id: "media", label: "Media", kind: "media" },
    { id: "source", label: "Sources", kind: "source" },
  ]},
];

const state = {
  tool: "structure",
  structureId: "all",
  entities: [],
  filter: "",
  selectedId: null,
  trail: [],
  cms: { open: false },
};

function toast(msg) {
  const el = $("#toast");
  el.hidden = false;
  el.textContent = msg;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => {
    el.hidden = true;
    el.textContent = "";
  }, 3200);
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

function repoRoot() {
  return new FormData($("#form-cms-open")).get("repo_root") || "";
}

function globalRev() {
  return $("#global-rev")?.value || "main";
}

function principal() {
  return new FormData($("#form-cms-open")).get("principal") || "rafe.eggleston";
}

/* ——— Chrome ——— */

function setWorkspaceChrome(st) {
  const cms = st.cms || {};
  state.cms = cms;
  const title = $("#workspace-title");
  const chip = $("#principal-chip");
  if (cms.open) {
    if (cms.run_id) {
      title.textContent = cms.run_id;
    } else {
      title.textContent = cms.universe || "Universe";
    }
    chip.textContent = cms.principal || "—";
  } else {
    title.textContent = "CurioShelf";
    chip.textContent = "—";
  }
}

function showTool(name) {
  state.tool = name;
  $$(".tool").forEach((t) => t.classList.toggle("active", t.dataset.tool === name));
  $$(".tool-root").forEach((root) => {
    root.hidden = root.id !== `tool-${name}`;
  });
  if (name === "runs") renderRuns();
  if (name === "ops") loadOpsNames();
}

function setPopover(open) {
  $("#workspace-popover").hidden = !open;
}

function setSearch(open) {
  $("#search-overlay").hidden = !open;
  if (open) {
    $("#search-input").value = "";
    $("#search-results").innerHTML = "";
    $("#search-input").focus();
  }
}

/* ——— Structure desk ——— */

function renderStructureList() {
  const ul = $("#structure-list");
  ul.innerHTML = "";
  for (const group of STRUCTURE) {
    const label = document.createElement("li");
    label.className = "section-label";
    label.textContent = group.section;
    ul.appendChild(label);
    for (const item of group.items) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.dataset.structure = item.id;
      btn.classList.toggle("active", state.structureId === item.id);
      const count = state.entities.length && state.structureId === item.id
        ? `<span class="pane-count">${state.entities.length}</span>`
        : "";
      btn.innerHTML = `<span>${esc(item.label)}</span>${count}`;
      btn.addEventListener("click", () => selectStructure(item));
      li.appendChild(btn);
      ul.appendChild(li);
    }
    const div = document.createElement("li");
    div.className = "divider";
    div.setAttribute("aria-hidden", "true");
    ul.appendChild(div);
  }
}

function structureItem(id) {
  for (const g of STRUCTURE) {
    const found = g.items.find((i) => i.id === id);
    if (found) return found;
  }
  return STRUCTURE[0].items[0];
}

function applyObserve(obs) {
  if (!obs) return;
  setWorkspaceChrome({ cms: obs.cms || {} });
  if (obs.structure_id) state.structureId = obs.structure_id;
  if (obs.selected_id !== undefined) state.selectedId = obs.selected_id;
  if (obs.trail) state.trail = obs.trail;
  if (obs.list_filter !== undefined) state.filter = obs.list_filter;
}

async function selectStructure(item, { skipDesk = false } = {}) {
  state.structureId = item.id;
  state.selectedId = null;
  state.trail = [];
  renderStructureList();
  $("#pane-list").hidden = false;
  $("#pane-document").hidden = true;
  $("#list-title").textContent = item.label;
  $("#doc-body").innerHTML = `<p class="pane-empty">Select a document</p>`;
  $("#doc-footer").hidden = true;
  if (!skipDesk) {
    try {
      const res = await api.studioDo("select_structure", { structure_id: item.id });
      applyObserve(res.observe);
    } catch (err) {
      toast(String(err));
    }
  }
  await loadEntities(item.kind);
}

async function loadEntities(kind) {
  const list = $("#doc-list");
  const empty = $("#list-empty");
  const count = $("#list-count");
  list.innerHTML = `<li><p class="pane-empty">Loading…</p></li>`;
  empty.hidden = true;
  try {
    const res = await api.cmsEntities({
      rev: globalRev(),
      kind: kind || null,
    });
    if (!res.ok) {
      list.innerHTML = "";
      empty.hidden = false;
      empty.textContent = res.error || "CMS not open — open a universe first";
      count.textContent = "";
      state.entities = [];
      return;
    }
    state.entities = res.entities || [];
    count.textContent = String(state.entities.length);
    renderDocList();
    renderStructureList();
  } catch (err) {
    list.innerHTML = "";
    empty.hidden = false;
    empty.textContent = String(err);
    count.textContent = "";
    state.entities = [];
  }
}

function filteredEntities() {
  const q = state.filter.trim().toLowerCase();
  if (!q) return state.entities;
  return state.entities.filter((e) => {
    const hay = `${e.name || ""} ${e.id || ""} ${e.kind || ""} ${e.local_id || ""}`.toLowerCase();
    return hay.includes(q);
  });
}

function renderDocList() {
  const list = $("#doc-list");
  const empty = $("#list-empty");
  const rows = filteredEntities();
  list.innerHTML = "";
  if (!rows.length) {
    empty.hidden = false;
    empty.textContent = state.entities.length ? "No matches" : "No documents";
    return;
  }
  empty.hidden = true;
  for (const e of rows) {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.classList.toggle("active", state.selectedId === e.id);
    btn.innerHTML = `
      <span class="doc-title">${esc(e.name || e.local_id || e.id)}</span>
      <span class="doc-meta">${esc(e.kind || "")} · ${esc(e.local_id || e.id)}</span>`;
    btn.addEventListener("click", () => openDocument(e.id, { reset: true }));
    li.appendChild(btn);
    list.appendChild(li);
  }
}

async function openDocument(id, { reset = false } = {}) {
  state.selectedId = id;
  $("#pane-document").hidden = false;
  $("#doc-footer").hidden = false;
  $("#doc-body").innerHTML = `<p class="pane-empty">Loading…</p>`;
  renderDocList();
  try {
    const verb = reset ? "open_document" : "walk";
    const desk = await api.studioDo(verb, { entity_id: id, reset });
    applyObserve(desk.observe);
    const res = await api.cmsEntity(id, globalRev());
    if (!res.ok) {
      $("#doc-body").innerHTML = `<p class="pane-empty">${esc(res.error || "Could not load")}</p>`;
      return;
    }
    const step = { id: res.local_id || res.id, name: res.name, kind: res.kind };
    if (reset) {
      state.trail = [step];
    } else {
      const last = state.trail[state.trail.length - 1];
      if (!last || last.id !== step.id) state.trail.push(step);
    }
    renderDocument(res);
  } catch (err) {
    $("#doc-body").innerHTML = `<p class="pane-empty">${esc(err)}</p>`;
  }
}

function renderEdgeGroups(groups, arrow) {
  if (!groups || !groups.length) {
    return `<p class="pane-empty">None</p>`;
  }
  return groups
    .map((group) => {
      const items = (group.edges || [])
        .map((edge) => {
          const n = edge.neighbor || {};
          const name = n.name || n.id || "?";
          const kind = n.kind || n.type || "";
          const target = n.walkable
            ? `<button type="button" class="neighbor" data-walk="${esc(n.id)}">${esc(name)}</button>`
            : `<span>${esc(name)}</span>`;
          const ctx = n.context
            ? `<span class="context">${esc(n.context)}</span>`
            : "";
          return `<li>
            <span class="arrow">${arrow}</span>
            ${target}
            <span class="chip">${esc(kind)}</span>
            ${ctx}
          </li>`;
        })
        .join("");
      return `<div class="rel-block">
        <h4>${esc(group.relation)} · ${group.count}</h4>
        <ul>${items}</ul>
      </div>`;
    })
    .join("");
}

function renderDocument(res) {
  const totals = res.edge_totals || {};
  $("#doc-type").textContent = res.kind || "document";
  $("#doc-status").textContent = res.origin || "document";
  $("#doc-edge-summary").textContent =
    `${totals.total || 0} edges · ${totals.out || 0} out · ${totals.in || 0} in`;
  $("#doc-id-foot").textContent = res.id || res.local_id || "";

  const attrs = (res.attributes || [])
    .map(
      (a) => `<div class="field">
        <span class="field-label">${esc(a.label)}</span>
        <div class="field-value">${esc(a.value)}</div>
      </div>`
    )
    .join("");

  let statesHtml = "";
  if ((res.states || []).length) {
    statesHtml = `<div class="doc-section">
      <h2>States <span class="count">${res.states.length}</span></h2>
      <ul class="state-list">
        ${res.states
          .map((s) => {
            const note = [s.rationale, s.continuity ? "continuity" : null]
              .filter(Boolean)
              .join(" · ");
            return `<li>
              <span class="state-label">${esc(s.label)}</span>
              ${note ? `<span class="state-note">${esc(note)}</span>` : ""}
            </li>`;
          })
          .join("")}
      </ul>
    </div>`;
  }

  const trailHtml = state.trail.length > 1
    ? `<p class="meta">${state.trail
        .map((s, i) =>
          i < state.trail.length - 1
            ? `<button type="button" class="neighbor" data-trail="${i}">${esc(s.name || s.id)}</button> / `
            : esc(s.name || s.id)
        )
        .join("")}</p>`
    : "";

  $("#doc-body").innerHTML = `
    ${trailHtml}
    <h1 class="doc-title-lg">${esc(res.name || res.local_id || res.id)}</h1>
    <div class="field-grid">
      <div class="field">
        <span class="field-label">ID</span>
        <div class="field-value muted">${esc(res.id || res.local_id)}</div>
      </div>
      ${attrs || `<div class="field"><span class="field-label">Attributes</span><div class="field-value muted">None</div></div>`}
    </div>
    ${statesHtml}
    <div class="doc-section">
      <h2>Relationships</h2>
      <div class="edge-columns">
        <div class="edge-col">
          <h3>Outgoing (${totals.out || 0})</h3>
          ${renderEdgeGroups(res.outgoing, "→")}
        </div>
        <div class="edge-col">
          <h3>Incoming (${totals.in || 0})</h3>
          ${renderEdgeGroups(res.incoming, "←")}
        </div>
      </div>
    </div>`;

  $("#doc-body").querySelectorAll("[data-walk]").forEach((btn) => {
    btn.addEventListener("click", () => openDocument(btn.getAttribute("data-walk")));
  });
  $("#doc-body").querySelectorAll("[data-trail]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const i = Number(btn.getAttribute("data-trail"));
      const step = state.trail[i];
      state.trail = state.trail.slice(0, i + 1);
      openDocument(step.id);
    });
  });
}

/* ——— Runs ——— */

async function openRun(runId) {
  try {
    const res = await api.studioDo("open_run", {
      run_id: runId,
      repo_root: repoRoot() || null,
      principal: principal(),
    });
    applyObserve(res.observe);
    toast(`Opened run ${runId}`);
    setPopover(false);
    showTool("structure");
    await selectStructure(structureItem("all"), { skipDesk: true });
  } catch (err) {
    toast(String(err));
  }
}

function runCard(r, { openable = false } = {}) {
  const li = document.createElement("li");
  const btn = document.createElement("button");
  btn.type = "button";
  btn.innerHTML = `
    <span class="doc-title">${esc(r.id)}</span>
    <span class="doc-meta">${esc(r.run_kind || r.kind || "run")} · ${esc(r.status || "—")}${r.has_c23s ? " · c23s" : ""} · ${esc(r.path || "")}</span>`;
  if (openable && r.has_c23s) {
    btn.addEventListener("click", () => openRun(r.id));
  } else {
    btn.disabled = true;
    btn.style.opacity = "0.7";
    btn.style.cursor = "default";
  }
  li.appendChild(btn);
  return li;
}

async function renderRuns() {
  const comic = $("#runs-comic");
  const ingest = $("#runs-ingest");
  const folk = $("#runs-folk");
  const summary = $("#runs-summary");
  comic.innerHTML = ingest.innerHTML = folk.innerHTML = `<li><p class="pane-empty">Loading…</p></li>`;
  try {
    const res = await api.cmsRuns(repoRoot() || null);
    const c = res.counts || {};
    summary.textContent = `${c.comic || 0} comic · ${c.ingest_root || 0} ingest · ${c.folk_checkpoint || 0} checkpoints`;

    comic.innerHTML = "";
    const comics = (res.runs || []).filter((x) => x.kind === "comic");
    for (const r of comics) comic.appendChild(runCard(r, { openable: true }));
    if (!comic.children.length) comic.innerHTML = `<li><p class="pane-empty">None</p></li>`;

    folk.innerHTML = "";
    for (const r of (res.runs || []).filter((x) => x.kind === "folk-checkpoint")) {
      folk.appendChild(runCard(r));
    }
    if (!folk.children.length) folk.innerHTML = `<li><p class="pane-empty">None</p></li>`;

    ingest.innerHTML = "";
    for (const r of res.ingest_roots || []) {
      const li = document.createElement("li");
      li.innerHTML = `<button type="button" disabled style="opacity:0.7;cursor:default">
        <span class="doc-title">${esc(r.id)}</span>
        <span class="doc-meta">${esc((r.commit_id || "").slice(0, 12))} · ${esc(r.status || "")}</span>
      </button>`;
      ingest.appendChild(li);
    }
    if (!ingest.children.length) {
      ingest.innerHTML = `<li><p class="pane-empty">Open a universe to see ingest roots</p></li>`;
    }
  } catch (err) {
    summary.textContent = String(err);
    comic.innerHTML = "";
  }
}

/* ——— Universes / search / ops ——— */

async function renderUniverses() {
  const list = $("#universes-list");
  const dl = $("#universe-names");
  try {
    const res = await api.cmsUniverses(repoRoot() || null);
    list.innerHTML = "";
    dl.innerHTML = "";
    for (const id of res.universes || []) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = id;
      btn.dataset.testid = `universe-${id}`;
      btn.addEventListener("click", () => {
        const form = $("#form-cms-open");
        form.universe.value = id;
        form.requestSubmit();
      });
      list.appendChild(btn);
      const o = document.createElement("option");
      o.value = id;
      dl.appendChild(o);
    }
    if (!(res.universes || []).length) {
      list.innerHTML = `<p class="hint">No universes under ${esc(res.path || "…")}</p>`;
    }
  } catch (err) {
    list.innerHTML = `<p class="hint">${esc(err)}</p>`;
  }
}

function renderSearchResults(q) {
  const ul = $("#search-results");
  ul.innerHTML = "";
  const needle = q.trim().toLowerCase();
  if (!needle) return;
  const hits = state.entities
    .filter((e) => {
      const hay = `${e.name || ""} ${e.id || ""} ${e.kind || ""}`.toLowerCase();
      return hay.includes(needle);
    })
    .slice(0, 40);
  for (const e of hits) {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.innerHTML = `<span class="doc-title">${esc(e.name || e.id)}</span><span class="doc-meta">${esc(e.kind)}</span>`;
    btn.addEventListener("click", () => {
      setSearch(false);
      showTool("structure");
      $("#pane-list").hidden = false;
      openDocument(e.id, { reset: true });
    });
    li.appendChild(btn);
    ul.appendChild(li);
  }
  if (!hits.length) {
    ul.innerHTML = `<li><p class="pane-empty">No matches</p></li>`;
  }
}

async function loadOpsNames() {
  const dl = $("#cms-op-names");
  if (dl.options.length) return;
  try {
    const ops = await api.cmsOps();
    for (const op of ops.ops || []) {
      const o = document.createElement("option");
      o.value = op.name;
      dl.appendChild(o);
    }
  } catch {
    /* ignore */
  }
}

async function refresh() {
  const st = await api.status();
  setWorkspaceChrome(st);
  if (st.cms?.open || st.cms_open) {
    await loadEntities(structureItem(state.structureId).kind);
  }
  return st;
}

/* ——— Wire ——— */

function wire() {
  $$(".tool").forEach((t) =>
    t.addEventListener("click", () => showTool(t.dataset.tool))
  );

  $("#btn-workspace").addEventListener("click", () => {
    const pop = $("#workspace-popover");
    setPopover(pop.hidden);
  });

  document.addEventListener("click", (e) => {
    const pop = $("#workspace-popover");
    if (pop.hidden) return;
    if (pop.contains(e.target) || $("#btn-workspace").contains(e.target)) return;
    setPopover(false);
  });

  $("#btn-search").addEventListener("click", () => setSearch(true));
  $("#search-overlay").addEventListener("click", (e) => {
    if (e.target === $("#search-overlay")) setSearch(false);
  });
  $("#search-input").addEventListener("input", (e) => renderSearchResults(e.target.value));

  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      setSearch(true);
    }
    if (e.key === "Escape") {
      setSearch(false);
      setPopover(false);
    }
  });

  $("#btn-refresh").addEventListener("click", () =>
    refresh().then(() => toast("Refreshed"))
  );

  $$(".pane-collapse").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.getAttribute("data-collapse");
      const pane = $(`#${id}`);
      if (pane) pane.hidden = true;
      if (id === "pane-document") {
        state.selectedId = null;
        renderDocList();
      }
    });
  });

  $("#list-filter").addEventListener("input", (e) => {
    state.filter = e.target.value;
    renderDocList();
  });

  $("#form-cms-open").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const uni = fd.get("universe");
    try {
      const res = await api.studioDo("open_universe", {
        universe: uni,
        repo_root: fd.get("repo_root") || null,
        principal: fd.get("principal") || "rafe.eggleston",
      });
      applyObserve(res.observe);
      toast(`Opened universe ${uni}`);
      setPopover(false);
      showTool("structure");
      await selectStructure(structureItem("all"), { skipDesk: true });
      await renderUniverses();
    } catch (err) {
      toast(String(err));
    }
  });

  $("#btn-cms-close").addEventListener("click", async () => {
    try {
      const res = await api.studioDo("close_universe");
      applyObserve(res.observe);
    } catch {
      await api.cmsClose();
      setWorkspaceChrome(await api.status());
    }
    state.entities = [];
    state.selectedId = null;
    $("#pane-list").hidden = true;
    $("#pane-document").hidden = true;
    renderStructureList();
    toast("Universe closed");
    setPopover(false);
  });

  $("#btn-cms-list-uni").addEventListener("click", () =>
    renderUniverses().then(() => toast("Universes refreshed"))
  );

  $("#btn-runs-load")?.addEventListener("click", () => renderRuns());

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
  renderStructureList();
  showTool("structure");
  try {
    await api.health();
    await loadOpsNames();
    const st = await refresh();
    await renderUniverses();
    if (st.cms?.open || st.cms_open) {
      $("#pane-list").hidden = false;
      await selectStructure(structureItem("all"));
    } else {
      setPopover(true);
    }
  } catch (err) {
    toast(`API unavailable: ${err}`);
    setPopover(true);
  }
}

boot();
