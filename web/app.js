// Deadlock Meta Tracker: static dashboard. Reads data/*.json built by `deadtrack site`.
// Everything runs on the viewer's device: sorting, filters and tabs need no server.

const CLIENT_ID = "1575641644974342237";
const TIERS = ["S", "A", "B", "C", "D"];
const LABEL = {
  buff: ["▲", "Buff"], nerf: ["▼", "Nerf"], changed: ["◆", "Changed"], fix: ["🔧", "Fix"],
  new: ["✚", "New"], removed: ["✖", "Removed"], ui: ["·", "Interface"],
};
const VERDICT = {
  buffed: "▲", nerfed: "▼", mixed: "◆", reworked: "✚", changed: "◆", "fixes only": "🔧",
  "interface only": "·", "unlisted change": "?",
};

const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const pct = (x, d = 1) => (x == null ? "–" : `${(100 * x).toFixed(d)}%`);
const signed = (x, d = 1) => (x == null ? "–" : `${x > 0 ? "+" : ""}${x.toFixed(d)}`);
const fmt = (n) => (n == null ? "–" : n.toLocaleString("en-US"));
const cls = (s) => String(s || "").replace(/\s+/g, "-");
const cap = (s) => String(s || "").replace(/^./, (c) => c.toUpperCase());

// ---------------------------------------------------------------- state ----
const state = {
  tab: "overview", bracket: "ranked", window: "current",
  heroSort: { key: "score", dir: -1 }, itemSort: { key: "score", dir: -1 },
  itemCost: "all", itemSlot: "all", heroQuery: "", itemQuery: "",
  changesWindow: "current", changeLabels: new Set(["buff", "nerf", "changed", "new", "removed"]), changeQuery: "",
  detail: null, // {kind: "hero"|"item", id}
};
const data = { meta: null, site: null, changes: {} };

const store = {
  get(k) { try { return localStorage.getItem(`dt:${k}`); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(`dt:${k}`, v); } catch { /* private mode */ } },
};

function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  if (p.get("tab")) state.tab = p.get("tab");
  if (p.get("b")) state.bracket = p.get("b");
  if (p.get("w")) state.window = p.get("w");
  const h = p.get("hero"), i = p.get("item");
  state.detail = h ? { kind: "hero", id: h } : i ? { kind: "item", id: i } : null;
}
function writeHash() {
  const p = new URLSearchParams({ tab: state.tab, b: state.bracket, w: state.window });
  if (state.detail) p.set(state.detail.kind, state.detail.id);
  history.replaceState(null, "", `#${p}`);
  store.set("bracket", state.bracket);
}

// ------------------------------------------------------------- helpers ----
const icon = (kind, id) => {
  const p = data.site?.icons?.[kind === "hero" ? "heroes" : "items"]?.[String(id)];
  return p ? `<img class="ico${kind === "item" ? " sq" : ""}" src="${esc(p)}" alt="" loading="lazy">` : `<span class="ico${kind === "item" ? " sq" : ""}"></span>`;
};
const tierBadge = (t, big = false) => `<span class="tier ${t ? esc(t) : "none"}${big ? " big" : ""}" title="Tier ${esc(t || "–")}">${esc(t || "–")}</span>`;
const bracketLabel = (b) => data.meta.brackets.find((x) => x.name === b)?.label ?? b;
const patchOf = (role) => data.meta.patches[role];
const sample = (b, role) => data.meta.samples?.[b]?.[role] ?? {};

