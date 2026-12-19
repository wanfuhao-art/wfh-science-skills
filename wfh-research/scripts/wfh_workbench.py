#!/usr/bin/env python3
"""Self-contained, offline, XSS-safe single-file HTML research workbench generator (stdlib)."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from wfh_core import atomic_write_text, canonical_cli_path  # noqa: E402
import wfh_graph  # noqa: E402
import wfh_packs  # noqa: E402

DEFAULT_FILENAME = '课题工作台.html'


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _safe_json_for_script(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return (
        raw.replace('</', '<\\/')
        .replace('<!--', '<\\!--')
        .replace('\u2028', '\\u2028')
        .replace('\u2029', '\\u2029')
    )


def _discover_citation_report(ws):
    candidates = []
    search_roots = [ws]
    if (ws / 'out').is_dir():
        search_roots.append(ws / 'out')
    for base in search_roots:
        for pattern in ('*cite*report*.json', 'verified.json'):
            for path in sorted(base.glob(pattern)):
                if not path.is_file():
                    continue
                try:
                    data = json.loads(path.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict) and 'scope' in data and isinstance(data.get('results'), list):
                    candidates.append((path.stat().st_mtime_ns, path, data))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, path, data = candidates[0]
    return {
        'path': path.relative_to(ws).as_posix(),
        'scope': data.get('scope', ''),
        'offline': bool(data.get('offline', False)),
        'summary': data.get('summary') or {},
        'results': data.get('results') or [],
    }


def collect_payload(root):
    """Gather graph, impact, workspace status, doctor report, packs, and citation report."""
    import wfhctl

    ws = Path(root).resolve()
    cfg_path = ws / '.wfh/config.json'
    config = {}
    if cfg_path.is_file():
        try:
            loaded = json.loads(cfg_path.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                config = loaded
        except (OSError, ValueError):
            config = {}

    graph = wfh_graph.build_graph(ws)
    impact = wfh_graph.compute_impact(ws, include_changed=True, graph=graph)
    status_full = wfhctl.analyze_workspace(ws)
    status_public = {k: v for k, v in status_full.items() if not k.startswith('_')}
    doctor = wfhctl.doctor_check(ws)
    all_packs = wfh_packs.list_packs()
    active_pack_names = sorted(set(config.get('packs') or []))
    citation_report = _discover_citation_report(ws)

    return {
        'schema_version': 1,
        'generated_at': _now_iso(),
        'title': config.get('title') or ws.name,
        'mode': status_public.get('mode') or config.get('mode') or 'unknown',
        'stage': status_public.get('stage') or '',
        'workspace': str(ws),
        'active_packs': active_pack_names,
        'available_packs': all_packs,
        'status': status_public,
        'doctor': doctor,
        'graph': wfh_graph.public_graph(graph),
        'impact': impact,
        'citation_report': citation_report,
    }


HTML_TEMPLATE = r'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>WFH 课题工作台</title>
  <style>
    :root {
      --bg: #f4f7f7;
      --surface: #ffffff;
      --border: #d6e1e2;
      --text: #172e35;
      --text-muted: #53676d;
      --accent: #14635e;
      --accent-hover: #104c48;
      --header-bg: #18343c;
      --header-text: #f3faf9;
      --green: #24674c;
      --green-bg: #eef2e8;
      --red: #9a352f;
      --red-bg: #fceaea;
      --amber: #b45309;
      --amber-bg: #fef3c7;
      --explore: #0f766e;
      --explore-bg: #e6f4f2;
      --radius: 6px;
      --font: "Microsoft YaHei", "PingFang SC", system-ui, -apple-system, sans-serif;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: var(--font); background: var(--bg); color: var(--text); font-size: 14px; line-height: 1.5; }
    header { background: var(--header-bg); color: var(--header-text); padding: 14px 20px; display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; }
    header h1 { font-size: 18px; font-weight: 600; }
    header .meta { font-size: 12px; opacity: 0.85; }
    nav.tabs { display: flex; flex-wrap: wrap; gap: 6px; padding: 10px 20px 0; background: var(--surface); border-bottom: 1px solid var(--border); }
    nav.tabs button { background: transparent; border: none; border-bottom: 2px solid transparent; padding: 8px 14px; cursor: pointer; font-family: var(--font); font-size: 13px; color: var(--text-muted); }
    nav.tabs button.active { color: var(--accent); border-bottom-color: var(--accent); font-weight: 600; }
    main { padding: 16px 20px 32px; max-width: 1440px; margin: 0 auto; }
    .panel { display: none; }
    .panel.active { display: block; }
    .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 14px; }
    .kpi { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 10px 12px; }
    .kpi .label { font-size: 12px; color: var(--text-muted); }
    .kpi .val { font-size: 20px; font-weight: 700; margin-top: 2px; }
    .kpi.warn .val { color: var(--amber); }
    .kpi.bad .val { color: var(--red); }
    .kpi.ok .val { color: var(--green); }
    .toolbar { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 12px; }
    .toolbar input[type="search"] { padding: 6px 10px; border: 1px solid var(--border); border-radius: var(--radius); min-width: 220px; font-family: var(--font); }
    .toolbar label { display: flex; align-items: center; gap: 6px; font-size: 13px; color: var(--text-muted); cursor: pointer; }
    .legend { display: flex; flex-wrap: wrap; gap: 12px; font-size: 12px; color: var(--text-muted); margin-left: auto; }
    .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 4px; vertical-align: middle; }
    .graph-layout { display: grid; grid-template-columns: 1fr 340px; gap: 14px; }
    @media (max-width: 960px) { .graph-layout { grid-template-columns: 1fr; } }
    .card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; overflow: auto; }
    .card h2 { font-size: 14px; margin-bottom: 8px; color: var(--header-bg); }
    .svg-wrap { overflow: auto; min-height: 360px; }
    svg text { font-family: var(--font); font-size: 11px; fill: var(--text); pointer-events: none; }
    .node-group { cursor: pointer; }
    .node-group rect { transition: opacity 0.15s; }
    .dimmed { opacity: 0.2; }
    .badge { display: inline-block; padding: 1px 7px; border-radius: 10px; font-size: 11px; font-weight: 600; }
    .badge.ok { background: var(--green-bg); color: var(--green); }
    .badge.bad { background: var(--red-bg); color: var(--red); }
    .badge.warn { background: var(--amber-bg); color: var(--amber); }
    .badge.explore { background: var(--explore-bg); color: var(--explore); }
    .badge.muted { background: #e8eeee; color: var(--text-muted); }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 7px 9px; border-bottom: 1px solid var(--border); vertical-align: top; }
    th { background: #edf2f2; font-weight: 600; color: var(--text-muted); }
    .detail-list { list-style: none; display: flex; flex-direction: column; gap: 6px; font-size: 12px; }
    .detail-list li { border-left: 3px solid var(--border); padding: 4px 8px; background: #f9fbfb; }
    .detail-list li.hit { border-left-color: var(--amber); background: var(--amber-bg); }
    .note { padding: 8px 12px; border-radius: var(--radius); background: var(--amber-bg); color: var(--amber); font-size: 12px; margin-bottom: 10px; }
    .empty { color: var(--text-muted); font-size: 13px; padding: 12px 0; }
    code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; background: #edf2f2; padding: 1px 4px; border-radius: 3px; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1 id="wb-title">WFH 课题工作台</h1>
      <div class="meta" id="wb-meta"></div>
    </div>
    <div class="meta" id="wb-health"></div>
  </header>
  <nav class="tabs" id="wb-tabs"></nav>
  <main>
    <section class="panel active" id="tab-overview"></section>
    <section class="panel" id="tab-tasks"></section>
    <section class="panel" id="tab-claims"></section>
    <section class="panel" id="tab-runs"></section>
    <section class="panel" id="tab-drafts"></section>
    <section class="panel" id="tab-health"></section>
  </main>
  <script id="wfh-data" type="application/json">@@WFH_DATA@@</script>
  <script>
  (function () {
    "use strict";
    var SVG_NS = "http://www.w3.org/2000/svg";
    var raw = document.getElementById("wfh-data").textContent || "{}";
    var DATA = JSON.parse(raw);

    function el(tag, attrs, text) {
      var node = document.createElement(tag);
      if (attrs) {
        Object.keys(attrs).forEach(function (k) {
          if (attrs[k] !== null && attrs[k] !== undefined) {
            node.setAttribute(k, String(attrs[k]));
          }
        });
      }
      if (text !== undefined && text !== null) {
        node.textContent = String(text);
      }
      return node;
    }

    function svgEl(tag, attrs, text) {
      var node = document.createElementNS(SVG_NS, tag);
      if (attrs) {
        Object.keys(attrs).forEach(function (k) {
          if (attrs[k] !== null && attrs[k] !== undefined) {
            node.setAttribute(k, String(attrs[k]));
          }
        });
      }
      if (text !== undefined && text !== null) {
        node.textContent = String(text);
      }
      return node;
    }

    function clear(node) {
      while (node.firstChild) { node.removeChild(node.firstChild); }
    }

    var KIND_ZH = { task: "步骤", claim: "主张", experiment: "探索", run: "计算记录", loop: "批量计算", draft: "草稿", decision: "研究决定", citation: "文献", figure: "图表", file: "文件" };
    function kindLabel(k) { return KIND_ZH[k] || "文件"; }
    function badge(text, cls) {
      return el("span", { class: "badge " + (cls || "muted") }, text);
    }

    function makeTable(headers, rows) {
      var table = el("table");
      var thead = el("thead");
      var htr = el("tr");
      headers.forEach(function (h) { htr.appendChild(el("th", null, h)); });
      thead.appendChild(htr);
      table.appendChild(thead);
      var tbody = el("tbody");
      rows.forEach(function (cells) {
        var tr = el("tr");
        cells.forEach(function (c) {
          var td = el("td");
          if (c && typeof c === "object" && c.nodeType) { td.appendChild(c); }
          else { td.textContent = c === null || c === undefined ? "—" : String(c); }
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      return table;
    }

    document.getElementById("wb-title").textContent = (DATA.title || "课题") + " — 课题工作台";
    document.getElementById("wb-meta").textContent =
      "模式：" + (DATA.mode || "—") +
      " ｜ 阶段：" + (DATA.stage || "—") +
      " ｜ 学科包：" + ((DATA.active_packs || []).join(", ") || "无") +
      " ｜ 生成于：" + (DATA.generated_at || "");
    var docOk = DATA.doctor && DATA.doctor.ok;
    document.getElementById("wb-health").textContent =
      docOk ? "记录自检：通过" : ("记录自检：有 " + ((DATA.doctor && DATA.doctor.problems) || []).length + " 项提醒");

    var TAB_DEFS = [
      { id: "overview", label: "总览与证据链" },
      { id: "tasks", label: "步骤" },
      { id: "claims", label: "主张与探索" },
      { id: "runs", label: "计算记录" },
      { id: "drafts", label: "草稿与引文" },
      { id: "health", label: "决定与自检" }
    ];
    var tabsEl = document.getElementById("wb-tabs");
    TAB_DEFS.forEach(function (t, idx) {
      var btn = el("button", { type: "button", class: idx === 0 ? "active" : "" }, t.label);
      btn.addEventListener("click", function () {
        Array.prototype.forEach.call(tabsEl.children, function (b) { b.classList.remove("active"); });
        btn.classList.add("active");
        TAB_DEFS.forEach(function (other) {
          var sec = document.getElementById("tab-" + other.id);
          if (other.id === t.id) { sec.classList.add("active"); }
          else { sec.classList.remove("active"); }
        });
      });
      tabsEl.appendChild(btn);
    });

    var graph = DATA.graph || { nodes: [], edges: [], changed_files: [], draft_index: [], summary: {} };
    var nodes = graph.nodes || [];
    var edges = graph.edges || [];
    var nodeMap = {};
    var fwd = {};
    var bwd = {};
    nodes.forEach(function (n) { nodeMap[n.id] = n; fwd[n.id] = []; bwd[n.id] = []; });
    edges.forEach(function (e) {
      if (fwd[e.source]) { fwd[e.source].push(e.target); }
      if (bwd[e.target]) { bwd[e.target].push(e.source); }
    });

    function bfs(adj, seed) {
      var visited = {};
      var q = [seed];
      visited[seed] = true;
      while (q.length) {
        var cur = q.shift();
        (adj[cur] || []).forEach(function (nxt) {
          if (!visited[nxt]) { visited[nxt] = true; q.push(nxt); }
        });
      }
      return visited;
    }

    var changedSeeds = {};
    (DATA.impact && DATA.impact.seeds || []).forEach(function (s) { changedSeeds[s] = true; });
    var impactedGlobal = {};
    Object.keys(changedSeeds).forEach(function (s) {
      var reach = bfs(fwd, s);
      Object.keys(reach).forEach(function (k) { impactedGlobal[k] = true; });
    });

    // Tab 1: Overview & Interactive Lineage SVG
    var ov = document.getElementById("tab-overview");
    var kpis = el("div", { class: "kpis" });
    var st = DATA.status || {};
    [
      ["证据链条目", (graph.summary && graph.summary.node_count) || 0, ""],
      ["关联数", (graph.summary && graph.summary.edge_count) || 0, ""],
      ["步骤总数", st.total_steps || 0, ""],
      ["已改动的证据", (graph.changed_files || []).length, (graph.changed_files || []).length ? "bad" : "ok"],
      ["待重议事项", (st.open_reopens || []).length, (st.open_reopens || []).length ? "warn" : "ok"],
      ["记录自检提醒", ((DATA.doctor && DATA.doctor.problems) || []).length, docOk ? "ok" : "warn"]
    ].forEach(function (item) {
      var card = el("div", { class: "kpi " + item[2] });
      card.appendChild(el("div", { class: "label" }, item[0]));
      card.appendChild(el("div", { class: "val" }, String(item[1])));
      kpis.appendChild(card);
    });
    ov.appendChild(kpis);

    var toolbar = el("div", { class: "toolbar" });
    var searchInput = el("input", { type: "search", placeholder: "搜索名称、编号或文件…" });
    var onlyImpactedChk = el("input", { type: "checkbox" });
    var onlyImpactedLbl = el("label");
    onlyImpactedLbl.appendChild(onlyImpactedChk);
    onlyImpactedLbl.appendChild(document.createTextNode("只看改动及受影响的条目"));
    var legend = el("div", { class: "legend" });
    [
      ["#0f766e", "探索（试错）"],
      ["#14635e", "正式（确证）"],
      ["#b45309", "受影响/告警"],
      ["#9a352f", "已改动/需复核"]
    ].forEach(function (pair) {
      var span = el("span");
      span.appendChild(el("span", { class: "dot", style: "background:" + pair[0] }));
      span.appendChild(document.createTextNode(pair[1]));
      legend.appendChild(span);
    });
    toolbar.appendChild(searchInput);
    toolbar.appendChild(onlyImpactedLbl);
    toolbar.appendChild(legend);
    ov.appendChild(toolbar);

    var glayout = el("div", { class: "graph-layout" });
    var graphCard = el("div", { class: "card svg-wrap" });
    var sideCard = el("div", { class: "card" });
    sideCard.appendChild(el("h2", null, "影响范围（点击左侧条目）"));
    var sideBody = el("div");
    sideBody.appendChild(el("div", { class: "empty" }, "尚未选中。点击左侧任一条目，可查看它依赖什么、影响哪些结果和草稿段落。"));
    sideCard.appendChild(sideBody);
    glayout.appendChild(graphCard);
    glayout.appendChild(sideCard);
    ov.appendChild(glayout);

    var LAYERS = ["experiment", "file", "table", "run", "loop", "figure", "task", "decision", "claim", "citation", "draft"];
    var selectedNodeId = null;

    function nodeColor(n) {
      if (n.stale) { return { fill: "#fceaea", stroke: "#9a352f" }; }
      if (impactedGlobal[n.id]) { return { fill: "#fef3c7", stroke: "#b45309" }; }
      if (n.track === "explore") { return { fill: "#e6f4f2", stroke: "#0f766e" }; }
      return { fill: "#eef4f4", stroke: "#14635e" };
    }

    function showNodeDetail(nid) {
      clear(sideBody);
      var n = nodeMap[nid];
      if (!n) { return; }
      var down = bfs(fwd, nid);
      var up = bfs(bwd, nid);
      delete down[nid];
      delete up[nid];
      var downIds = Object.keys(down).sort();
      var upIds = Object.keys(up).sort();

      sideBody.appendChild(el("div", { style: "font-weight:700;margin-bottom:4px" }, n.label || n.id));
      var metaRow = el("div", { style: "margin-bottom:8px;display:flex;gap:6px;flex-wrap:wrap" });
      metaRow.appendChild(badge(kindLabel(n.kind), n.track === "explore" ? "explore" : "muted"));
      metaRow.appendChild(badge(n.track === "explore" ? "探索" : "正式", n.track === "explore" ? "explore" : "ok"));
      if (n.stale) { metaRow.appendChild(badge("证据已改动", "bad")); }
      if (n.status) { metaRow.appendChild(badge(n.status, "muted")); }
      sideBody.appendChild(metaRow);

      var list = el("ul", { class: "detail-list" });
      list.appendChild(el("li", null, "编号：" + n.id));
      if (n.stale_reasons && n.stale_reasons.length) {
        list.appendChild(el("li", { class: "hit" }, "需复核原因：" + n.stale_reasons.join("；")));
      }
      list.appendChild(el("li", null, "依赖于（" + upIds.length + "）：" + (upIds.join("、") || "无")));
      list.appendChild(el("li", null, "会影响（" + downIds.length + "）：" + (downIds.join("、") || "无")));
      var hitSet = {};
      hitSet[nid] = true;
      downIds.forEach(function (id) { hitSet[id] = true; });
      var secs = (graph.draft_index || []).filter(function (item) {
        return (item.targets || []).some(function (t) { return !!hitSet[t]; });
      });
      if (secs.length) {
        secs.forEach(function (sec) {
          list.appendChild(el("li", { class: "hit" },
            "受影响段落 " + sec.draft + ":" + sec.line + (sec.heading ? " [" + sec.heading + "]" : "") + " — " + sec.snippet));
        });
      }
      sideBody.appendChild(list);
    }

    function renderGraph() {
      clear(graphCard);
      var q = (searchInput.value || "").trim().toLowerCase();
      var onlyImp = !!onlyImpactedChk.checked;
      var visible = nodes.filter(function (n) {
        if (onlyImp && !impactedGlobal[n.id]) { return false; }
        if (q) {
          var hay = (n.id + " " + (n.label || "") + " " + (n.path || "")).toLowerCase();
          return hay.indexOf(q) !== -1;
        }
        return true;
      });
      if (!visible.length) {
        graphCard.appendChild(el("div", { class: "empty" }, "当前筛选条件下没有可显示的条目。"));
        return;
      }
      var colBuckets = {};
      var activeCols = [];
      LAYERS.forEach(function (k) { colBuckets[k] = []; });
      visible.forEach(function (n) {
        var bucket = colBuckets[n.kind] ? n.kind : "file";
        colBuckets[bucket].push(n);
      });
      LAYERS.forEach(function (k) {
        if (colBuckets[k].length) { activeCols.push(k); }
      });

      var colW = 190, rowH = 52, boxW = 162, boxH = 34, padX = 24, padY = 38;
      var maxRows = 1;
      activeCols.forEach(function (k) { if (colBuckets[k].length > maxRows) { maxRows = colBuckets[k].length; } });
      var width = Math.max(640, padX * 2 + activeCols.length * colW);
      var height = Math.max(320, padY + maxRows * rowH + 24);
      var svg = svgEl("svg", { width: width, height: height, viewBox: "0 0 " + width + " " + height });

      var pos = {};
      activeCols.forEach(function (k, ci) {
        var cx = padX + ci * colW;
        svg.appendChild(svgEl("text", { x: cx + boxW / 2, y: 18, "text-anchor": "middle", style: "font-weight:700;fill:#53676d" }, k));
        colBuckets[k].forEach(function (n, ri) {
          pos[n.id] = { x: cx, y: padY + ri * rowH };
        });
      });

      var highlightSet = null;
      if (selectedNodeId && pos[selectedNodeId]) {
        highlightSet = {};
        highlightSet[selectedNodeId] = true;
        var dn = bfs(fwd, selectedNodeId);
        var up = bfs(bwd, selectedNodeId);
        Object.keys(dn).forEach(function (k) { highlightSet[k] = true; });
        Object.keys(up).forEach(function (k) { highlightSet[k] = true; });
      }

      edges.forEach(function (e) {
        var p1 = pos[e.source], p2 = pos[e.target];
        if (!p1 || !p2) { return; }
        var isLit = !highlightSet || (highlightSet[e.source] && highlightSet[e.target]);
        var line = svgEl("line", {
          x1: p1.x + boxW, y1: p1.y + boxH / 2,
          x2: p2.x, y2: p2.y + boxH / 2,
          stroke: isLit && highlightSet ? "#b45309" : "#9db1b5",
          "stroke-width": isLit && highlightSet ? 2 : 1.2,
          class: isLit ? "" : "dimmed"
        });
        svg.appendChild(line);
      });

      visible.forEach(function (n) {
        var p = pos[n.id];
        var clr = nodeColor(n);
        var isLit = !highlightSet || !!highlightSet[n.id];
        var grp = svgEl("g", { class: "node-group" + (isLit ? "" : " dimmed") });
        grp.appendChild(svgEl("rect", {
          x: p.x, y: p.y, width: boxW, height: boxH, rx: 5,
          fill: clr.fill, stroke: selectedNodeId === n.id ? "#18343c" : clr.stroke,
          "stroke-width": selectedNodeId === n.id ? 2.5 : 1.3
        }));
        var labelTxt = String(n.label || n.id);
        if (labelTxt.length > 21) { labelTxt = labelTxt.slice(0, 20) + "…"; }
        grp.appendChild(svgEl("text", { x: p.x + 8, y: p.y + 21 }, labelTxt));
        grp.addEventListener("click", function () {
          selectedNodeId = (selectedNodeId === n.id) ? null : n.id;
          if (selectedNodeId) { showNodeDetail(selectedNodeId); }
          renderGraph();
        });
        svg.appendChild(grp);
      });
      graphCard.appendChild(svg);
    }

    searchInput.addEventListener("input", renderGraph);
    onlyImpactedChk.addEventListener("change", renderGraph);
    renderGraph();

    // Tab 2: Tasks
    var tasksSec = document.getElementById("tab-tasks");
    var taskNodes = nodes.filter(function (n) { return n.kind === "task"; });
    var tCard = el("div", { class: "card" });
    tCard.appendChild(el("h2", null, "步骤清单（" + taskNodes.length + "）"));
    if (taskNodes.length) {
      tCard.appendChild(makeTable(
        ["编号", "标题", "状态", "阶段", "类型", "证据状态", "路径"],
        taskNodes.map(function (t) {
          var stCls = t.status === "done" ? "ok" : (t.status === "blocked" ? "bad" : "muted");
          return [
            t.task_id || t.id, t.title || "", badge(t.status || "—", stCls),
            t.stage || "—", t.task_kind || "—",
            (t.evidence_gaps && t.evidence_gaps.length) ? badge("待复核", "warn") : (t.evidence_state || "—"),
            t.path || "—"
          ];
        })
      ));
    } else { tCard.appendChild(el("div", { class: "empty" }, "暂无正式步骤记录。")); }
    tasksSec.appendChild(tCard);

    // Tab 3: Claims & Explore/Confirm
    var claimsSec = document.getElementById("tab-claims");
    var cCard = el("div", { class: "card", style: "margin-bottom:14px" });
    var claimNodes = nodes.filter(function (n) { return n.kind === "claim"; });
    cCard.appendChild(el("h2", null, "正式主张（" + claimNodes.length + "）"));
    if (claimNodes.length) {
      cCard.appendChild(makeTable(["编号", "表述", "状态"], claimNodes.map(function (c) {
        return [c.claim_id || c.id, c.statement || "—", badge(c.status || "declared", c.status === "undeclared" ? "bad" : "muted")];
      })));
    } else { cCard.appendChild(el("div", { class: "empty" }, "暂无正式主张记录。")); }
    claimsSec.appendChild(cCard);

    var eCard = el("div", { class: "card" });
    var expNodes = nodes.filter(function (n) { return n.kind === "experiment"; });
    eCard.appendChild(el("h2", null, "探索记录（" + expNodes.length + "）"));
    if (expNodes.length) {
      eCard.appendChild(makeTable(["编号", "标题", "状态", "假设", "转正去向"], expNodes.map(function (x) {
        var promo = x.promoted_to ? ((x.promoted_to.claim || "") + " / " + (x.promoted_to.task || "")) : "未转正";
        return [x.exp_id || x.id, x.title || "—", badge(x.status || "exploratory", x.status === "promoted" ? "ok" : "explore"), x.hypothesis || "—", promo];
      })));
    } else { eCard.appendChild(el("div", { class: "empty" }, "暂无探索记录。")); }
    claimsSec.appendChild(eCard);

    // Tab 4: Runs & Loops
    var runsSec = document.getElementById("tab-runs");
    var rCard = el("div", { class: "card", style: "margin-bottom:14px" });
    var runNodes = nodes.filter(function (n) { return n.kind === "run"; });
    rCard.appendChild(el("h2", null, "计算与分析记录（" + runNodes.length + "）"));
    if (runNodes.length) {
      rCard.appendChild(makeTable(["记录编号", "类别", "所属步骤/探索", "结果", "超时", "耗时(秒)", "记录文件"], runNodes.map(function (r) {
        return [
          r.run_id || r.id,
          badge(r.track === "confirm" ? "正式" : "探索", r.track === "confirm" ? "ok" : "explore"),
          r.task || r.experiment || "—",
          badge(r.exit_code === 0 ? "成功" : "失败", r.exit_code === 0 ? "ok" : "bad"),
          r.timed_out ? badge("超时", "warn") : "否",
          r.duration_seconds !== null && r.duration_seconds !== undefined ? String(r.duration_seconds) : "—",
          r.manifest || "—"
        ];
      })));
    } else { rCard.appendChild(el("div", { class: "empty" }, "暂无计算或分析记录。")); }
    runsSec.appendChild(rCard);

    var lCard = el("div", { class: "card" });
    var loopNodes = nodes.filter(function (n) { return n.kind === "loop"; });
    lCard.appendChild(el("h2", null, "批量重复计算（" + loopNodes.length + "）"));
    if (loopNodes.length) {
      lCard.appendChild(makeTable(["记录编号", "已完成轮次", "停止原因", "最优轮/指标", "记录文件"], loopNodes.map(function (l) {
        var best = (l.best_iter !== null && l.best_iter !== undefined) ? ("第 " + l.best_iter + " 轮 / " + l.best_metric) : "—";
        return [
          l.loop_id || l.id,
          String(l.completed_iters || 0) + " / " + String(l.max_iter || 0),
          badge(l.stop_reason || "—", l.converged ? "ok" : "warn"),
          best, l.manifest || "—"
        ];
      })));
    } else { lCard.appendChild(el("div", { class: "empty" }, "暂无批量重复计算记录。")); }
    runsSec.appendChild(lCard);

    // Tab 5: Drafts & Citations
    var dSec = document.getElementById("tab-drafts");
    var dfCard = el("div", { class: "card", style: "margin-bottom:14px" });
    var draftNodes = nodes.filter(function (n) { return n.kind === "draft"; });
    dfCard.appendChild(el("h2", null, "草稿（" + draftNodes.length + "）"));
    if (draftNodes.length) {
      dfCard.appendChild(makeTable(["草稿文件", "引用与主张出现次数"], draftNodes.map(function (d) {
        var cnt = (graph.draft_index || []).filter(function (x) { return x.draft === d.path; }).length;
        return [d.path || d.label, String(cnt)];
      })));
    } else { dfCard.appendChild(el("div", { class: "empty" }, "暂无草稿文件。")); }
    dSec.appendChild(dfCard);

    var citeCard = el("div", { class: "card" });
    citeCard.appendChild(el("h2", null, "参考文献核验"));
    var cr = DATA.citation_report;
    if (cr) {
      citeCard.appendChild(el("div", { class: "note" }, "核验范围（" + cr.path + "）：" + (cr.scope || "仅核验身份，不做全文蕴含")));
      citeCard.appendChild(makeTable(["文献", "DOI", "结果", "核验来源"], (cr.results || []).map(function (r) {
        var ok = r.status === "verified" || r.status === "verified_by_title_unconfirmed_doi";
        return [r.key || "—", r.doi || "—", badge(r.status || "—", ok ? "ok" : (r.status === "network_unavailable" ? "warn" : "bad")), r.source || "—"];
      })));
    } else {
      citeCard.appendChild(el("div", { class: "empty" }, "尚未核验参考文献。对 AI 说“核验参考文献”即可生成。"));
    }
    dSec.appendChild(citeCard);

    // Tab 6: Decisions, Packs & Health
    var hSec = document.getElementById("tab-health");
    var decCard = el("div", { class: "card", style: "margin-bottom:14px" });
    var decNodes = nodes.filter(function (n) { return n.kind === "decision"; });
    decCard.appendChild(el("h2", null, "研究决定与重议（" + decNodes.length + "）"));
    if (decNodes.length) {
      decCard.appendChild(makeTable(["编号", "类型", "标题", "状态", "路径"], decNodes.map(function (d) {
        return [d.decision_id || d.id, d.decision_type || "—", d.label || "—", badge(d.status || "—", d.status === "open" ? "warn" : "muted"), d.path || "—"];
      })));
    } else { decCard.appendChild(el("div", { class: "empty" }, "暂无研究决定或重议记录。")); }
    hSec.appendChild(decCard);

    var pkCard = el("div", { class: "card", style: "margin-bottom:14px" });
    pkCard.appendChild(el("h2", null, "学科检查清单"));
    var activeSet = {};
    (DATA.active_packs || []).forEach(function (name) { activeSet[name] = true; });
    pkCard.appendChild(makeTable(["清单", "名称", "状态", "审稿常见质疑数", "简介"], (DATA.available_packs || []).map(function (p) {
      return [p.name, p.title + " / " + p.title_en, badge(activeSet[p.name] ? "已启用" : "未启用", activeSet[p.name] ? "ok" : "muted"), String(p.trap_count || 0), p.summary || ""];
    })));
    hSec.appendChild(pkCard);

    var docCard = el("div", { class: "card" });
    var probs = (DATA.doctor && DATA.doctor.problems) || [];
    docCard.appendChild(el("h2", null, "记录自检"));
    if (probs.length) {
      docCard.appendChild(makeTable(["序号", "提醒"], probs.map(function (p, i) {
        return [badge(String(i + 1), "bad"), p.message || ""];
      })));
    } else {
      docCard.appendChild(el("div", { class: "empty" }, "课题记录自检未发现问题。"));
    }
    hSec.appendChild(docCard);
  })();
  </script>
</body>
</html>
'''


def render_html(payload):
    """Render payload dict into a self-contained single-file HTML string."""
    safe_json = _safe_json_for_script(payload)
    return HTML_TEMPLATE.replace('@@WFH_DATA@@', safe_json)


def refresh(root, *, output=DEFAULT_FILENAME, existing_only=False):
    """Generate or refresh the single-file HTML workbench atomically."""
    ws = Path(root).resolve()
    rel = canonical_cli_path(ws, output or DEFAULT_FILENAME)
    target = ws / rel
    if existing_only and not target.is_file():
        return None
    payload = collect_payload(ws)
    atomic_write_text(target, render_html(payload))
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace', type=Path)
    parser.add_argument('--output', default=DEFAULT_FILENAME)
    parser.add_argument('--refresh-existing', action='store_true')
    args = parser.parse_args(argv)
    target = refresh(args.workspace, output=args.output, existing_only=args.refresh_existing)
    if target is None:
        print(json.dumps({'ok': True, 'skipped': True}, ensure_ascii=False))
        return 0
    print(json.dumps({'ok': True, 'output': str(target)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
