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
  fixed: false, // a server fixed to one project (hosted): no server paths, no FOLK-only tools
  catalogue: null, // kinds, entities and cells of the project (GET /catalogue)
  picked: new Set(), // entities ticked in the list, to be grouped into one object
};

/** The Structure list for a project catalogue: its own kinds, with counts. */
function catalogueStructure() {
  const cat = state.catalogue;
  if (!cat || !cat.kinds.length) return null;
  return [
    {
      section: "Kinds",
      items: [
        { id: "all", label: "All entities", kind: null, count: cat.entities.length },
        ...cat.kinds.map((k) => ({ id: k.id, label: k.label || k.id, kind: k.id, count: k.count })),
      ],
    },
  ];
}

function structureGroups() {
  return catalogueStructure() || STRUCTURE;
}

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
  if (st.fixed !== undefined) applyHosted(!!st.fixed);
  const title = $("#workspace-title");
  const chip = $("#principal-chip");
  if (cms.open) {
    if (cms.run_id) {
      title.textContent = cms.run_id;
    } else {
      title.textContent = cms.universe || "Universe";
    }
    chip.textContent = state.fixed ? "" : cms.principal || "—";
  } else {
    title.textContent = "CurioShelf";
    chip.textContent = "—";
  }
  chip.hidden = state.fixed || !chip.textContent;
}

/** A hosted (fixed-project) server: hide what needs a server path or is FOLK-only. */
function applyHosted(fixed) {
  if (state.fixed === fixed && applyHosted.done) return;
  applyHosted.done = true;
  state.fixed = fixed;
  $$("[data-hosted-hide]").forEach((el) => (el.hidden = fixed));
  for (const el of $$("#form-cms-open label:has([name=rev]), #btn-cms-close")) el.hidden = fixed;
  for (const t of ["runs", "editorial", "interactive", "ops"]) {
    const btn = $(`.tool[data-tool="${t}"]`);
    if (btn) btn.hidden = fixed;
  }
  const hint = $("#workspace-popover .hint");
  if (hint && fixed) hint.textContent = "A universe is a sqlite database inside this project.";
}