function moveCell(m) {
  if (!m) return `<span class="mv flat">–</span>`;
  const c = m.real ? m.direction : "flat";
  const tip = m.real ? "Beyond sampling noise" : "Within sampling noise";
  return `<span class="mv ${c}" title="${tip} (z ${m.z.toFixed(1)})">${signed(m.diff_points)}${m.real ? " ●" : ""}</span>`;
}
function tierMove(steps) {
  if (steps == null || steps === 0) return "";
  const up = steps > 0;
  return `<span class="mv ${up ? "up" : "down"}" title="Tier ${up ? "up" : "down"} ${Math.abs(steps)} since the previous patch">${(up ? "↑" : "↓").repeat(Math.min(3, Math.abs(steps)))}</span>`;
}
function verdictBadge(v) {
  if (!v) return `<span class="lab flat">–</span>`;
  return `<span class="lab ${cls(v.verdict)}" title="${esc(v.verdict)}">${VERDICT[v.verdict] ?? ""} ${esc(v.verdict)}</span>`;
}
function relTime(iso) {
  if (!iso) return "";
  const mins = Math.round((Date.now() - new Date(iso)) / 60000);
  if (mins < 60) return `${Math.max(0, mins)} min ago`;
  const h = Math.round(mins / 60);
  return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`;
}

function heroRows() {
  return Object.values(data.meta.heroes).map((h) => {
    const e = h.brackets[state.bracket];
    const r = e?.[state.window];
    return r ? { h, e, r } : null;
  }).filter(Boolean);
}
function itemRows() {
  return Object.values(data.meta.items).map((it) => {
    const e = it.brackets[state.bracket];
    const r = e?.[state.window];
    return r ? { it, e, r } : null;
  }).filter(Boolean);
}
function sortBy(rows, sort, getters) {
  const g = getters[sort.key] ?? getters.score;
  return rows.sort((a, b) => {
    const x = g(a), y = g(b);
    if (x == null && y == null) return 0;
    if (x == null) return 1;
    if (y == null) return -1;
    return (x < y ? -1 : x > y ? 1 : 0) * sort.dir;
  });
}

// ------------------------------------------------------------- builds ----
const fmtDate = (iso) => new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const buildsSince = () => (data.meta.builds ?? []).filter((b) => b.after_current_patch);

function buildHtml(b, open = false) {
  const notes = b.is_patch_build ? '<span class="tag">patch notes</span>' : '<span class="tag">no notes</span>';
  const cats = Object.entries(b.categories ?? {}).map(([c, n]) => `${esc(c)} (${n})`).join(", ");
  const ents = (b.entities ?? []).slice(0, open ? 60 : 8).map((e) =>
    `<li><b>${esc(e.hero ? `${e.hero}: ${e.name}` : e.name)}</b>: ${e.edits.map(esc).join("; ")}${e.more ? ` <i>+${e.more} more</i>` : ""}</li>`).join("");
  return `<div class="build"><div class="head"><b>Build ${b.client_version}</b>${notes}
    <span class="when" title="${esc(b.committed_at)}">${esc(fmtDate(b.committed_at))} · ${esc(relTime(b.committed_at))}</span>
    ${b.url ? `<a class="when" href="${esc(b.url)}" target="_blank" rel="noopener">files ↗</a>` : ""}</div>
    <p class="what">${esc(b.summary)}</p>${ents ? `<ul>${ents}</ul>` : ""}
    ${cats ? `<p class="when">Files changed: ${cats}</p>` : ""}</div>`;
}

function renderUpdatePill() {
  const pill = $("#update-pill"), pop = $("#update-pop");
  const builds = data.meta.builds ?? [];
  if (!builds.length) { pill.hidden = true; return; }
  const b = builds[0];
  const since = buildsSince();
  pill.hidden = false;
  pill.title = `Build ${b.client_version} (${fmtDate(b.committed_at)}): ${b.summary}`;
  pill.innerHTML = `<span class="dot" aria-hidden="true"></span><span class="txt">Latest update: build ${b.client_version} · ${esc(relTime(b.committed_at))}${b.is_patch_build ? "" : " · no notes"} — ${esc(b.summary)}</span><span aria-hidden="true">ⓘ</span>`;
  const list = (since.length ? since : builds.slice(0, 1)).slice(0, 10);
  pop.innerHTML = `<h3>${since.length ? `Game updates since ${esc(patchOf("current").title)}` : "Latest game update"}</h3>
    ${list.map((x) => buildHtml(x)).join("")}
    <p class="legend">From the game's own files (SteamTracking/GameTracking-Deadlock), so updates without patch notes show up too. Win rates move only after enough games on the new build.</p>`;
  pill.onclick = (ev) => {
    ev.stopPropagation();
    const open = pop.hidden;
    pop.hidden = !open;
    pill.setAttribute("aria-expanded", String(open));
  };
}

// ------------------------------------------------------------- header ----
function renderHeader() {
  const cur = patchOf("current"), base = patchOf("baseline");
  $("#patch-line").textContent = `${cur?.title ?? ""}${base ? ` · compared with ${base.title}` : ""}`;
  const seg = (el, opts, key) => {
    el.innerHTML = opts.map(([v, l]) => `<button role="radio" aria-checked="${state[key] === v}" data-v="${esc(v)}">${esc(l)}</button>`).join("");
    el.onclick = (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      state[key] = b.dataset.v;
      render();
    };
  };
  seg($("#bracket-seg"), data.meta.brackets.map((b) => [b.name, b.label]), "bracket");
  seg($("#window-seg"), [["current", `This patch`], ["baseline", "Previous patch"]], "window");
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === state.tab)));
  $("#data-age").textContent = `Stats updated ${relTime(data.meta.generated_at)}`;
  renderUpdatePill();
}

