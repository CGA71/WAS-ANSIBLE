#!/usr/bin/env python3
"""The server report: what was_server_info read on each server, as one HTML
page - a tab per environment, a filter per column. Runs on the controller.

    render.py INPUT.json OUTPUT.html

The page is self-contained: no library, no network, it opens from a mail or a
file share. The data is embedded as JSON and written by textContent only."""

import json
import re
import sys

PAGE = r"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Serveurs WebSphere</title>
<style>
:root { color-scheme: light; --ink:#1d2530; --soft:#5a6675; --line:#d9dfe6; --bg:#f4f6f8; --card:#fff; --accent:#1f5fa8; --tint:#e6eff9; --on:#1c7a43; --off:#b3261e; --warn:#8a5a00; }
* { box-sizing:border-box; }
body { margin:0; padding:24px; font:14px/1.45 "Segoe UI",system-ui,sans-serif; color:var(--ink); background:var(--bg); }
h1 { font-size:22px; margin:0; }
.when { color:var(--soft); margin:2px 0 18px; }
button, input, select { font:inherit; color:inherit; }
button { cursor:pointer; }
:focus-visible { outline:2px solid var(--accent); outline-offset:1px; }
[role=tablist] { display:flex; flex-wrap:wrap; gap:4px; border-bottom:1px solid var(--line); }
[role=tab] { border:1px solid transparent; border-bottom:0; background:none; padding:9px 18px; border-radius:6px 6px 0 0; font-weight:600; color:var(--soft); }
[role=tab][aria-selected=true] { background:var(--card); border-color:var(--line); color:var(--accent); margin-bottom:-1px; }
[role=tab] span { font-weight:400; }
.panel { background:var(--card); border:1px solid var(--line); border-top:0; padding:14px; }
.bar { display:flex; flex-wrap:wrap; gap:8px; align-items:center; min-height:32px; margin-bottom:10px; }
.count { margin-right:6px; }
.chip, .plain { border:1px solid var(--line); background:var(--card); border-radius:5px; padding:3px 9px; }
.chip { background:var(--tint); border-color:transparent; color:var(--accent); }
.wrap { overflow:auto; max-height:75vh; border:1px solid var(--line); min-height:120px; }
table { border-collapse:separate; border-spacing:0; width:100%; min-width:1000px; }
th { position:sticky; top:0; z-index:2; background:#eef1f5; border-bottom:1px solid var(--line); text-align:left; padding:0; white-space:nowrap; }
th > div { display:flex; align-items:center; }
.sort { flex:1; border:0; background:none; text-align:left; font-weight:600; padding:9px 4px 9px 10px; }
.fbtn { border:1px solid transparent; background:none; border-radius:4px; padding:3px 6px; margin-right:6px; color:var(--soft); }
.fbtn:hover { border-color:var(--line); background:var(--card); }
.fbtn.on { background:var(--accent); color:#fff; }
td { padding:7px 10px; border-bottom:1px solid #edf0f3; vertical-align:top; font-variant-numeric:tabular-nums; }
tr.first td { border-top:1px solid var(--line); }
td small { display:block; color:var(--soft); overflow-wrap:anywhere; }
td.name { font-weight:600; }
.running { color:var(--on); } .stopped { color:var(--off); } .bad { color:var(--off); } .core { color:var(--warn); font-weight:600; }
.empty { padding:36px; text-align:center; color:var(--soft); }
.pop { position:fixed; z-index:9; width:270px; background:var(--card); border:1px solid var(--line); border-radius:7px; box-shadow:0 6px 24px rgba(20,30,45,.18); padding:12px; }
.pop label { display:block; }
.pop select, .pop input:not([type=checkbox]) { width:100%; padding:5px 7px; border:1px solid var(--line); border-radius:4px; background:var(--card); margin-bottom:7px; }
.values { max-height:190px; overflow:auto; border:1px solid var(--line); border-radius:4px; padding:5px 8px; margin:4px 0 9px; }
.pop .row { display:flex; gap:7px; justify-content:space-between; }
details { margin-top:12px; color:var(--soft); }
@media print { body { padding:0; background:none; } .wrap { max-height:none; overflow:visible; } .fbtn, .pop { display:none; } th { position:static; } }
</style>
</head>
<body>
<h1>Serveurs WebSphere</h1>
<p class="when" id="when"></p>
<div role="tablist" id="tabs" aria-label="Environnements"></div>
<div class="panel" role="tabpanel" id="panel"></div>
<script type="application/json" id="data">@DATA@</script>
<script>
"use strict";
const DATA = JSON.parse(document.getElementById("data").textContent);
const COLUMNS = [
  {key: "server",    title: "Serveur",                type: "text"},
  {key: "component", title: "Composant",              type: "text"},
  {key: "version",   title: "Version",                type: "version"},
  {key: "process",   title: "Processus",              type: "text"},
  {key: "started",   title: "Démarrage",              type: "date"},
  {key: "stopped",   title: "Arrêt",                  type: "date"},
  {key: "javacore",  title: "Javacore",               type: "text"}];
const OPS = {
  text: [["contains", "contient"], ["excludes", "ne contient pas"], ["is", "est égal à"], ["starts", "commence par"], ["empty", "est vide"], ["filled", "n'est pas vide"]],
  version: [["contains", "contient"], ["is", "est égale à"], ["lt", "est inférieure à"], ["ge", "est supérieure ou égale à"], ["empty", "est vide"], ["filled", "n'est pas vide"]],
  date: [["between", "entre"], ["before", "avant"], ["after", "après"], ["empty", "est vide"], ["filled", "n'est pas vide"]]};
// Each tab keeps its own filters and order.
const state = DATA.environments.map(() => ({filters: {}, sort: null}));
let current = 0, pop = null;

const el = (tag, attrs, ...kids) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k in node && k !== "list") node[k] = v; else node.setAttribute(k, v);
  }
  node.append(...kids.filter(k => k !== null && k !== undefined));
  return node;
};
const fold = s => String(s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const french = d => d ? d.replace(/^(\d{4})-(\d\d)-(\d\d)/, "$3/$2/$1") : "";
const byVersion = (a, b) => {
  const x = a.split(/\D+/).map(Number), y = b.split(/\D+/).map(Number);
  for (let i = 0; i < Math.max(x.length, y.length); i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) - (y[i] || 0);
  return 0;
};

function passes(value, f, type) {
  if (f.values && !f.values.has(value)) return false;
  if (f.op === "empty") return !value;
  if (f.op === "filled") return !!value;
  if (type === "date") {
    const from = f.op !== "before" ? f.a : "", to = f.op === "before" ? f.a : f.op === "between" ? f.b : "";
    if (!from && !to) return true;
    if (!value) return false;
    const v = value.replace(" ", "T").slice(0, 16);
    return f.op === "after" ? v > from : f.op === "before" ? v < to : (!from || v >= from) && (!to || v <= to);
  }
  if (!f.a) return true;
  const v = fold(value), a = fold(f.a.trim());
  switch (f.op) {
    case "contains": return v.includes(a);
    case "excludes": return !v.includes(a);
    case "is": return v === a;
    case "starts": return v.startsWith(a);
    case "lt": return !!value && byVersion(value, a) < 0;
    case "ge": return !!value && byVersion(value, a) >= 0;
  }
  return true;
}
const active = f => !!f && (!!f.values || !!f.a || !!f.b || f.op === "empty" || f.op === "filled");
// skip: a column's own list offers what the other columns leave.
function visible(skip) {
  const {filters, sort} = state[current];
  let rows = DATA.environments[current].rows.filter(r =>
    COLUMNS.every(c => c.key === skip || !active(filters[c.key]) || passes(r[c.key], filters[c.key], c.type)));
  if (sort) {
    const c = COLUMNS.find(c => c.key === sort.key);
    const cmp = c.type === "version" ? byVersion : (a, b) => a.localeCompare(b, "fr", {numeric: true});
    // What is empty stays last, whichever way.
    rows = rows.slice().sort((a, b) => !a[c.key] || !b[c.key] ? !a[c.key] - !b[c.key] : sort.way * cmp(a[c.key], b[c.key]));
  }
  return rows;
}

function describe(c, f) {
  const parts = [];
  if (f.op === "empty" || f.op === "filled" || f.a || f.b) {
    const op = OPS[c.type].find(o => o[0] === f.op)[1], show = v => french(v).replace("T", " ");
    parts.push(f.op === "between" ? (f.a ? "du " + show(f.a) : "") + (f.b ? " au " + show(f.b) : "")
      : op + (f.op === "empty" || f.op === "filled" ? "" : " " + (c.type === "date" ? show(f.a) : f.a)));
  }
  if (f.values) parts.push(f.values.size > 2 ? f.values.size + " valeurs" : [...f.values].map(v => (c.type === "date" ? french(v) : v) || "(vide)").join(", ") || "aucune valeur");
  return c.title + " : " + parts.join(" ; ");
}

function closePop(focus) {
  if (!pop) return;
  const {node, button} = pop;
  pop = null; node.remove();
  if (focus) button.focus();
}
function openPop(c, button) {
  const again = pop && pop.key === c.key;
  closePop();
  if (again) return;
  const filters = state[current].filters, f = filters[c.key] || {op: OPS[c.type][0][0], a: "", b: "", values: null};
  const values = [...new Set(visible(c.key).map(r => r[c.key]))].sort((a, b) => !a - !b || (c.type === "version" ? byVersion(a, b) : a.localeCompare(b, "fr", {numeric: true})));
  const op = el("select", {"aria-label": "Condition"}, ...OPS[c.type].map(([v, t]) => el("option", {value: v, selected: v === f.op}, t)));
  const kind = c.type === "date" ? "datetime-local" : "text";
  const a = el("input", {type: kind, value: f.a, "aria-label": "Valeur"}), b = el("input", {type: kind, value: f.b, "aria-label": "Fin"});
  const fit = () => { a.hidden = ["empty", "filled"].includes(op.value); b.hidden = op.value !== "between"; };
  op.addEventListener("change", fit); fit();
  const boxes = values.map(v => el("input", {type: "checkbox", checked: !f.values || f.values.has(v)}));
  const all = el("input", {type: "checkbox", checked: boxes.every(x => x.checked), onchange: () => boxes.forEach(x => { x.checked = all.checked; })});
  boxes.forEach(x => x.addEventListener("change", () => { all.checked = boxes.every(y => y.checked); }));
  const apply = e => {
    e.preventDefault();
    const every = boxes.every(x => x.checked);
    filters[c.key] = {op: op.value, a: a.hidden ? "" : a.value, b: b.hidden ? "" : b.value,
                      values: every ? null : new Set(values.filter((v, i) => boxes[i].checked))};
    closePop(); draw(c.key);
  };
  const node = el("form", {className: "pop", onsubmit: apply, "aria-label": "Filtre " + c.title}, op, a, b,
    el("div", {className: "values"}, el("label", {}, all, " (tout)"),
      ...values.map((v, i) => el("label", {}, boxes[i], " " + ((c.type === "date" ? french(v) : v) || "(vide)")))),
    el("div", {className: "row"},
      el("button", {type: "button", className: "plain", onclick: () => { delete filters[c.key]; closePop(); draw(c.key); }}, "Effacer"),
      el("button", {type: "submit", className: "chip"}, "Appliquer")));
  document.body.append(node);
  const box = button.getBoundingClientRect();
  node.style.left = Math.max(8, Math.min(box.right - 270, innerWidth - 278)) + "px";
  node.style.top = Math.max(8, Math.min(box.bottom + 4, innerHeight - node.offsetHeight - 8)) + "px";
  pop = {key: c.key, node, button};
  (a.hidden ? op : a).focus();
}
document.addEventListener("mousedown", e => { if (pop && !pop.node.contains(e.target) && !e.target.closest(".fbtn")) closePop(); });
document.addEventListener("keydown", e => { if (e.key === "Escape") closePop(true); });
document.addEventListener("scroll", e => { if (pop && !pop.node.contains(e.target)) closePop(); }, true);

function line(r, first) {
  if (r.problem) return el("tr", {className: first ? "first" : ""}, el("td", {className: "name"}, r.server), el("td", {colSpan: 6, className: "bad"}, "⚠ " + r.problem));
  const live = r.state === "running";
  return el("tr", {className: first ? "first" : ""},
    el("td", {className: "name"}, r.server),
    el("td", {}, r.component, el("small", {}, r.home)),
    el("td", {}, r.version || "inconnue"),
    el("td", {}, r.process || "–", r.state ? el("small", {className: r.state}, live ? "● en marche" : "■ arrêté") : null),
    el("td", {}, french(r.started) || "–"),
    el("td", {}, french(r.stopped) || "–"),
    el("td", {className: r.javacore === "Oui" ? "core" : ""}, r.javacore ? r.javacore + (r.cores ? " (" + r.cores + ")" : "") : "–",
      r.last ? el("small", {}, "dernier : " + french(r.last)) : null));
}

function draw(focus) {
  const env = DATA.environments[current], {filters, sort} = state[current];
  document.querySelectorAll("[role=tab]").forEach((t, i) => { t.setAttribute("aria-selected", i === current); t.tabIndex = i === current ? 0 : -1; });
  const panel = document.getElementById("panel"), old = panel.querySelector(".wrap"), left = old ? old.scrollLeft : 0;
  panel.replaceChildren();
  if (!env.rows.length) {
    panel.append(el("p", {className: "empty"}, "Aucun serveur " + env.name + " dans l'inventaire Ansible pour le moment. L'onglet se remplira dès qu'il y en aura."));
    return;
  }
  const rows = visible(), used = COLUMNS.filter(c => active(filters[c.key]));
  panel.append(el("div", {className: "bar"},
    el("span", {className: "count", role: "status"}, rows.length + " ligne(s) sur " + env.rows.length + ", " + new Set(rows.map(r => r.server)).size + " serveur(s)"),
    ...used.map(c => el("button", {className: "chip", title: "Retirer ce filtre", onclick: () => { delete filters[c.key]; draw(c.key); }}, describe(c, filters[c.key]) + "  ✕")),
    used.length ? el("button", {className: "plain", onclick: () => { state[current].filters = {}; draw(); }}, "Tout effacer") : null));
  const head = el("tr", {}, ...COLUMNS.map(c => {
    const way = sort && sort.key === c.key ? sort.way : 0;
    const f = el("button", {className: "fbtn" + (active(filters[c.key]) ? " on" : ""), title: "Filtrer " + c.title, "aria-label": "Filtrer " + c.title, "data-key": c.key, onclick: () => openPop(c, f)}, "▼");
    return el("th", {"aria-sort": way ? (way > 0 ? "ascending" : "descending") : "none"}, el("div", {},
      el("button", {className: "sort", title: "Trier", onclick: () => { state[current].sort = way < 0 ? null : {key: c.key, way: way ? -1 : 1}; draw(); }}, c.title + (way ? (way > 0 ? " ↑" : " ↓") : "")), f));
  }));
  const body = rows.map((r, i) => line(r, i > 0 && rows[i - 1].server !== r.server));
  const wrap = el("div", {className: "wrap"}, el("table", {}, el("thead", {}, head), el("tbody", {}, ...body)),
    rows.length ? null : el("p", {className: "empty"}, "Aucune ligne ne correspond aux filtres."));
  panel.append(wrap);
  wrap.scrollLeft = left;
  if (env.notes.length) panel.append(el("details", {}, el("summary", {}, env.notes.length + " remarque(s) de lecture"), el("ul", {}, ...env.notes.map(n => el("li", {}, n)))));
  if (focus) { const b = panel.querySelector('.fbtn[data-key="' + focus + '"]'); if (b) b.focus(); }
}

document.getElementById("when").textContent = "Relevé du " + french(DATA.generated) + ". Les heures sont celles de chaque serveur.";
const tabs = document.getElementById("tabs");
const show = i => { closePop(); current = i; draw(); };
DATA.environments.forEach((env, i) => tabs.append(el("button", {role: "tab", "aria-controls": "panel", onclick: () => show(i)}, env.name + " ", el("span", {}, "(" + env.servers + ")"))));
tabs.addEventListener("keydown", e => {
  const step = {ArrowRight: 1, ArrowLeft: -1}[e.key];
  if (step) { show((current + step + DATA.environments.length) % DATA.environments.length); tabs.children[current].focus(); }
});
if (DATA.environments.length) draw();
</script>
</body>
</html>
"""


def flat(environment):
    """The rows of a tab, server by server."""
    rows, notes = [], []
    for server in sorted(environment["servers"], key=lambda s: s["name"].lower()):
        blank = dict.fromkeys(("component", "home", "version", "process", "state", "started", "stopped",
                               "javacore", "last", "problem"), "")
        blank.update(server=server["name"], cores=0)
        notes += ["%s : %s" % (server["name"], w) for w in server.get("warnings", [])]
        problem = ""
        if server.get("unreachable"):
            problem = "serveur injoignable"
        elif server.get("error"):
            problem = "lecture impossible : " + re.sub(r"\s+", " ", server["error"])[:300]
        elif not server["rows"]:
            problem = "aucun composant WAS, IHS, PLG ou SDK trouvé aux emplacements de l'inventaire"
        if problem:
            rows.append(dict(blank, problem=problem))
        for row in server["rows"]:
            count = row.get("javacores")
            rows.append(dict(blank, component=row["component"], home=row["home"], version=row["version"],
                             process=row["process"], state=row["state"], started=row["started"],
                             stopped=row["stopped"], cores=count or 0, last=row.get("javacore_last", ""),
                             javacore="" if count is None else "Oui" if count else "Non"))
    return {"name": environment["name"], "servers": len(environment["servers"]), "rows": rows, "notes": notes}


def main():
    with open(sys.argv[1], encoding="utf-8") as handle:
        data = json.load(handle)
    page = {"generated": data["generated"], "environments": [flat(e) for e in data["environments"]]}
    # "<" escaped: no value can close the script element.
    text = json.dumps(page, ensure_ascii=False).replace("<", "\\u003c")
    with open(sys.argv[2], "w", encoding="utf-8", newline="\n") as handle:
        handle.write(PAGE.replace("@DATA@", text))
    for env in page["environments"]:
        bad = [r["server"] for r in env["rows"] if r["problem"]]
        print("%s: %d server(s), %d line(s)%s" % (env["name"], env["servers"], len(env["rows"]),
                                                  ", not read: " + ", ".join(bad) if bad else ""))


if __name__ == "__main__":
    main()
