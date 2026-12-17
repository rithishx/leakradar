"""Build a self-contained 3D globe page from scored events.

Usage:
    python map/build_globe.py out/scored.jsonl --europe map/europe.json \
        --lib map/globe.gl.min.js --out out/globe.html

Same data as build_map.py, drawn on a 3D WebGL globe (globe.gl, MIT). The
library is inlined, so the file works offline. Countries are coloured by the
per-country value for the selected event and raised out of the globe by the
same value. Click a country for the three components.
"""
import argparse
import json

from build_map import hms, read_jsonl

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>LeakRadar globe: route leak impact in Europe</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root {
    --bg: #0b1220; --panel: #121c30ee; --line: #24344f; --text: #dbe6f5;
    --dim: #8fa3bf; --accent: #5fb4ff;
  }
  * { box-sizing: border-box; margin: 0; }
  html, body { height: 100%; }
  body { background: var(--bg); color: var(--text); overflow: hidden;
         font: 15px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
  #globe { position: absolute; inset: 0; }
  header { position: absolute; top: 0; left: 0; right: 0; padding: 14px 20px;
           pointer-events: none; z-index: 2; }
  header h1 { font-size: 19px; font-weight: 650; }
  header p { color: var(--dim); font-size: 13px; margin-top: 2px; }
  header a { color: var(--accent); pointer-events: auto; }
  .side { position: absolute; top: 70px; right: 14px; bottom: 14px; width: 330px;
          display: flex; flex-direction: column; gap: 12px; z-index: 2;
          overflow-y: auto; }
  .card { background: var(--panel); border: 1px solid var(--line);
          border-radius: 10px; padding: 12px 14px; backdrop-filter: blur(4px); }
  .card h2 { font-size: 12.5px; font-weight: 600; color: var(--dim);
             text-transform: uppercase; letter-spacing: .06em; margin-bottom: 7px; }
  select { width: 100%; background: #0e1626; color: var(--text); border: 1px solid var(--line);
           border-radius: 6px; padding: 7px; font-size: 13.5px; }
  .big { font-size: 28px; font-weight: 700; margin: 2px 0 4px; }
  .brief { color: #f3b35c; font-size: 13px; }
  .note { color: var(--dim); font-size: 12.5px; margin-top: 6px; }
  .bars div { margin: 5px 0 9px; }
  .bars .lbl { display: flex; justify-content: space-between; font-size: 13px;
               color: var(--dim); margin-bottom: 3px; }
  .bars .track { height: 8px; background: #0e1626; border-radius: 4px; overflow: hidden; }
  .bars .fill { height: 100%; background: var(--accent); border-radius: 4px; }
  .evlist { list-style: none; max-height: 220px; overflow-y: auto; }
  .evlist li { display: flex; justify-content: space-between; gap: 8px; padding: 5px 8px;
               border-radius: 6px; cursor: pointer; font-size: 13.5px; }
  .evlist li:hover { background: #0e1626; }
  .evlist li.on { background: #16263f; outline: 1px solid var(--line); }
  .evlist .sc { color: var(--accent); font-variant-numeric: tabular-nums; font-weight: 600; }
  .evlist .d { color: var(--dim); }
  button { background: #0e1626; color: var(--text); border: 1px solid var(--line);
           border-radius: 6px; padding: 6px 10px; font-size: 13px; cursor: pointer; }
  button:hover { border-color: var(--accent); }
  .legend { display: flex; align-items: center; gap: 8px; margin-top: 8px; font-size: 12px;
            color: var(--dim); }
  .legend .bar { flex: 1; height: 8px; border-radius: 4px;
    background: linear-gradient(90deg, #16263f, #1d4f7a, #2a86b8, #53c5d8, #a8f0d4); }
</style>
</head>
<body>
<div id="globe"></div>
<header>
  <h1>Route leak impact in Europe</h1>
  <p>Countries rise and brighten with the per-country value for the selected event.
     Drag to turn, scroll to zoom, click a country for its three parts. __DATANOTE__ · v17</p>
</header>
<div class="side">
  <div class="card">
    <h2>Most severe events</h2>
    <ul class="evlist" id="evlist"></ul>
    <div class="note" id="count"></div>
  </div>
  <div class="card">
    <h2>All events</h2>
    <select id="evsel"></select>
    <div class="note" id="evinfo"></div>
    <div style="margin-top:8px; display:flex; gap:8px;">
      <button id="focus">Focus Europe</button>
      <button id="spin">Pause spin</button>
    </div>
    <div class="legend"><span>0</span><div class="bar"></div><span>100</span></div>
    <div class="note"><span style="color:#9fb4d0">&#9679;</span> AS node &nbsp;
      <span style="color:#39d98a">&#9472;&#9472;</span> route &nbsp;
      <span style="color:#ff5a5a">&#9472;&#9472;</span> leak hop &nbsp;
      <span style="color:#53c5d8">&#9679;</span> origin</div>
  </div>
  <div class="card">
    <h2>AS graph for this event</h2>
    <div id="fg" style="border-radius:8px; overflow:hidden; background:#0e1626;"></div>
    <div class="note">Same event as the globe. Nodes are ASes, green links are the route,
      red links touch the leaker. Drag nodes, scroll to zoom.</div>
  </div>
  <div class="card" id="detail">
    <h2 id="cname">Pick a country</h2>
    <div id="cbody" class="note">Click a country on the globe.</div>
  </div>
</div>
<script>__LIB__</script>
<script>__FGLIB__</script>
<script>
window.addEventListener("error", e => {
  let b = document.getElementById("errbar");
  if (!b){ b = document.createElement("div"); b.id = "errbar";
    b.style.cssText = "position:fixed;bottom:8px;left:8px;z-index:9;background:#3a1420;" +
      "color:#ffb3b3;border:1px solid #7a2a3a;border-radius:6px;padding:6px 10px;" +
      "font:12px monospace;max-width:60%";
    document.body.appendChild(b); }
  b.textContent = "page error: " + (e.message || e.type);
});
const EUROPE = __EUROPE__;
const WORLD = __WORLD__;     // [[name, a2, rings], ...] countries outside the study area
const PATHS = __PATHS__;     // event id -> {leaker, paths: [[asn,...]], countries: {asn: cc}}
const CENTROIDS = __CENTROIDS__;   // cc -> [lat, lng]
const EVENTS = __EVENTS__;   // r[cc] = [score, spread, duration_part, dependency(, ci_lo, ci_hi)]
const NAMES = __NAMES__;
const features = Object.entries(EUROPE).map(([cc, rings]) => ({
  type: "Feature", properties: { cc },
  geometry: { type: "MultiPolygon", coordinates: rings.map(r => [r]) }
})).concat(WORLD.map(([name, a2, rings]) => ({
  type: "Feature", properties: { name, bg: true },
  geometry: { type: "MultiPolygon", coordinates: rings.map(r => [r]) }
})));
function color(v){
  if (v == null) return "#141f33";
  const stops = [[0x16,0x26,0x3f],[0x1d,0x4f,0x7a],[0x2a,0x86,0xb8],[0x53,0xc5,0xd8],[0xa8,0xf0,0xd4]];
  const t = Math.max(0, Math.min(1, v/100)) * (stops.length-1);
  const i = Math.min(stops.length-2, Math.floor(t)), f = t-i;
  const c = stops[i].map((a,k)=>Math.round(a+(stops[i+1][k]-a)*f));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}
let cur = -1, selCC = null;           // -1 = overview: all events at once
const MAXR = {};                        // cc -> [best score, event index]
EVENTS.forEach((e, i) => { for (const cc in e.r)
  if (!(cc in MAXR) || e.r[cc][0] > MAXR[cc][0]) MAXR[cc] = [e.r[cc][0], i]; });
const WITH_PATHS = EVENTS.map((e, i) => i).filter(i => PATHS[String(EVENTS[i].id)])
  .filter(i => !EVENTS[i].brief).slice(0, 80);
const el = document.getElementById("globe");
const globe = new Globe(el)
  .backgroundColor("#0b1220")
  .showAtmosphere(true).atmosphereColor("#5fb4ff").atmosphereAltitude(0.16)
  .polygonsData(features)
  .polygonCapColor(f => f.properties.bg ? "#141f33" : color(val(f)))
  .polygonSideColor(() => "rgba(95,180,255,0.10)")
  .polygonStrokeColor(() => "#33496b")
  .polygonAltitude(f => f.properties.bg ? 0.008 : 0.008 + 0.055 * ((val(f) ?? 0) / 100))
  .polygonsTransitionDuration(400)
  .polygonLabel(f => {
    const label = f.properties.bg
      ? `${f.properties.name} (outside the study area)`
      : `${NAMES[f.properties.cc] || f.properties.cc}: ` +
        (val(f) != null ? val(f).toFixed(1) + (cur === -1 ? " (worst event)" : "") : "no data");
    return `<div style="background:#060b14;border:1px solid #24344f;border-radius:6px;
      padding:5px 9px;font-size:13px;color:#dbe6f5">${label}</div>`;
  })
  .onPolygonClick(f => { if (!f.properties.bg) select(f.properties.cc); });
globe.globeMaterial().color.set("#0d1526");
const mat = globe.globeMaterial();
mat.emissive && mat.emissive.set("#07101e");
function fit(){ globe.width(el.clientWidth).height(el.clientHeight); }
addEventListener("resize", fit); fit();
globe.pointOfView({ lat: 51, lng: 12, altitude: 1.0 }, 0);
const ctl = globe.controls(); ctl.autoRotate = true; ctl.autoRotateSpeed = 0.5;
let lastL = null, zoomClose = false;
function refreshLabels(){
  if (!lastL) return;
  globe.htmlElementsData(zoomClose ? lastL.htmlAll : lastL.htmlTop);
}
globe.onZoom(pov => {
  const close = pov.altitude < 0.8;
  if (close !== zoomClose){ zoomClose = close; refreshLabels(); }
});
function val(f){
  const cc = f.properties.cc;
  if (cur === -1) return cc in MAXR ? MAXR[cc][0] : null;
  const r = EVENTS[cur].r[cc]; return r ? r[0] : null;
}

function asnPos(asn, cc){
  const c = CENTROIDS[cc];
  if (!c) return null;
  const h = (asn * 2654435761) >>> 0;              // deterministic jitter per AS
  return [c[0] + ((h % 100) / 100 - 0.5) * 4, c[1] + (((h >> 8) % 100) / 100 - 0.5) * 6];
}
function countryAlt(cc){
  if (!cc) return 0.008;
  const v = cur === -1 ? (cc in MAXR ? MAXR[cc][0] : null)
                       : (EVENTS[cur].r[cc] ? EVENTS[cur].r[cc][0] : null);
  return 0.008 + 0.055 * ((v ?? 0) / 100);
}
let labelLeakers = new Set();
function routeLayers(ev){
  const infos = ev === null
    ? WITH_PATHS.map(i => PATHS[String(EVENTS[i].id)])
    : (PATHS[String(ev.id)] ? [PATHS[String(ev.id)]] : []);
  labelLeakers = new Set(WITH_PATHS.slice(0, 10).map(i => EVENTS[i].leaker));
  const nodes = new Map(), arcs = new Map();
  for (const info of infos)
  for (const path of info.paths){
    const pts = path.map(a => ({ asn: a, p: asnPos(a, info.countries[String(a)]) }))
                    .filter(x => x.p);
    if (!pts.length) continue;
    for (const x of pts){
      const kind = x.asn === info.leaker ? "leaker" :
                   x.asn === path[path.length - 1] ? "origin" : "transit";
      if (!nodes.has(x.asn) || kind !== "transit")
        nodes.set(x.asn, { ...x, kind, alt: countryAlt(info.countries[String(x.asn)]) });
    }
    for (let i = 0; i < pts.length - 1; i++){
      const a = pts[i], b = pts[i + 1];
      const leak = a.asn === info.leaker || b.asn === info.leaker;
      arcs.set(a.asn + "-" + b.asn, {
        startLat: a.p[0], startLng: a.p[1], endLat: b.p[0], endLng: b.p[1], leak });
    }
  }
  const many = infos.length > 1;
  return {
    nodes: [...nodes.values()].map(n => ({ lat: n.p[0], lng: n.p[1], asn: n.asn,
      kind: n.kind, alt: n.alt })),
    arcs: [...arcs.values()],
    labels: [...nodes.values()].map(n => ({ lat: n.p[0], lng: n.p[1],
      text: "", kind: n.kind, alt: n.alt })),
    htmlTop: [...nodes.values()]
      .filter(n => !many || (n.kind === "leaker" && labelLeakers.has(n.asn)))
      .map(n => ({ lat: n.p[0], lng: n.p[1], asn: n.asn, kind: n.kind, alt: n.alt })),
    htmlAll: [...nodes.values()]
      .map(n => ({ lat: n.p[0], lng: n.p[1], asn: n.asn, kind: n.kind, alt: n.alt }))
  };
}
const NODE_COLOR = { leaker: "#ff5a5a", origin: "#53c5d8", transit: "#9fb4d0" };
globe
  .arcColor(a => a.leak ? "#ff5a5a" : "#39d98a")
  .arcStroke(a => a.leak ? 0.05 : 0.03)
  .arcAltitude(a => a.leak ? 0.1 : 0.06)
  .arcDashLength(0.95).arcDashGap(0.06).arcDashAnimateTime(1400)
  .arcsTransitionDuration(300)
  .labelText("text").labelSize(1.3).labelDotRadius(0.16)
  .labelColor(n => NODE_COLOR[n.kind]).labelAltitude(n => (n.alt ?? 0.008) + 0.002)
  .ringColor(n => t => RING_RGBA[n.kind] + (1 - t) + ")")
  .ringMaxRadius(n => n.kind === "leaker" ? 1.8 : 1.0)
  .ringPropagationSpeed(1.1)
  .ringRepeatPeriod(1300)
  .ringAltitude(n => (n.alt ?? 0.008) + 0.003)
  .htmlAltitude(n => (n.alt ?? 0.008) + 0.008)
  .htmlElement(d => {
    const el = document.createElement("div");
    el.textContent = "AS" + d.asn;
    el.style.cssText = "font:600 11px ui-monospace,monospace; pointer-events:none;" +
      "color:#e8f0fa; transform:translate(9px,-16px);" +
      "text-shadow:0 1px 3px #060b14,0 0 6px #060b14,0 0 2px #060b14;";
    return el;
  })
  .htmlElementVisibilityModifier((el, isVisible) => el.style.opacity = isVisible ? 1 : 0);
const RING_RGBA = { leaker: "rgba(255,90,90,", origin: "rgba(83,197,216,", transit: "rgba(159,180,208," };

const sel = document.getElementById("evsel"), list = document.getElementById("evlist");
{ const o = document.createElement("option"); o.value = -1;
  o.textContent = "Overview · all events at once"; sel.appendChild(o); }
{ const li = document.createElement("li");
  li.innerHTML = `<span><b>Overview</b></span><span class="d">all events</span><span class="sc">&#9679;</span>`;
  li.addEventListener("click", ()=>setEvent(-1)); list.appendChild(li); }
EVENTS.forEach((e,i)=>{
  const o = document.createElement("option"); o.value = i;
  o.textContent = `Event ${e.id} · AS${e.leaker} · best ${e.best.toFixed(1)} · ${e.dur}` + (e.brief ? " · brief" : "");
  sel.appendChild(o);
});
EVENTS.slice(0, 12).forEach((e,i)=>{
  const li = document.createElement("li");
  li.innerHTML = `<span>AS${e.leaker}</span><span class="d">${e.dur}</span><span class="sc">${e.best.toFixed(1)}</span>`;
  li.addEventListener("click", ()=>setEvent(i));
  list.appendChild(li);
});
// list rows are offset by 1: row 0 is the overview entry
document.getElementById("count").textContent =
  `${EVENTS.length} events in this dataset, ${EVENTS.filter(e=>e.brief).length} below the brief cut-off.`;
function setEvent(i){
  cur = i; sel.value = i;
  [...list.children].forEach((li,k)=>li.classList.toggle("on", k===i+1));
  globe.polygonCapColor(globe.polygonCapColor());     // re-evaluate accessors
  globe.polygonAltitude(globe.polygonAltitude());
  const L = routeLayers(i === -1 ? null : EVENTS[cur]);
  const rings = i === -1 ? L.nodes.filter(n => n.kind === "leaker") : L.nodes;
  lastL = L;
  globe.arcsData(L.arcs).labelsData(L.labels).ringsData(rings);
  refreshLabels();
  try { if (fg) fg.graphData(graphData(i === -1 ? EVENTS[0] : EVENTS[cur])); } catch (e) {}
  if (i === -1){
    document.getElementById("evinfo").textContent =
      `Overview: the routes of the ${WITH_PATHS.length} sustained events, all at once. ` +
      `Country shading shows each country's worst event. The graph shows the top event.`;
  } else {
    const ev = EVENTS[cur];
    document.getElementById("evinfo").textContent =
      `Leaker AS${ev.leaker} · duration ${ev.dur} · seen by ${ev.n_points} observation point(s)` +
      (ev.brief ? " · below the brief cut-off, so duration counts as 0" : "");
  }
  if (selCC) select(selCC);
}
function select(cc){
  selCC = cc;
  const ei = cur === -1 ? (cc in MAXR ? MAXR[cc][1] : 0) : cur;
  const r = EVENTS[ei].r[cc];
  document.getElementById("cname").textContent = NAMES[cc] || cc;
  const body = document.getElementById("cbody");
  if (!r){ body.innerHTML = "No dependency data for this country in this run."; return; }
  const bar = (label, v) => `<div><div class="lbl"><span>${label}</span><span>${v.toFixed(2)}</span></div>
    <div class="track"><div class="fill" style="width:${Math.round(v*100)}%"></div></div></div>`;
  body.innerHTML =
    `<div class="big">${r[0].toFixed(1)}</div>` +
    (r.length > 4 ? `<div class="note">95% interval [${r[4].toFixed(1)}, ${r[5].toFixed(1)}]</div>` : "") +
    (cur === -1 ? `<div class="note">Worst event for this country: AS${EVENTS[ei].leaker}, ${EVENTS[ei].dur}</div>` : "") +
    (EVENTS[ei].brief ? `<div class="brief">brief event: shorter than the cut-off</div>` : "") +
    `<div class="bars">` + bar("Spread", r[1]) + bar("Duration part", r[2]) +
    bar("Dependency", r[3]) + `</div>`;
}
const fgEl = document.getElementById("fg");
let fg = null;
try { fg = new ForceGraph(fgEl); } catch (e) { try { fg = ForceGraph()(fgEl); } catch (e2) {} }
try { if (fg) fg.width(298).height(240).backgroundColor("#0e1626")
  .nodeId("id").nodeVal(n => n.kind === "leaker" ? 9 : 5)
  .nodeColor(n => NODE_COLOR[n.kind])
  .nodeLabel(n => "AS" + n.id + (n.kind !== "transit" ? " (" + n.kind + ")" : ""))
  .linkColor(l => l.leak ? "#ff5a5a" : "#39d98a")
  .linkWidth(l => l.leak ? 3 : 1.6)
  .linkDirectionalParticles(2).linkDirectionalParticleSpeed(0.006)
  .linkDirectionalParticleColor(l => l.leak ? "#ff5a5a" : "#39d98a")
  .nodeCanvasObjectMode(() => "after")
  .nodeCanvasObject((n, ctx, scale) => {
    ctx.font = `${Math.max(10/scale, 3)}px sans-serif`;
    ctx.fillStyle = NODE_COLOR[n.kind];
    ctx.textAlign = "center";
    ctx.fillText("AS" + n.id, n.x, n.y - 8/scale);
  });
} catch (e) { fg = null; fgEl.innerHTML = '<div class="note" style="padding:10px">graph panel unavailable in this browser</div>'; }
function graphData(ev){
  const info = PATHS[String(ev.id)];
  if (!info) return { nodes: [], links: [] };
  const nodes = new Map(), links = new Map();
  for (const path of info.paths){
    path.forEach((a, i) => {
      const kind = a === info.leaker ? "leaker" : i === path.length - 1 ? "origin" : "transit";
      if (!nodes.has(a) || kind !== "transit") nodes.set(a, { id: a, kind });
      if (i < path.length - 1){
        const b = path[i + 1];
        links.set(a + "-" + b, { source: a, target: b,
          leak: a === info.leaker || b === info.leaker });
      }
    });
  }
  return { nodes: [...nodes.values()], links: [...links.values()] };
}
sel.addEventListener("change", ()=>setEvent(+sel.value));
document.getElementById("focus").addEventListener("click",
  ()=>globe.pointOfView({ lat: 50, lng: 12, altitude: 0.55 }, 800));
document.getElementById("spin").addEventListener("click", e=>{
  ctl.autoRotate = !ctl.autoRotate;
  e.target.textContent = ctl.autoRotate ? "Pause spin" : "Spin";
});
setEvent(-1);
</script>
</body>
</html>
"""

NAMES = {
    "AD": "Andorra", "AL": "Albania", "AT": "Austria", "BA": "Bosnia and Herzegovina",
    "BE": "Belgium", "BG": "Bulgaria", "BY": "Belarus", "CH": "Switzerland", "CY": "Cyprus",
    "CZ": "Czechia", "DE": "Germany", "DK": "Denmark", "EE": "Estonia", "ES": "Spain",
    "FI": "Finland", "FO": "Faroe Islands", "FR": "France", "GB": "United Kingdom",
    "GG": "Guernsey", "GI": "Gibraltar", "GR": "Greece", "HR": "Croatia", "HU": "Hungary",
    "IE": "Ireland", "IM": "Isle of Man", "IS": "Iceland", "IT": "Italy", "JE": "Jersey",
    "LI": "Liechtenstein", "LT": "Lithuania", "LU": "Luxembourg", "LV": "Latvia",
    "MC": "Monaco", "MD": "Moldova", "ME": "Montenegro", "MK": "North Macedonia",
    "MT": "Malta", "NL": "Netherlands", "NO": "Norway", "PL": "Poland", "PT": "Portugal",
    "RO": "Romania", "RS": "Serbia", "SE": "Sweden", "SI": "Slovenia", "SK": "Slovakia",
    "SM": "San Marino", "UA": "Ukraine", "VA": "Vatican", "XK": "Kosovo",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scored", help="scored.jsonl from `leakradar score`")
    ap.add_argument("--europe", default="map/europe.json")
    ap.add_argument("--world", default="map/world.json",
                    help="background countries outside the study area")
    ap.add_argument("--paths", help="paths.json from map/export_paths.py (optional)")
    ap.add_argument("--lib", default="map/globe.gl.min.js", help="globe.gl bundle to inline")
    ap.add_argument("--fglib", default="map/force-graph.min.js",
                    help="force-graph bundle to inline (the AS graph panel)")
    ap.add_argument("--out", default="out/globe.html")
    ap.add_argument("--note", default="")
    a = ap.parse_args()

    europe = json.load(open(a.europe))
    world = json.load(open(a.world))
    paths = json.load(open(a.paths)) if a.paths else {}
    lib = open(a.lib).read()
    fglib = open(a.fglib).read()

    def centroid(rings):
        ring = max(rings, key=len)
        return [round(sum(p[1] for p in ring) / len(ring), 2),
                round(sum(p[0] for p in ring) / len(ring), 2)]

    centroids = {cc: centroid(rings) for cc, rings in europe.items()}
    for name, a2, rings in world:
        centroids.setdefault(a2, centroid(rings))
    scored = read_jsonl(a.scored)
    events = []
    for e in scored:
        r = {}
        for cc, x in e["regions"].items():
            row = [x["score"], x["spread"], x["duration_component"], x["dependency"]]
            if x.get("ci95"):
                row += [x["ci95"][0], x["ci95"][1]]
            r[cc] = row
        events.append(dict(id=e["id"], leaker=e["leaker"], brief=e.get("brief", False),
                           n_points=e.get("n_points"), dur=hms(e.get("duration_s")),
                           best=max((v[0] for v in r.values()), default=0.0), r=r))
    events.sort(key=lambda e: -e["best"])

    html = (TEMPLATE
            .replace("__LIB__", lib)
            .replace("__FGLIB__", fglib)
            .replace("__EUROPE__", json.dumps(europe, separators=(",", ":")))
            .replace("__WORLD__", json.dumps(world, separators=(",", ":")))
            .replace("__PATHS__", json.dumps(paths, separators=(",", ":")))
            .replace("__CENTROIDS__", json.dumps(centroids, separators=(",", ":")))
            .replace("__EVENTS__", json.dumps(events, separators=(",", ":")))
            .replace("__NAMES__", json.dumps(NAMES, separators=(",", ":")))
            .replace("__DATANOTE__", a.note))
    with open(a.out, "w") as f:
        f.write(html)
    print(f"wrote {a.out}: {len(events)} events, {len(europe)} countries")


if __name__ == "__main__":
    main()