// ----------------------------------------------------------- overview ----
function renderOverview() {
  const cur = data.changes.current;
  const samp = sample(state.bracket, state.window);
  const L = data.meta.lists?.[state.bracket] ?? {};
  const rows = heroRows();
  const byTier = Object.fromEntries(TIERS.map((t) => [t, []]));
  rows.sort((a, b) => (b.r.score_z ?? -9) - (a.r.score_z ?? -9)).forEach((x) => byTier[x.r.tier]?.push(x));

  const sm = cur?.summary;
  const heroCounts = sm?.heroes ?? {};
  const countBox = (n, label, c) => `<div class="count"><b class="${c}">${n ?? 0}</b><span>${label}</span></div>`;
  const nameList = (arr, fn) => arr.length ? `<ul class="list">${arr.map(fn).join("")}</ul>` : `<p class="empty">Nothing beyond sampling noise yet.</p>`;
  const findHero = (name) => Object.values(data.meta.heroes).find((h) => h.name === name);
  const heroLi = (name, right) => {
    const h = findHero(name);
    return `<li class="chip-li" data-hero="${h?.id}">${icon("hero", h?.id)}<span class="grow">${esc(name)}</span>${right}</li>`;
  };

  let html = "";
  if (samp.provisional) {
    html += `<p class="notice">${esc(patchOf(state.window).title)} is new: about ${fmt(samp.approx_matches)} ${esc(bracketLabel(state.bracket))} matches so far. Tiers and win rates are provisional and will settle over the next days.</p>`;
  }
  html += `<div class="grid">`;
  if (sm) {
    html += `<section class="card wide"><h2>${esc(cur.title)} <span class="hint">· what changed</span></h2>
      <div class="counts">
        ${countBox(heroCounts.buffed, "heroes buffed", "up")}${countBox(heroCounts.nerfed, "heroes nerfed", "down")}
        ${countBox(heroCounts.mixed, "mixed", "lab mixed")}${countBox(heroCounts.reworked, "reworked", "lab mixed")}
        ${countBox(sm.items?.buffed, "items buffed", "up")}${countBox(sm.items?.nerfed, "items nerfed", "down")}
        ${countBox(sm.unlisted_entities, "changed without notes", "lab changed")}
      </div></section>`;
  }
  html += `<section class="card wide"><h2>Hero tiers <span class="hint">· ${esc(bracketLabel(state.bracket))}, ${state.window === "current" ? "this patch" : "previous patch"}</span></h2><div class="board">`;
  for (const t of TIERS) {
    html += `<div class="board-row">${tierBadge(t, true)}<div class="chips">${byTier[t].map(({ h, e, r }) =>
      `<button class="chip" data-hero="${h.id}" title="${esc(h.name)}: ${pct(r.win_rate)} win, ${pct(r.pick_rate)} pick">${icon("hero", h.id)}${esc(h.name)}${r.provisional ? ' <span class="prov">?</span>' : ""}${state.window === "current" ? tierMove(e.tier_change) : ""}</button>`).join("") || '<span class="empty">–</span>'}</div></div>`;
  }
  html += `</div><p class="legend">Arrows: tier change since the previous patch. ? = few games so far.</p></section>`;

  if (state.window === "current") {
    html += `<section class="card"><h2>Rising <span class="hint">· win rate since the patch</span></h2>${nameList(L.risers ?? [], ([n, d]) => heroLi(n, `<span class="mv up">${signed(d)}</span>`))}</section>`;
    html += `<section class="card"><h2>Falling</h2>${nameList(L.fallers ?? [], ([n, d]) => heroLi(n, `<span class="mv down">${signed(d)}</span>`))}</section>`;
  }
  html += `<section class="card"><h2>Most banned</h2>${nameList(L.most_banned ?? [], ([n, r]) => heroLi(n, `<span class="num">${pct(r)}</span>`))}</section>`;
  const dis = data.meta.lists?.bracket_disagreements ?? [];
  if (dis.length) {
    html += `<section class="card"><h2>High rank sees it differently <span class="hint">· all ranked → Phantom+</span></h2>${nameList(dis.slice(0, 6), (d) =>
      heroLi(d.name, `${tierBadge(d.tiers[0])}→${tierBadge(d.tiers[1])}`))}</section>`;
  }
  // Best items per cost.
  const items = itemRows();
  const costs = [...new Set(items.map((x) => x.it.cost))].sort((a, b) => a - b);
  html += `<section class="card wide"><h2>Top items by cost <span class="hint">· vs same-cost items at the same net worth</span></h2><div class="grid">`;
  for (const c of costs) {
    const top = items.filter((x) => x.it.cost === c).sort((a, b) => (b.r.score_z ?? -9) - (a.r.score_z ?? -9)).slice(0, 4);
    html += `<div><h3 class="sub">${fmt(c)} souls</h3><ul class="list">${top.map(({ it, r }) =>
      `<li data-item="${it.id}" class="chip-li">${icon("item", it.id)}<span class="grow">${esc(it.name)}</span>${tierBadge(r.tier)}</li>`).join("")}</ul></div>`;
  }
  html += `</div></section></div>`;
  return html;
}