function showTool(name) {
  state.tool = name;
  $$(".tool").forEach((t) => t.classList.toggle("active", t.dataset.tool === name));
  $$(".tool-root").forEach((root) => {
    root.hidden = root.id !== `tool-${name}`;
  });
  if (name === "runs") renderRuns();
  if (name === "media") renderMedia();
  if (name === "l10n") renderL10n();
  if (name === "changes") renderChanges();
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
  for (const group of structureGroups()) {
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
      const n = item.count ?? (state.structureId === item.id ? state.entities.length : 0);
      const count = n ? `<span class="pane-count">${n}</span>` : "";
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
  for (const g of structureGroups()) {
    const found = g.items.find((i) => i.id === id);
    if (found) return found;
  }
  return structureGroups()[0].items[0];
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
    if (state.catalogue) {
      const box = document.createElement("input");
      box.type = "checkbox";
      box.className = "pick";
      box.title = "Tick entities to group them into one object";
      box.checked = state.picked.has(e.id);
      box.addEventListener("change", () => {
        if (box.checked) state.picked.add(e.id);
        else state.picked.delete(e.id);
        renderGroupBar();
      });
      li.appendChild(box);
    }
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

function renderGroupBar() {
  const n = state.picked.size;
  $("#group-bar").hidden = !state.catalogue || n === 0;
  $("#group-count").textContent = `${n} selected`;
}

/* ——— Repair: facets into objects, objects back into facets, links ——— */

/** The longest shared prefix of the ids, trimmed back to a separator: robin-walk-1, robin-idle -> robin. */
function commonObjectId(ids) {
  if (!ids.length) return "";
  let p = ids[0];
  for (const id of ids) while (!id.startsWith(p)) p = p.slice(0, -1);
  p = p.replace(/[-_.:]+$/, "");
  return ids.length > 1 && p ? p : ids[0];
}

function groupSpec(ids) {
  const object = commonObjectId(ids);
  return {
    verb: "merge_into_object",
    title: "Group into one object",
    help: "Each entity becomes a variant of the object: its cells become <variant>.<view> and the entity itself goes away.",
    fields: [{ name: "object_id", label: "Object id", value: object }],
    members: ids.map((id) => ({
      entity: id,
      variant: id.startsWith(object + "-") ? id.slice(object.length + 1) : id === object ? "base" : id,
    })),
  };
}

function openRepair(spec) {
  $("#pane-document").hidden = false;
  $("#doc-footer").hidden = true;
  const members = (spec.members || [])
    .map(
      (m, i) => `<div class="repair-row"><code>${esc(m.entity)}</code> becomes variant
        <input data-member="${i}" value="${esc(m.variant)}" /></div>`
    )
    .join("");
  const fields = (spec.fields || [])
    .map(
      (f) => `<label class="repair-field"><span>${esc(f.label)}</span>
        <input data-field="${esc(f.name)}" value="${esc(f.value ?? "")}" ${f.readonly ? "readonly" : ""} /></label>`
    )
    .join("");
  $("#doc-body").innerHTML = `
    <h1 class="doc-title-lg">${esc(spec.title)}</h1>
    <p class="muted">${esc(spec.help || "")}</p>
    <div class="repair-form">${fields}${members}</div>
    <div class="repair-actions">
      <button type="button" id="repair-preview">Preview</button>
      <button type="button" id="repair-apply" class="primary">Apply</button>
      <button type="button" id="repair-cancel" class="quiet">Cancel</button>
    </div>
    <pre class="repair-result" id="repair-result"></pre>`;
  const collect = () => {
    const params = { ...(spec.fixed || {}) };
    $("#doc-body").querySelectorAll("[data-field]").forEach((i) => (params[i.dataset.field] = i.value.trim()));
    if (spec.members) {
      params.members = spec.members.map((m, i) => ({
        entity: m.entity,
        variant: $(`#doc-body [data-member="${i}"]`).value.trim(),
      }));
    }
    return params;
  };
  const run = async (dry) => {
    const out = $("#repair-result");
    out.textContent = "…";
    try {
      const res = await api.studioDo(spec.verb, { ...collect(), dry_run: dry, origin: "studio-ui" });
      const c = res.counts || {};
      const sum = Object.entries(c)
        .map(([t, r]) => `${t}: ` + Object.entries(r).filter(([, n]) => n).map(([k, n]) => `${n} ${k}`).join(", "))
        .join("\n");
      out.textContent = `${dry ? "Preview (nothing changed)" : "Done"}\n${sum}\n\n` +
        (res.changes || []).slice(0, 60).map((x) => `${x.what.padEnd(8)} ${x.type} ${x.key}`).join("\n");
      if (!dry) {
        state.picked.clear();
        renderGroupBar();
        toast(`Saved as ${res.changeset}`);
        await refresh();
        const target = spec.after || collect().object_id || collect().source;
        if (target && catalogueEntity(target)) openDocument(target, { reset: true });
      }
    } catch (err) {
      const d = err?.data?.detail?.error || err?.data?.detail || err?.message || err;
      out.textContent = `Not done: ${typeof d === "string" ? d : JSON.stringify(d)}`;
    }
  };
  $("#repair-preview").addEventListener("click", () => run(true));
  $("#repair-apply").addEventListener("click", () => run(false));
  $("#repair-cancel").addEventListener("click", () =>
    state.selectedId ? openDocument(state.selectedId, { reset: true }) : ($("#pane-document").hidden = true)
  );
}

function repairButtons(cat) {
  const bits = [];
  if (!cat.variants?.length) {
    bits.push(`<button type="button" data-repair="group">Group into object…</button>`);
  }
  bits.push(`<button type="button" data-repair="link">Add link…</button>`);
  const links = Object.entries(cat.links || {})
    .map(
      ([rel, to]) => `<li><span class="meta">${esc(rel)}</span> → <a href="#" data-walk="${esc(to)}">${esc(to)}</a>
        <button type="button" class="quiet" data-unlink="${esc(rel)}">Remove</button></li>`
    )
    .join("");
  return `<div class="doc-section"><h2>Repair</h2><div class="repair-actions">${bits.join("")}</div>
    ${links ? `<ul class="link-list">${links}</ul>` : ""}</div>`;
}

function wireRepair(cat) {
  const body = $("#doc-body");
  body.querySelector('[data-repair="group"]')?.addEventListener("click", () => {
    const ids = [...new Set([cat.id, ...state.picked])];
    openRepair(groupSpec(ids));
  });
  body.querySelector('[data-repair="link"]')?.addEventListener("click", () =>
    openRepair({
      verb: "link_entities",
      title: `Link ${cat.id}`,
      help: "Point this entity at another by a named relation (for example next).",
      fields: [
        { name: "source", label: "From", value: cat.id, readonly: true },
        { name: "relation", label: "Relation", value: "next" },
        { name: "target", label: "To (entity id)", value: "" },
      ],
    })
  );
  body.querySelectorAll("[data-unlink]").forEach((b) =>
    b.addEventListener("click", () =>
      openRepair({
        verb: "unlink_entities",
        title: `Remove ${b.dataset.unlink} link`,
        fields: [
          { name: "source", label: "From", value: cat.id, readonly: true },
          { name: "relation", label: "Relation", value: b.dataset.unlink, readonly: true },
        ],
      })
    )
  );
  body.querySelectorAll("[data-variant-op]").forEach((b) =>
    b.addEventListener("click", () => {
      const variant = b.dataset.variant;
      const op = b.dataset.variantOp;
      const common = [
        { name: "object_id", label: "Object", value: cat.id, readonly: true },
        { name: "variant", label: "Variant", value: variant, readonly: true },
      ];
      if (op === "split")
        openRepair({
          verb: "split_variant",
          title: `Split ${variant} out of ${cat.id}`,
          help: "The variant becomes an entity of its own again.",
          fields: [...common, { name: "new_id", label: "New entity id", value: `${cat.id}-${variant}` }],
          after: `${cat.id}-${variant}`,
        });
      else if (op === "rename")
        openRepair({
          verb: "rename_variant",
          title: `Rename ${variant}`,
          fields: [...common, { name: "to", label: "New name", value: variant }],
          after: cat.id,
        });
      else
        openRepair({
          verb: "move_variant",
          title: `Move ${variant} to another object`,
          help: "The destination must already exist and be the same kind.",
          fields: [...common, { name: "to_object", label: "Move to object", value: "" }, { name: "as_variant", label: "As variant (optional)", value: variant }],
          after: cat.id,
        });
    })
  );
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
  const cat = catalogueEntity(res.local_id || res.id);
  const totals = res.edge_totals || {};
  $("#doc-type").textContent = res.kind || "document";
  $("#doc-status").textContent = res.origin || "document";
  $("#doc-edge-summary").textContent =
    `${totals.total || 0} edges · ${totals.out || 0} out · ${totals.in || 0} in`;
  $("#doc-id-foot").textContent = res.id || res.local_id || "";

  const attrs = (res.attributes || [])
    .filter((a) => !(cat && a.label === "Id")) // the ID field above already says it
    .map(
      (a) => `<div class="field">
        <span class="field-label">${esc(cat && a.label === "Significance" ? "Status" : a.label)}</span>
        <div class="field-value">${esc(a.value)}</div>
      </div>`
    )
    .join("");

  let statesHtml = "";
  if (!cat && (res.states || []).length) {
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
    ${cat ? `<div class="doc-section"><h2>Cells <span class="count">${Object.keys(cat.cells).length}</span></h2><div id="cells-slot" class="cells"></div></div>` : ""}
    ${cat ? repairButtons(cat) : ""}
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

  if (cat) {
    fillCells(cat.id);
    wireRepair(cat);
  }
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

/* ——— Media (every filled cell of the project, as a grid) ——— */

function renderMedia() {
  const grid = $("#media-body");
  const cat = state.catalogue;
  const sel = $("#media-kind");
  if (!cat) {
    grid.innerHTML = `<p class="pane-empty">Nothing in this project's catalogue yet. Import a stream to fill it.</p>`;
    sel.innerHTML = "";
    $("#media-count").textContent = "";
    return;
  }
  if (!sel.options.length) {
    sel.innerHTML =
      `<option value="">All kinds</option>` +
      cat.kinds.map((k) => `<option value="${esc(k.id)}">${esc(k.label || k.id)} (${k.count})</option>`).join("");
    sel.addEventListener("change", renderMedia);
    $("#media-filter").addEventListener("input", renderMedia);
  }
  const kind = sel.value;
  const q = $("#media-filter").value.trim().toLowerCase();
  const rows = [];
  for (const e of cat.entities) {
    if ((kind && e.kind !== kind) || (q && !`${e.name} ${e.id}`.toLowerCase().includes(q))) continue;
    for (const [name, c] of Object.entries(e.cells)) rows.push([e, name, c]);
  }
  $("#media-count").textContent = `${rows.length} cells`;
  grid.innerHTML = "";
  for (const [e, name, c] of rows.slice(0, 600)) {
    const fig = cellFigure(e, name, c, { link: true });
    fig.tabIndex = 0;
    fig.addEventListener("click", async () => {
      showTool("structure");
      await selectStructure(structureItem("all"), { skipDesk: true });
      openDocument(e.id, { reset: true });
    });
    grid.appendChild(fig);
  }
  if (rows.length > 600) {
    const more = document.createElement("p");
    more.className = "pane-empty";
    more.textContent = `Showing the first 600 of ${rows.length}; narrow with the filters.`;
    grid.appendChild(more);
  }
}

/* ——— Changes (change sets) ——— */

async function renderChanges() {
  const ul = $("#changes-list");
  ul.innerHTML = `<li><p class="pane-empty">Loading…</p></li>`;
  try {
    const res = await api.changesets({ limit: 200 });
    ul.innerHTML = "";
    if (!res.changesets.length) {
      ul.innerHTML = `<li><p class="pane-empty">No imports yet.</p></li>`;
      return;
    }
    for (const c of res.changesets) {
      const moved = Object.values(c.counts || {}).reduce(
        (n, r) => n + (r.created || 0) + (r.updated || 0) + (r.deleted || 0), 0);
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.innerHTML = `<span class="doc-title">${esc(c.origin)} <span class="chip">${esc(c.kind)}</span>${
        c.run_id ? ` <span class="chip">${esc(c.run_id)}</span>` : ""}</span>
        <span class="doc-meta">${esc(c.time)} · ${esc(c.principal || "—")} · ${moved} changed · ${esc(c.id)}</span>`;
      const detail = document.createElement("pre");
      detail.className = "ops-log";
      detail.hidden = true;
      btn.addEventListener("click", async () => {
        if (detail.hidden && !detail.dataset.loaded) {
          const full = await api.changeset(c.id);
          detail.textContent =
            (full.note ? `${full.note}\n\n` : "") +
            (full.changes.length
              ? full.changes.map((x) => `${x.change.padEnd(8)} ${x.record.padEnd(7)} ${x.key}`).join("\n")
              : "no records changed");
          detail.dataset.loaded = "1";
        }
        detail.hidden = !detail.hidden;
      });
      li.append(btn, detail);
      ul.appendChild(li);
    }
  } catch (err) {
    ul.innerHTML = `<li><p class="pane-empty">${esc(err)}</p></li>`;
  }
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
    if (state.fixed && (res.universes || []).length) $("#form-cms-open").universe.value = res.universes[0];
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

async function loadCatalogue() {
  try {
    state.catalogue = await api.catalogue();
  } catch {
    state.catalogue = null; // not a catalogue project (a FOLK-style universe)
  }
}

function catalogueEntity(id) {
  return state.catalogue?.entities.find((e) => e.id === id) || null;
}

/** An image for a cell, fetched on demand (the first time it scrolls into view). */
function lazyThumb(img, sha) {
  const load = () =>
    api.blobUrl(sha).then(
      (u) => (img.src = u),
      () => img.classList.add("broken")
    );
  if (!("IntersectionObserver" in window)) return load();
  const io = new IntersectionObserver((entries) => {
    if (entries.some((e) => e.isIntersecting)) {
      io.disconnect();
      load();
    }
  });
  io.observe(img);
}

/** A sound cell: its view is named `audio`, or it carries a length and no size. */
function isAudioCell(stateName, cell) {
  return stateName.split(".").pop() === "audio" || (cell.media?.duration != null && !cell.media?.width);
}

function audioMeta(media = {}) {
  const bits = [];
  if (media.duration != null) bits.push(`${media.duration < 10 ? media.duration.toFixed(2) : media.duration.toFixed(1)} s`);
  if (media.sample_rate) bits.push(`${media.sample_rate / 1000} kHz`);
  if (media.channels) bits.push(media.channels === 1 ? "mono" : media.channels === 2 ? "stereo" : `${media.channels} ch`);
  return bits.join(" · ");
}

// One sound plays at a time: starting another stops the first.
const player = { audio: null, button: null, sha: null };

function stopPlayer() {
  if (player.audio) player.audio.pause();
  if (player.button) {
    player.button.textContent = "▶";
    player.button.closest(".cell-fig")?.style.setProperty("--played", "0%");
    player.button.classList.remove("playing");
  }
}

async function togglePlay(button, sha) {
  if (player.button === button && player.audio && !player.audio.paused) {
    stopPlayer();
    return;
  }
  stopPlayer();
  button.textContent = "…";
  try {
    const url = await api.audioUrl(sha);
    if (!player.audio) {
      player.audio = new Audio();
      player.audio.addEventListener("timeupdate", () => {
        const d = player.audio.duration;
        if (d && player.button) player.button.closest(".cell-fig")?.style.setProperty("--played", `${(100 * player.audio.currentTime) / d}%`);
      });
      player.audio.addEventListener("ended", stopPlayer);
    }
    player.button = button;
    player.sha = sha;
    player.audio.src = url;
    await player.audio.play();
    button.textContent = "■";
    button.classList.add("playing");
  } catch (err) {
    button.textContent = "▶";
    button.title = `Cannot play this sound here: ${err.message || err}`;
    button.classList.add("broken");
  }
}

function audioFigure(fig, entity, stateName, cell, link) {
  fig.classList.add("audio-fig");
  fig.innerHTML = `<div class="thumb audio"><button type="button" class="play" aria-label="Play ${esc(entity.name)} ${esc(stateName)}">▶</button></div>
    <figcaption><strong>${esc(link ? entity.name : stateName)}</strong>
    <span class="meta">${esc(link ? `${stateName} · ` : "")}${esc(audioMeta(cell.media))}</span></figcaption>`;
  const button = fig.querySelector("button.play");
  button.addEventListener("click", (ev) => {
    ev.stopPropagation();
    togglePlay(button, cell.sha256);
  });
  return fig;
}

function cellFigure(entity, stateName, cell, { link = false } = {}) {
  const fig = document.createElement("figure");
  fig.className = "cell-fig";
  if (isAudioCell(stateName, cell)) return audioFigure(fig, entity, stateName, cell, link);
  const dims = cell.media?.width ? `${cell.media.width}×${cell.media.height}` : "";
  const frames = cell.media?.frames ? ` · ${cell.media.frames} frames` : "";
  fig.innerHTML = `<div class="thumb"><img alt="${esc(entity.name)} ${esc(stateName)}" /></div>
    <figcaption><strong>${esc(link ? entity.name : stateName)}</strong>
    <span class="meta">${esc(link ? stateName : dims + frames)}</span></figcaption>`;
  lazyThumb(fig.querySelector("img"), cell.sha256);
  return fig;
}

function fillCells(entityId) {
  const slot = $("#cells-slot");
  const ent = catalogueEntity(entityId);
  if (!slot || !ent) return;
  const names = Object.keys(ent.cells);
  if (!names.length) {
    slot.innerHTML = `<p class="pane-empty">No cells filled yet</p>`;
    return;
  }
  slot.innerHTML = "";
  // A cell named "<variant>.<view>" is one look of an object with several; plain names are the object's own views.
  const groups = new Map();
  for (const name of names) {
    const dot = name.indexOf(".");
    const variant = dot > 0 ? name.slice(0, dot) : "";
    if (!groups.has(variant)) groups.set(variant, []);
    groups.get(variant).push(name);
  }
  for (const [variant, list] of groups) {
    let into = slot;
    if (variant || groups.size > 1) {
      const head = document.createElement("h4");
      head.className = "variant-head";
      head.innerHTML = `<span>${esc(variant || "default")}</span>` + (variant
        ? ` <span class="variant-ops"><button type="button" class="quiet" data-variant-op="split" data-variant="${esc(variant)}">Split out</button>
            <button type="button" class="quiet" data-variant-op="rename" data-variant="${esc(variant)}">Rename</button>
            <button type="button" class="quiet" data-variant-op="move" data-variant="${esc(variant)}">Move</button></span>` : "");
      slot.appendChild(head);
      into = document.createElement("div");
      into.className = "cell-row";
      slot.appendChild(into);
    }
    for (const name of list) {
      const c = ent.cells[name];
      const view = variant ? name.slice(variant.length + 1) : name;
      const fig = cellFigure(ent, view, c);
      const meta = document.createElement("div");
      meta.className = "cell-meta meta";
      meta.textContent = `sha256 ${c.sha256.slice(0, 12)}…${c.changeset ? ` · ${c.changeset}` : ""}`;
      fig.appendChild(meta);
      into.appendChild(fig);
    }
  }
}

async function refresh() {
  const st = await api.status();
  setWorkspaceChrome(st);
  await loadCatalogue();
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

  $("#group-go").addEventListener("click", () => openRepair(groupSpec([...state.picked])));
  $("#group-clear").addEventListener("click", () => {
    state.picked.clear();
    renderGroupBar();
    renderDocList();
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
  $("#btn-changes-load")?.addEventListener("click", () => renderChanges());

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
    let st = await refresh();
    await renderUniverses();
    if (!(st.cms?.open || st.cms_open) && state.fixed) {
      // a hosted project has one universe of its own: open it rather than ask for a path
      const unis = (await api.cmsUniverses(null)).universes || [];
      if (unis.length === 1) {
        await api.studioDo("open_universe", { universe: unis[0] });
        st = await refresh();
      }
    }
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


// ---- Localization: locales with completeness, and one locale's rows (source | text | status | state) ----
const l10n = { loaded: false, offset: 0, pageSize: 200 };

async function renderL10n(reset = true) {
  const sel = $("#l10n-locale");
  if (!l10n.loaded) {
    try {
      const res = await api.locales();
      sel.innerHTML = "";
      for (const l of res.locales) {
        const c = l.completeness || {};
        const o = document.createElement("option");
        o.value = l.id;
        o.textContent = l.source || l.overlay
          ? `${l.id} · ${l.label}${l.source ? " (source)" : ""}`
          : `${l.id} · ${l.label} · ${c.own}/${c.expected}` +
            (c.stale ? ` · ${c.stale} stale` : "") + (c.fallback ? ` · ${c.fallback} fallback` : "") +
            (c.missing ? ` · ${c.missing} missing` : "");
        sel.appendChild(o);
      }
      if (res.source) sel.value = res.source;
      for (const id of ["l10n-locale", "l10n-origin", "l10n-scope"]) $(`#${id}`).addEventListener("change", () => renderL10n());
      let t;
      $("#l10n-q").addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => renderL10n(), 250); });
      $("#l10n-more").addEventListener("click", () => renderL10n(false));
      l10n.loaded = true;
    } catch (err) {
      $("#l10n-summary").textContent = String(err);
      return;
    }
  }
  if (reset) l10n.offset = 0;
  const body = $("#l10n-body");
  if (reset) body.innerHTML = "";
  try {
    const v = await api.l10nView(sel.value, {
      origin: $("#l10n-origin").value, scope: $("#l10n-scope").value, q: $("#l10n-q").value,
      offset: l10n.offset, limit: l10n.pageSize,
    });
    const scopeSel = $("#l10n-scope");
    if (reset && scopeSel.dataset.locale !== v.locale) {
      const keep = scopeSel.value;
      scopeSel.innerHTML = `<option value="">All scopes</option>` + v.scopes.map((x) => `<option>${esc(x)}</option>`).join("");
      scopeSel.value = v.scopes.includes(keep) ? keep : "";
      scopeSel.dataset.locale = v.locale;
    }
    if (!body.firstChild) {
      body.innerHTML = `<table><thead><tr><th>Key</th><th>Source</th><th>${esc(v.locale)}</th><th>Status</th><th>State</th></tr></thead><tbody></tbody></table>`;
    }
    const tb = $("tbody", body);
    for (const r of v.rows) {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td class="mono">${esc(r.key)}${r.entity ? ` <span class="chip">${esc(r.entity)}</span>` : ""}</td>
        <td>${esc(r.source ?? "")}</td><td${r.origin === "missing" ? ' class="meta"' : ""}>${esc(r.text ?? "—")}</td>
        <td><span class="chip l10n-${esc(r.origin)}">${esc(r.origin)}${r.from && r.from !== v.locale ? ` ← ${esc(r.from)}` : ""}</span></td>
        <td>${esc(r.state ?? "")}</td>`;
      tb.appendChild(tr);
    }
    l10n.offset += v.rows.length;
    $("#l10n-count").textContent = `${v.total} strings`;
    $("#l10n-summary").textContent = v.total ? `Showing ${l10n.offset} of ${v.total}` : "No strings match.";
    $("#l10n-more").hidden = l10n.offset >= v.total;
  } catch (err) {
    $("#l10n-summary").textContent = String(err);
  }
}