// ------------------------------------------------------------- heroes ----
const HERO_COLS = [
  ["name", "Hero", (x) => x.h.name, ""], ["score", "Tier", (x) => x.r.score_z, ""],
  ["win", "Win %", (x) => x.r.win_rate, "n"], ["move", "Since patch", (x) => x.e.movement?.diff_points, "n cur"],
  ["pick", "Pick %", (x) => x.r.pick_rate, "n"], ["ban", "Ban %", (x) => x.r.ban_rate, "n"],
  ["games", "Games", (x) => x.r.games, "n hide-sm"], ["kda", "KDA", (x) => x.r.kda, "n hide-sm"],
  ["patch", "This patch", (x) => x.h.patch?.current?.verdict, "hide-sm"],
];
function renderHeroes() {
  const q = state.heroQuery.trim().toLowerCase();
  const cols = HERO_COLS.filter((c) => state.window === "current" || !c[3].includes("cur"));
  const getters = Object.fromEntries(cols.map((c) => [c[0], c[2]]));
  const rows = sortBy(heroRows().filter((x) => !q || x.h.name.toLowerCase().includes(q)), state.heroSort, getters);
  return `<div class="toolbar"><input class="search" id="hero-q" type="search" placeholder="Search heroes" value="${esc(state.heroQuery)}" aria-label="Search heroes"></div>
  ${table(cols, state.heroSort, rows.map((x) => `<tr data-hero="${x.h.id}">
    <td class="name">${icon("hero", x.h.id)}${esc(x.h.name)}${x.r.provisional ? ' <span class="prov" title="Few games">?</span>' : ""}</td>
    <td>${tierBadge(x.r.tier)} ${state.window === "current" ? tierMove(x.e.tier_change) : ""}</td>
    <td class="n">${pct(x.r.win_rate)}</td>
    ${state.window === "current" ? `<td class="n">${moveCell(x.e.movement)}</td>` : ""}
    <td class="n">${pct(x.r.pick_rate)}</td><td class="n">${pct(x.r.ban_rate)}</td>
    <td class="n hide-sm">${fmt(x.r.games)}</td><td class="n hide-sm">${x.r.kda?.toFixed(2) ?? "–"}</td>
    <td class="hide-sm">${verdictBadge(x.h.patch?.current)}</td></tr>`).join(""))}
  <p class="legend">Tier blends win rate (pulled toward 50% for small samples) with pick + ban presence. ● = change beyond sampling noise. Click a hero for details.</p>`;
}

function table(cols, sort, body) {
  const head = cols.map(([k, l, , c]) => `<th class="${c.replace("cur", "")}" aria-sort="${sort.key === k ? (sort.dir > 0 ? "ascending" : "descending") : "none"}"><button data-sort="${k}">${esc(l)}</button></th>`).join("");
  return `<div class="table-wrap"><table><thead><tr>${head}</tr></thead><tbody>${body || `<tr><td colspan="${cols.length}" class="empty">No matches.</td></tr>`}</tbody></table></div>`;
}

// -------------------------------------------------------------- items ----
const ITEM_COLS = [
  ["name", "Item", (x) => x.it.name, ""], ["cost", "Cost", (x) => x.it.cost, "n hide-sm"],
  ["score", "Tier", (x) => x.r.score_z, ""], ["vs", "vs same cost", (x) => x.r.vs_tier_shrunk, "n"],
  ["win", "Win %", (x) => x.r.win_rate, "n hide-sm"], ["buy", "Buy %", (x) => x.r.buy_rate, "n"],
  ["move", "Since patch", (x) => x.e.movement?.diff_points, "n cur hide-sm"],
  ["games", "Games", (x) => x.r.games, "n hide-sm"], ["patch", "This patch", (x) => x.it.patch?.current?.verdict, "hide-sm"],
];
function renderItems() {
  const q = state.itemQuery.trim().toLowerCase();
  const all = itemRows();
  const costs = [...new Set(all.map((x) => x.it.cost))].sort((a, b) => a - b);
  const slots = ["weapon", "vitality", "spirit"];
  const rows0 = all.filter((x) => (state.itemCost === "all" || String(x.it.cost) === state.itemCost)
    && (state.itemSlot === "all" || x.it.slot === state.itemSlot) && (!q || x.it.name.toLowerCase().includes(q)));
  const cols = ITEM_COLS.filter((c) => state.window === "current" || !c[3].includes("cur"));
  const getters = Object.fromEntries(cols.map((c) => [c[0], c[2]]));
  const rows = sortBy(rows0, state.itemSort, getters);
  const fchip = (group, v, label) => `<button class="fchip" data-${group}="${esc(v)}" aria-pressed="${state[group === "cost" ? "itemCost" : "itemSlot"] === v}">${esc(label)}</button>`;
  return `<div class="toolbar">
    <input class="search" id="item-q" type="search" placeholder="Search items" value="${esc(state.itemQuery)}" aria-label="Search items">
    <div class="chips-filter" role="group" aria-label="Cost">${fchip("cost", "all", "All costs")}${costs.map((c) => fchip("cost", String(c), fmt(c))).join("")}</div>
    <div class="chips-filter" role="group" aria-label="Slot">${fchip("slot", "all", "All slots")}${slots.map((s) => fchip("slot", s, s[0].toUpperCase() + s.slice(1))).join("")}</div>
  </div>
  ${table(cols, state.itemSort, rows.map((x) => `<tr data-item="${x.it.id}">
    <td class="name">${icon("item", x.it.id)}${esc(x.it.name)}${x.r.provisional ? ' <span class="prov" title="Few games">?</span>' : ""}</td>
    <td class="n hide-sm">${fmt(x.it.cost)}</td>
    <td>${tierBadge(x.r.tier)} ${state.window === "current" ? tierMove(x.e.tier_change) : ""}</td>
    <td class="n">${x.r.vs_tier_shrunk == null ? "–" : signed(100 * x.r.vs_tier_shrunk)}</td>
    <td class="n hide-sm">${pct(x.r.win_rate)}</td><td class="n">${pct(x.r.buy_rate)}</td>
    ${state.window === "current" ? `<td class="n hide-sm">${moveCell(x.e.movement)}</td>` : ""}
    <td class="n hide-sm">${fmt(x.r.games)}</td><td class="hide-sm">${verdictBadge(x.it.patch?.current)}</td></tr>`).join(""))}
  <p class="legend">Tiers are within each cost. "vs same cost" = win-rate points against items of the same cost bought at the same net worth; raw win % mostly shows who was already ahead. Street Brawl items are not listed.</p>`;
}

// ------------------------------------------------------------ changes ----
function renderChanges() {
  const rep = data.changes[state.changesWindow];
  if (!rep) return `<p class="empty">No change report for this patch.</p>`;
  const q = state.changeQuery.trim().toLowerCase();
  const counts = {};
  rep.changes.forEach((c) => { if (c.mode === "normal") counts[c.label] = (counts[c.label] ?? 0) + 1; });
  const lineOk = (c) => state.changeLabels.has(c.label) && (!q || c.text.toLowerCase().includes(q));
  const groups = { hero: new Map(), item: new Map(), general: new Map(), street_brawl: new Map() };
  for (const c of rep.changes) {
    if (!lineOk(c)) continue;
    const g = c.mode === "street_brawl" ? "street_brawl" : c.mode === "sandbox" ? "general" : c.subject_kind;
    const key = c.subject || c.topic || "General";
    if (!groups[g].has(key)) groups[g].set(key, []);
    groups[g].get(key).push(c);
  }
  const fc = (l) => `<button class="fchip" data-label="${l}" aria-pressed="${state.changeLabels.has(l)}">${LABEL[l][0]} ${LABEL[l][1]} <span class="num">${counts[l] ?? 0}</span></button>`;
  let html = `<div class="toolbar">
    <div class="seg" id="changes-seg" role="radiogroup" aria-label="Patch">
      ${["current", "baseline"].filter((r) => data.changes[r]).map((r) => `<button role="radio" aria-checked="${state.changesWindow === r}" data-v="${r}">${esc(data.changes[r].title)}</button>`).join("")}
    </div>
    <input class="search" id="change-q" type="search" placeholder="Search lines" value="${esc(state.changeQuery)}" aria-label="Search patch lines">
    <div class="chips-filter" role="group" aria-label="Line types">${Object.keys(LABEL).map(fc).join("")}</div>
  </div>`;
  const since = state.changesWindow === "current" ? buildsSince() : [];
  if (since.length) {
    html += `<div class="group"><h3>Game updates since this patch</h3><div class="card">${since.map((b) => buildHtml(b, true)).join("")}</div></div>`;
  }
  const g = rep.game ?? {};
  if (g.unlisted?.length) {
    html += `<div class="group"><h3>Changed in the game files, not in the notes</h3>${g.unlisted.map((u) => `<details class="subject" open><summary><span class="grow">${esc(u.hero ? `${u.hero}: ${u.name}` : u.name)}</span><span class="lab ${cls(u.verdict)}">${VERDICT[u.verdict] ?? ""} ${esc(u.verdict)}</span></summary><ul class="lines">${u.changes.map((c) =>
      `<li><span class="mark">${LABEL[c.label_guess]?.[0] ?? "◆"}</span><span>${esc(c.label)}: ${esc(c.old)} → ${esc(c.new)}${c.mode !== "normal" ? '<span class="tag">Street Brawl</span>' : ""}</span></li>`).join("")}</ul></details>`).join("")}</div>`;
  }
  if (g.global_changes?.length) {
    html += `<div class="group"><h3>Applied to (almost) every hero</h3><div class="card"><ul class="list">${g.global_changes.map((x) =>
      `<li><span class="grow">${esc(cap(x.label))}</span><span class="num">${x.heroes_changed}/${x.heroes_total} heroes</span><span class="lab flat hide-sm">e.g. ${esc(x.examples[0][0])} ${esc(x.examples[0][1])} → ${esc(x.examples[0][2])}</span></li>`).join("")}</ul></div></div>`;
  }
  const section = (title, map, kind) => {
    if (!map.size) return "";
    const names = [...map.keys()].sort((a, b) => a.localeCompare(b));
    return `<div class="group"><h3>${title}</h3>${names.map((name) => {
      const lines = map.get(name);
      const v = kind && rep.verdicts?.[name];
      const t = {};
      lines.forEach((c) => (t[c.label] = (t[c.label] ?? 0) + 1));
      const tally = Object.keys(LABEL).filter((l) => t[l]).map((l) => `${LABEL[l][0]}${t[l]}`).join(" ");
      const ent = kind === "hero" ? Object.values(data.meta.heroes).find((h) => h.name === name)
        : kind === "item" ? Object.values(data.meta.items).find((i) => i.name === name) : null;
      return `<details class="subject" ${map.size <= 12 || q ? "open" : ""}><summary>${ent ? icon(kind, ent.id) : ""}<span class="grow">${esc(name)}</span>
        ${v ? `<span class="lab ${cls(v.verdict)}">${VERDICT[v.verdict] ?? ""} ${esc(v.verdict)}</span>` : ""}<span class="tally">${tally}</span></summary>
        <ul class="lines">${lines.map((c) => `<li class="${c.parent != null ? "sub" : ""}"><span class="mark lab ${c.label}" title="${esc(LABEL[c.label][1])}">${LABEL[c.label][0]}</span>
        <span>${esc(c.text)}${c.hotfix_of ? `<span class="tag">hotfix ${esc(c.hotfix_of)}</span>` : ""}${c.confidence === "manual" ? '<span class="tag">corrected</span>' : ""}
        <span class="why" title="Why this label">${c.label === "changed" ? " · " + esc(c.reason) : ""}</span></span></li>`).join("")}</ul></details>`;
    }).join("")}</div>`;
  };
  html += section("Heroes", groups.hero, "hero") + section("Items", groups.item, "item")
    + section("General", groups.general, null) + section("Street Brawl", groups.street_brawl, null);
  html += `<p class="legend">Labels come from rules, not guesses: a line is a buff or nerf only when its numbers or wording say so. Lines the rules can't score are "changed".</p>`;
  return html;
}

// ------------------------------------------------------------- detail ----
function trendSvg(trend) {
  const pts = trend.filter((t) => t.win_rate != null && t.games >= 200);
  if (pts.length < 2) return `<p class="empty">Not enough daily data yet.</p>`;
  // Real time axis (gaps show as gaps), with dated ticks underneath.
  const W = 340, H = 140, L = 34, R = 10, T = 10, B = 26;
  const day = (t) => Date.parse(`${t.day}T12:00:00Z`);
  const t0 = day(pts[0]), t1 = day(pts[pts.length - 1]);
  const ys = pts.map((t) => t.win_rate);
  const lo = Math.min(0.48, ...ys) - 0.005, hi = Math.max(0.52, ...ys) + 0.005;
  const x = (t) => L + ((day(t) - t0) * (W - L - R)) / Math.max(1, t1 - t0);
  const y = (v) => H - B - ((v - lo) * (H - T - B)) / (hi - lo);
  const path = pts.map((t, i) => `${i ? "L" : "M"}${x(t).toFixed(1)},${y(t.win_rate).toFixed(1)}`).join("");
  const label = (t) => new Date(day(t)).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
  // About five evenly spaced date ticks, always including the first and last day.
  const n = Math.min(5, pts.length);
  const tickIdx = [...new Set(Array.from({ length: n }, (_, k) => Math.round((k * (pts.length - 1)) / (n - 1))))];
  const ticks = tickIdx.map((i, k) => {
    const tx = x(pts[i]);
    const anchor = k === 0 ? "start" : k === tickIdx.length - 1 ? "end" : "middle";
    return `<line x1="${tx.toFixed(1)}" x2="${tx.toFixed(1)}" y1="${H - B}" y2="${H - B + 4}" stroke="var(--faint)"/>
      <text x="${tx.toFixed(1)}" y="${H - B + 15}" fill="var(--muted)" font-size="9.5" text-anchor="${anchor}">${esc(label(pts[i]))}</text>`;
  }).join("");
  const yTicks = [lo + 0.005, 0.5, hi - 0.005].map((v) => `<text x="${L - 4}" y="${(y(v) + 3).toFixed(1)}" fill="var(--faint)" font-size="9" text-anchor="end">${(100 * v).toFixed(0)}%</text>`).join("");
  const cut = pts.findIndex((t) => t.patch === "current");
  let cutLine = "";
  if (cut > 0) {
    const cx = (x(pts[cut - 1]) + x(pts[cut])) / 2;
    const right = cx > W * 0.7;
    cutLine = `<line x1="${cx.toFixed(1)}" x2="${cx.toFixed(1)}" y1="${T}" y2="${H - B}" stroke="var(--accent)" stroke-dasharray="3 3"/>
      <text x="${(cx + (right ? -4 : 4)).toFixed(1)}" y="${T + 9}" fill="var(--accent)" font-size="10" text-anchor="${right ? "end" : "start"}">patch</text>`;
  }
  const dots = pts.map((t) => `<circle cx="${x(t).toFixed(1)}" cy="${y(t.win_rate).toFixed(1)}" r="2.4" fill="var(--fg)"><title>${esc(label(t))}: ${pct(t.win_rate)} (${fmt(t.games)} games)</title></circle>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Daily win rate from ${esc(label(pts[0]))} to ${esc(label(pts[pts.length - 1]))}">
    <line x1="${L}" x2="${W - R}" y1="${H - B}" y2="${H - B}" stroke="var(--line)"/>
    <line x1="${L}" x2="${W - R}" y1="${y(0.5).toFixed(1)}" y2="${y(0.5).toFixed(1)}" stroke="var(--line)" stroke-dasharray="2 3"/>
    ${yTicks}${ticks}${cutLine}<path d="${path}" fill="none" stroke="var(--accent)" stroke-width="1.8"/>${dots}</svg>
    <p class="legend">Daily win rate, all ranked (days with 200+ games). Dashed line: 50%.</p>`;
}

function patchLines(name, role) {
  const rep = data.changes[role];
  if (!rep) return "";
  const lines = rep.changes.filter((c) => c.subject === name && c.label !== "ui");
  if (!lines.length) return "";
  const v = rep.verdicts?.[name];
  return `<div class="d-sec"><h3>${esc(rep.title)} ${v ? verdictBadge(v) : ""}</h3><ul class="lines card">${lines.map((c) =>
    `<li class="${c.parent != null ? "sub" : ""}"><span class="mark lab ${c.label}">${LABEL[c.label][0]}</span><span>${esc(c.text)}</span></li>`).join("")}</ul></div>`;
}

function renderDetail() {
  const d = state.detail;
  const body = $("#drawer-body");
  if (!d) return closeDrawer(false);
  const isHero = d.kind === "hero";
  const x = (isHero ? data.meta.heroes : data.meta.items)[d.id];
  if (!x) return closeDrawer(false);
  let html = `<div class="d-head">${isHero ? icon("hero", x.id).replace('class="ico"', "") : icon("item", x.id).replace('class="ico sq"', "")}
    <div><h2 id="drawer-title">${esc(x.name)}</h2><p class="sub">${isHero ? "" : `${fmt(x.cost)} souls · ${esc(x.slot ?? "")}`}</p></div></div>`;
  for (const b of data.meta.brackets) {
    const e = x.brackets[b.name];
    if (!e) continue;
    html += `<div class="d-sec"><h3>${esc(b.label)}</h3><div class="stats">`;
    for (const role of ["current", "baseline"]) {
      const r = e[role];
      if (!r) continue;
      const tag = role === "current" ? "This patch" : "Previous patch";
      html += `<div class="stat"><span>${tag} tier</span><b>${tierBadge(r.tier)}</b> <small>${r.provisional ? "provisional" : `#${r.rank}`}</small></div>`;
      if (isHero) {
        html += `<div class="stat"><span>${tag} win</span><b>${pct(r.win_rate)}</b> <small>±${(196 * r.std_error).toFixed(1)}</small></div>
          <div class="stat"><span>${tag} pick · ban</span><b>${pct(r.pick_rate, 0)}</b> <small>${pct(r.ban_rate, 0)} ban</small></div>
          <div class="stat"><span>${tag} games</span><b>${fmt(r.games)}</b> <small>KDA ${r.kda?.toFixed(2) ?? "–"}</small></div>`;
      } else {
        html += `<div class="stat"><span>${tag} vs same cost</span><b>${r.vs_tier_shrunk == null ? "–" : signed(100 * r.vs_tier_shrunk)}</b> <small>pts</small></div>
          <div class="stat"><span>${tag} buy rate</span><b>${pct(r.buy_rate)}</b> <small>${fmt(r.games)} games</small></div>
          <div class="stat"><span>${tag} raw win</span><b>${pct(r.win_rate)}</b> <small>${r.avg_buy_time_s ? `bought ~${Math.round(r.avg_buy_time_s / 60)} min` : ""}</small></div>`;
      }
    }
    html += `</div>`;
    if (e.movement) {
      const m = e.movement;
      html += `<p class="legend">Since the patch: <span class="mv ${m.real ? m.direction : "flat"}">${signed(m.diff_points)} points</span> — ${m.real ? "beyond sampling noise" : "within sampling noise so far"}.</p>`;
    }
    const mu = e.matchups?.[state.window] ?? e.matchups?.baseline;
    if (isHero && mu && (mu.good_against.length || mu.struggles_against.length)) {
      const li = (m) => `<li data-hero="${m.enemy_id}" class="chip-li">${icon("hero", m.enemy_id)}<span class="grow">${esc(m.enemy)}</span><span class="mv ${m.vs_own > 0 ? "up" : "down"}" title="${pct(m.win_rate)} actual vs ${pct(m.expected)} expected, ${fmt(m.games)} games">${signed(m.vs_own)}</span></li>`;
      html += `<div class="matchups"><div><h3 class="legend">Good against</h3><ul class="list">${mu.good_against.map(li).join("") || '<li class="empty">–</li>'}</ul></div>
        <div><h3 class="legend">Struggles against</h3><ul class="list">${mu.struggles_against.map(li).join("") || '<li class="empty">–</li>'}</ul></div></div>
        <p class="legend">Points above or below what both heroes' overall win rates predict.</p>`;
    }
    html += `</div>`;
  }
  if (isHero && x.trend?.length) html += `<div class="d-sec trend"><h3>Trend</h3>${trendSvg(x.trend)}</div>`;
  const touched = buildsSince().flatMap((b) => (b.entities ?? [])
    .filter((e) => e.hero === x.name || e.name === x.name).map((e) => ({ b, e })));
  if (touched.length) {
    html += `<div class="d-sec"><h3>Changed by later game updates (no notes)</h3><ul class="lines card">${touched.map(({ b, e }) =>
      `<li><span class="mark lab changed">◆</span><span>Build ${b.client_version}: <b>${esc(e.name)}</b> ${e.edits.map(esc).join("; ")}</span></li>`).join("")}</ul></div>`;
  }
  html += patchLines(x.name, "current") + patchLines(x.name, "baseline");
  body.innerHTML = html;
  const drawer = $("#drawer");
  if (drawer.hidden) {
    drawer.hidden = false;
    $("#backdrop").hidden = false;
    $("#drawer-close").focus();
  }
  drawer.scrollTop = 0;
}
function closeDrawer(update = true) {
  $("#drawer").hidden = true;
  $("#backdrop").hidden = true;
  if (update) { state.detail = null; writeHash(); }
}

// ------------------------------------------------------------- render ----
function render() {
  renderHeader();
  const main = $("#main");
  main.innerHTML = { overview: renderOverview, heroes: renderHeroes, items: renderItems, changes: renderChanges }[state.tab]?.() ?? "";
  writeHash();
  if (state.detail) renderDetail();
  else if (!$("#drawer").hidden) closeDrawer(false);
}

function wire() {
  document.querySelector(".tabs").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-tab]");
    if (!b) return;
    state.tab = b.dataset.tab;
    render();
    $("#main").focus({ preventScroll: true });
  });
  const main = $("#main");
  main.addEventListener("click", async (ev) => {
    const sortBtn = ev.target.closest("button[data-sort]");
    if (sortBtn) {
      const s = state.tab === "items" ? state.itemSort : state.heroSort;
      const k = sortBtn.dataset.sort;
      s.dir = s.key === k ? -s.dir : (k === "name" ? 1 : -1);
      s.key = k;
      return render();
    }
    const f = ev.target.closest("[data-cost],[data-slot],[data-label]");
    if (f?.dataset.cost) { state.itemCost = f.dataset.cost; return render(); }
    if (f?.dataset.slot) { state.itemSlot = f.dataset.slot; return render(); }
    if (f?.dataset.label) {
      const l = f.dataset.label;
      state.changeLabels.has(l) ? state.changeLabels.delete(l) : state.changeLabels.add(l);
      return render();
    }
    const seg = ev.target.closest("#changes-seg button");
    if (seg) { state.changesWindow = seg.dataset.v; return render(); }
    const open = ev.target.closest("[data-hero],[data-item]");
    if (open && !ev.target.closest("summary")) {
      state.detail = open.dataset.hero ? { kind: "hero", id: open.dataset.hero } : { kind: "item", id: open.dataset.item };
      writeHash();
      renderDetail();
    }
  });
  main.addEventListener("input", (ev) => {
    const id = ev.target.id;
    const key = { "hero-q": "heroQuery", "item-q": "itemQuery", "change-q": "changeQuery" }[id];
    if (!key) return;
    state[key] = ev.target.value;
    const pos = ev.target.selectionStart;
    render();
    const el = document.getElementById(id);
    el?.focus();
    el?.setSelectionRange(pos, pos);
  });
  $("#drawer").addEventListener("click", (ev) => {
    const open = ev.target.closest("[data-hero]");
    if (open) { state.detail = { kind: "hero", id: open.dataset.hero }; writeHash(); renderDetail(); }
  });
  $("#drawer-close").onclick = () => closeDrawer();
  $("#backdrop").onclick = () => closeDrawer();
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    if (!$("#update-pop").hidden) { $("#update-pop").hidden = true; $("#update-pill").setAttribute("aria-expanded", "false"); }
    else if (!$("#drawer").hidden) closeDrawer();
  });
  document.addEventListener("click", (ev) => {
    const pop = $("#update-pop");
    if (!pop.hidden && !pop.contains(ev.target) && ev.target !== $("#update-pill")) {
      pop.hidden = true;
      $("#update-pill").setAttribute("aria-expanded", "false");
    }
  });
  window.addEventListener("hashchange", () => { readHash(); render(); });
}

async function loadJson(path) {
  const r = await fetch(path, { cache: "no-cache" });
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  return r.json();
}

async function discordHandshake() {
  // Only inside the Discord Activity frame; in a browser this does nothing.
  if (!new URLSearchParams(location.search).has("frame_id")) return;
  try {
    const { DiscordSDK } = await import("./vendor/discord-sdk.mjs");
    const sdk = new DiscordSDK(CLIENT_ID);
    await sdk.ready();
    document.documentElement.dataset.inDiscord = "true";
    document.documentElement.dataset.theme = "dark";
  } catch (e) {
    console.warn("Discord handshake failed", e);
  }
}

async function main() {
  discordHandshake();
  const saved = store.get("bracket");
  if (saved) state.bracket = saved;
  readHash();
  wire();
  try {
    const [meta, site] = await Promise.all([loadJson("data/meta.json"), loadJson("data/site.json")]);
    data.meta = meta;
    data.site = site;
    if (!meta.brackets.some((b) => b.name === state.bracket)) state.bracket = meta.brackets[0].name;
    const [cur, base] = await Promise.allSettled([loadJson("data/changes-current.json"), loadJson("data/changes-baseline.json")]);
    if (cur.status === "fulfilled") data.changes.current = cur.value;
    if (base.status === "fulfilled") data.changes.baseline = base.value;
    render();
  } catch (e) {
    $("#main").innerHTML = `<p class="notice">Could not load the data (${esc(e.message)}). Try reloading.</p>`;
  }
}
main();
