"""Build the deck.gl test view: tilted 3D map of Europe with leak routes.

Usage:
    python map/build_deck.py out/scored_real.jsonl --paths out/paths_real.json \
        --europe map/europe.json --world map/world.json \
        --lib map/deckgl.min.js --out out/deck.html

deck.gl (MIT, vis.gl) draws everything in WebGL with widths in screen pixels,
so routes stay hairline at any zoom, nodes are flat circles and ASN labels
sit on top. No map tiles: the base map is the same Natural Earth outlines as
the other views, so the file works offline.
"""
import argparse
import json

from build_map import hms, read_jsonl

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>LeakRadar deck.gl test: route leaks over Europe</title>
<meta name="claude:search" content="Test view of the CS 5 LeakRadar student project drawn with deck.gl: a tilted 3D map of Europe where countries rise with the measured leak impact, hairline arcs show real BGP leak routes from 17 Dec 2026, flat circles mark each AS and ASN labels appear as you zoom. Dark navy, pan, zoom and tilt like a flight map.">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root { --bg:#0b1220; --panel:#121c30ee; --line:#24344f; --text:#dbe6f5;
          --dim:#8fa3bf; --accent:#5fb4ff; }
  * { box-sizing:border-box; margin:0; }
  html, body { height:100%; }
  body { background:var(--bg); color:var(--text); overflow:hidden;
         font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif; }
  @media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
  #map { position:absolute; inset:0; }
  header { position:absolute; top:0; left:0; right:360px; padding:14px 20px;
           pointer-events:none; z-index:2; }
  header h1 { font-size:19px; font-weight:650; }
  header p { color:var(--dim); font-size:13px; margin-top:2px; }
  .side { position:absolute; top:14px; right:14px; width:330px; z-index:2;
          display:flex; flex-direction:column; gap:12px; max-height:calc(100% - 28px);
          overflow-y:auto; }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:10px;
          padding:12px 14px; backdrop-filter:blur(4px); }
  .card h2 { font-size:12.5px; font-weight:600; color:var(--dim);
             text-transform:uppercase; letter-spacing:.06em; margin-bottom:7px; }
  select { width:100%; background:#0e1626; color:var(--text); border:1px solid var(--line);
           border-radius:6px; padding:7px; font-size:13.5px; }
  .evlist { list-style:none; max-height:240px; overflow-y:auto; }
  .evlist li { display:flex; justify-content:space-between; gap:8px; padding:5px 8px;
               border-radius:6px; cursor:pointer; font-size:13.5px; }
  .evlist li:hover { background:#0e1626; }
  .evlist li.on { background:#16263f; outline:1px solid var(--line); }
  .evlist .sc { color:var(--accent); font-weight:600; font-variant-numeric:tabular-nums; }
  .evlist .d { color:var(--dim); }
  .note { color:var(--dim); font-size:12.5px; margin-top:6px; }
  .row { display:flex; gap:8px; margin-top:8px; flex-wrap:wrap; }
  button { background:#0e1626; color:var(--text); border:1px solid var(--line);
           border-radius:6px; padding:6px 10px; font-size:13px; cursor:pointer; }
  button:hover, button.on { border-color:var(--accent); }
  .legend { display:flex; align-items:center; gap:8px; margin-top:8px; font-size:12px; color:var(--dim); }
  .legend .bar { flex:1; height:8px; border-radius:4px;
    background:linear-gradient(90deg,#16263f,#1d4f7a,#2a86b8,#53c5d8,#a8f0d4); }
  .big { font-size:28px; font-weight:700; margin:2px 0 4px; }
  .bars div { margin:5px 0 9px; }
  .bars .lbl { display:flex; justify-content:space-between; font-size:13px; color:var(--dim); margin-bottom:3px; }
  .bars .track { height:8px; background:#0e1626; border-radius:4px; overflow:hidden; }
  .bars .fill { height:100%; background:var(--accent); border-radius:4px; }
  #err { position:fixed; bottom:8px; left:8px; z-index:9; display:none; background:#3a1420;
         color:#ffb3b3; border:1px solid #7a2a3a; border-radius:6px; padding:6px 10px; font:12px monospace; }
</style>
</head>
<body>
<div id="map"></div>
<header>
  <h1>Route leaks over Europe · deck.gl test</h1>
  <p>Drag to pan, scroll to zoom, right-drag or Ctrl-drag to tilt and turn.
     Countries rise with their value. Labels appear as you zoom in. __DATANOTE__</p>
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
    <div class="row">
      <button id="v3d" class="on">3D tilt</button>
      <button id="v2d">Flat</button>
      <button id="home">Reset view</button>
      <button id="orbit" class="on">Pause orbit</button>
    </div>
    <div class="legend"><span>0</span><div class="bar"></div><span>100</span></div>
    <div class="note"><span style="color:#cfe0f5">&#9679;</span> AS &nbsp;
      <span style="color:#53c5d8">&#9679;</span> origin &nbsp;
      <span style="color:#ff5a5a">&#9679;</span> leaker &nbsp;
      <span style="color:#39d98a">&#9472;</span> route &nbsp;
      <span style="color:#ff5a5a">&#9472;</span> leak hop</div>
  </div>
  <div class="card">
    <h2 id="cname">Pick a country</h2>
    <div id="cbody" class="note">Click a country on the map.</div>
  </div>
</div>
<div id="err"></div>
<script>__LIB__</script>
<script>
addEventListener("error", e => { const b = document.getElementById("err");
  b.style.display = "block"; b.textContent = "page error: " + (e.message || e.type); });
const EUROPE = __EUROPE__, WORLD = __WORLD__, EVENTS = __EVENTS__, PATHS = __PATHS__,
      NAMES = __NAMES__, CENTROIDS = __CENTROIDS__;

const RAMP = [[0x16,0x26,0x3f],[0x1d,0x4f,0x7a],[0x2a,0x86,0xb8],[0x53,0xc5,0xd8],[0xa8,0xf0,0xd4]];
function ramp(v){
  if (v == null) return [20,31,51];
  const t = Math.max(0, Math.min(1, v/100)) * (RAMP.length-1);
  const i = Math.min(RAMP.length-2, Math.floor(t)), f = t-i;
  return RAMP[i].map((a,k)=>Math.round(a+(RAMP[i+1][k]-a)*f));
}
const KIND = { leaker:[255,90,90], origin:[83,197,216], transit:[207,224,245] };

const geo = (cc, rings, bg, name) => ({ type:"Feature", properties:{ cc, bg, name },
  geometry:{ type:"MultiPolygon", coordinates: rings.map(r => [r]) } });
const COUNTRIES = Object.entries(EUROPE).map(([cc, r]) => geo(cc, r, false, NAMES[cc] || cc))
  .concat(WORLD.map(([name, a2, r]) => geo(a2, r, true, name)));

// worst event per country, for the overview
const MAXR = {};
EVENTS.forEach((e, i) => { for (const cc in e.r)
  if (!(cc in MAXR) || e.r[cc][0] > MAXR[cc][0]) MAXR[cc] = [e.r[cc][0], i]; });
const SUSTAINED = EVENTS.map((e,i)=>i).filter(i => !EVENTS[i].brief && PATHS[String(EVENTS[i].id)]).slice(0, 80);
const TOP_LEAKERS = new Set(SUSTAINED.slice(0, 10).map(i => EVENTS[i].leaker));

let cur = -1, selCC = null, zoom = 3.6, clock = 0, orbit = true;
const value = cc => cur === -1 ? (cc in MAXR ? MAXR[cc][0] : null)
                               : (EVENTS[cur].r[cc] ? EVENTS[cur].r[cc][0] : null);

function asnPos(asn, cc){
  const c = CENTROIDS[cc]; if (!c) return null;
  const h = (asn * 2654435761) >>> 0;
  return [c[1] + (((h >> 8) % 100) / 100 - 0.5) * 5, c[0] + ((h % 100) / 100 - 0.5) * 3.4];
}
function arcH(from, to){
  const dx = from[0]-to[0], dy = from[1]-to[1], deg = Math.sqrt(dx*dx+dy*dy);
  return deg > 30 ? 0.06 : deg > 12 ? 0.15 : 0.35;
}
const LOOP = 2400;
function curve(from, to, seed){
  const dx = from[0]-to[0], dy = from[1]-to[1];
  const meters = Math.sqrt(dx*dx+dy*dy) * 111000;
  const peak = meters * arcH(from, to) * 0.5;
  const N = 28, path = [], ts = [];
  const t0 = (seed * 397) % LOOP, span = 900;
  for (let k = 0; k <= N; k++){
    const t = k / N;
    path.push([from[0] + (to[0]-from[0])*t, from[1] + (to[1]-from[1])*t, 4 * peak * t * (1-t)]);
    ts.push(t0 + span * t);
  }
  return { path, ts };
}
function routeData(){
  const idxs = cur === -1 ? SUSTAINED : [cur];
  const nodes = new Map(), arcs = new Map();
  for (const i of idxs){
    const info = PATHS[String(EVENTS[i].id)]; if (!info) continue;
    for (const path of info.paths){
      const pts = path.map(a => ({ asn:a, cc: info.countries[String(a)],
                                   p: asnPos(a, info.countries[String(a)]) })).filter(x => x.p);
      pts.forEach((x, k) => {
        const kind = x.asn === info.leaker ? "leaker" : x.asn === path[path.length-1] ? "origin" : "transit";
        if (!nodes.has(x.asn) || kind !== "transit") nodes.set(x.asn, { ...x, kind });
      });
      for (let k = 0; k < pts.length-1; k++){
        const a = pts[k], b = pts[k+1];
        const key = a.asn+"-"+b.asn;
        if (!arcs.has(key)){
          const c = curve(a.p, b.p, arcs.size + 1);
          arcs.set(key, { from:a.p, to:b.p, leak: a.asn === info.leaker || b.asn === info.leaker,
                          path: c.path, ts: c.ts });
        }
      }
    }
  }
  return { nodes:[...nodes.values()], arcs:[...arcs.values()] };
}

const { DeckGL, GeoJsonLayer, ArcLayer, ScatterplotLayer, TextLayer, MapView, FlyToInterpolator, TripsLayer } = deck;
const HOME = { longitude: 12, latitude: 50, zoom: 3.6, pitch: 45, bearing: -8 };
let viewState = { ...HOME };
let R = routeData();

function layers(){
  const single = cur !== -1;
  const extrude = viewState.pitch > 5;
  return [
    new GeoJsonLayer({
      id: "countries", data: COUNTRIES, pickable: true,
      extruded: extrude, wireframe: false,
      getElevation: f => f.properties.bg ? 0 : 2000 + 3200 * ((value(f.properties.cc) ?? 0)),
      getFillColor: f => f.properties.bg ? [20,31,51] : ramp(value(f.properties.cc)),
      getLineColor: f => f.properties.cc === selCC ? [95,180,255] : [51,73,107],
      lineWidthUnits: "pixels", getLineWidth: f => f.properties.cc === selCC ? 2 : 0.6,
      material: { ambient: 0.55, diffuse: 0.5, shininess: 16 },
      updateTriggers: { getElevation: [cur], getFillColor: [cur], getLineColor: [selCC], getLineWidth: [selCC] },
      transitions: { getElevation: 400, getFillColor: 400 },
      onClick: info => { const p = info.object && info.object.properties;
                         if (p && !p.bg) select(p.cc); }
    }),
    new ArcLayer({
      id: "arcs", data: R.arcs,
      getSourcePosition: d => d.from, getTargetPosition: d => d.to,
      getSourceColor: d => d.leak ? [255,90,90, single ? 120 : 60] : [57,217,138, single ? 100 : 45],
      getTargetColor: d => d.leak ? [255,90,90, single ? 120 : 60] : [57,217,138, single ? 100 : 45],
      widthUnits: "pixels", getWidth: d => single ? 0.9 : 0.5,
      getHeight: d => arcH(d.from, d.to), greatCircle: false
    }),
    new TripsLayer({
      id: "trails", data: R.arcs,
      getPath: d => d.path, getTimestamps: d => d.ts,
      getColor: d => d.leak ? [255,110,110] : [80,235,160],
      widthUnits: "pixels", getWidth: d => single ? 2.2 : 1.4,
      capRounded: true, jointRounded: true,
      trailLength: 420, currentTime: clock % LOOP,
      fadeTrail: true, parameters: { depthTest: false }
    }),
    new ScatterplotLayer({
      id: "pulse", data: R.nodes.filter(n => n.kind === "leaker"),
      getPosition: d => d.p, radiusUnits: "pixels",
      getRadius: 4 + 10 * ((clock % 1400) / 1400),
      getFillColor: [0,0,0,0], stroked: true, lineWidthUnits: "pixels", getLineWidth: 1,
      getLineColor: [255,90,90, Math.round(220 * (1 - (clock % 1400) / 1400))],
      updateTriggers: { getRadius: [Math.floor(clock/30)], getLineColor: [Math.floor(clock/30)] },
      parameters: { depthTest: false }
    }),
    new ScatterplotLayer({
      id: "nodes", data: R.nodes, pickable: true,
      getPosition: d => d.p, radiusUnits: "pixels",
      getRadius: d => d.kind === "leaker" ? 4.5 : 3,
      getFillColor: d => KIND[d.kind], stroked: true,
      getLineColor: [11,18,32], lineWidthUnits: "pixels", getLineWidth: 1,
      parameters: { depthTest: false }
    }),
    new TextLayer({
      id: "labels",
      data: R.nodes.filter(n => single || zoom >= 4.6 || (n.kind === "leaker" && TOP_LEAKERS.has(n.asn))),
      getPosition: d => d.p, getText: d => "AS" + d.asn,
      getSize: 11, sizeUnits: "pixels", getColor: [232,240,250],
      getPixelOffset: [7, -9], getTextAnchor: "start", getAlignmentBaseline: "bottom",
      fontFamily: "ui-monospace, Menlo, monospace", fontWeight: 600,
      outlineWidth: 4, outlineColor: [6,11,20,230],
      fontSettings: { sdf: true }, characterSet: "AS0123456789",
      collisionEnabled: false,
      parameters: { depthTest: false },
      updateTriggers: { data: [cur, zoom >= 4.6] }
    })
  ];
}

const deckgl = new DeckGL({
  container: "map",
  views: new MapView({ repeat: false }),
  initialViewState: viewState,
  controller: { dragRotate: true, touchRotate: true },
  getTooltip: ({ object }) => {
    if (!object) return null;
    if (object.asn) return { text: "AS" + object.asn + " · " + (NAMES[object.cc] || object.cc || "?") + " · " + object.kind };
    const p = object.properties; if (!p) return null;
    if (p.bg) return { text: p.name + " (outside the study area)" };
    const v = value(p.cc);
    return { text: p.name + ": " + (v == null ? "no data" : v.toFixed(1)) };
  },
  onInteractionStateChange: st => { if (st.isDragging || st.isZooming || st.isRotating) setOrbit(false); },
  onViewStateChange: ({ viewState: vs }) => {
    const crossed = (vs.zoom >= 4.6) !== (zoom >= 4.6);
    const tilted = (vs.pitch > 5) !== (viewState.pitch > 5);
    viewState = vs; zoom = vs.zoom;
    if (crossed || tilted) deckgl.setProps({ layers: layers() });
    return vs;
  },
  layers: layers(),
  parameters: { clearColor: [11/255, 18/255, 32/255, 1] }
});

let last = performance.now();
const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
function frame(now){
  const dt = Math.min(64, now - last); last = now;
  if (!still){
    clock += dt;
    if (orbit){
      viewState = { ...viewState, bearing: viewState.bearing + dt * 0.0025 };
      deckgl.setProps({ initialViewState: viewState });
    }
    deckgl.setProps({ layers: layers() });
  }
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
function setOrbit(on){
  orbit = on;
  const b = document.getElementById("orbit");
  b.classList.toggle("on", on); b.textContent = on ? "Pause orbit" : "Orbit";
}
function fly(vs){ deckgl.setProps({ initialViewState: { ...vs, transitionDuration: 900,
  transitionInterpolator: new FlyToInterpolator() } }); }

// ----- panels -----
const sel = document.getElementById("evsel"), list = document.getElementById("evlist");
{ const o = document.createElement("option"); o.value = -1; o.textContent = "Overview · all events at once"; sel.appendChild(o); }
EVENTS.forEach((e,i)=>{ const o = document.createElement("option"); o.value = i;
  o.textContent = `Event ${e.id} · AS${e.leaker} · best ${e.best.toFixed(1)} · ${e.dur}` + (e.brief ? " · brief" : "");
  sel.appendChild(o); });
{ const li = document.createElement("li");
  li.innerHTML = `<span><b>Overview</b></span><span class="d">all events</span><span class="sc">&#9679;</span>`;
  li.addEventListener("click", ()=>setEvent(-1)); list.appendChild(li); }
EVENTS.slice(0, 12).forEach((e,i)=>{ const li = document.createElement("li");
  li.innerHTML = `<span>AS${e.leaker}</span><span class="d">${e.dur}</span><span class="sc">${e.best.toFixed(1)}</span>`;
  li.addEventListener("click", ()=>setEvent(i)); list.appendChild(li); });
document.getElementById("count").textContent =
  `${EVENTS.length} events, ${EVENTS.filter(e=>e.brief).length} below the brief cut-off.`;

function setEvent(i){
  cur = i; sel.value = i;
  [...list.children].forEach((li,k)=>li.classList.toggle("on", k===i+1));
  R = routeData();
  deckgl.setProps({ layers: layers() });
  document.getElementById("evinfo").textContent = i === -1
    ? `Routes of the ${SUSTAINED.length} sustained events. Countries show their worst event.`
    : `Leaker AS${EVENTS[i].leaker} · ${EVENTS[i].dur} · seen by ${EVENTS[i].n_points} observation point(s)`;
  if (selCC) select(selCC);
}
function select(cc){
  selCC = cc;
  deckgl.setProps({ layers: layers() });
  const ei = cur === -1 ? (cc in MAXR ? MAXR[cc][1] : 0) : cur;
  const r = EVENTS[ei].r[cc];
  document.getElementById("cname").textContent = NAMES[cc] || cc;
  const body = document.getElementById("cbody");
  if (!r){ body.innerHTML = "No dependency data for this country in this run."; return; }
  const bar = (l, v) => `<div><div class="lbl"><span>${l}</span><span>${v.toFixed(2)}</span></div>
    <div class="track"><div class="fill" style="width:${Math.round(v*100)}%"></div></div></div>`;
  body.innerHTML = `<div class="big">${r[0].toFixed(1)}</div>` +
    (cur === -1 ? `<div class="note">Worst event here: AS${EVENTS[ei].leaker}, ${EVENTS[ei].dur}</div>` : "") +
    `<div class="bars">` + bar("Spread", r[1]) + bar("Duration part", r[2]) + bar("Dependency", r[3]) + `</div>`;
}
sel.addEventListener("change", ()=>setEvent(+sel.value));
const b3 = document.getElementById("v3d"), b2 = document.getElementById("v2d");
b3.addEventListener("click", ()=>{ b3.classList.add("on"); b2.classList.remove("on");
  fly({ ...viewState, pitch: 45, bearing: -8 }); });
b2.addEventListener("click", ()=>{ b2.classList.add("on"); b3.classList.remove("on");
  fly({ ...viewState, pitch: 0, bearing: 0 }); });
document.getElementById("home").addEventListener("click", ()=>fly(HOME));
document.getElementById("orbit").addEventListener("click", ()=>setOrbit(!orbit));
setEvent(-1);
</script>
</body>
</html>
"""


def main():
    from build_globe import NAMES
    ap = argparse.ArgumentParser()
    ap.add_argument("scored")
    ap.add_argument("--paths", required=True)
    ap.add_argument("--europe", default="map/europe.json")
    ap.add_argument("--world", default="map/world.json")
    ap.add_argument("--lib", default="map/deckgl.min.js")
    ap.add_argument("--out", default="out/deck.html")
    ap.add_argument("--note", default="")
    a = ap.parse_args()

    europe = json.load(open(a.europe))
    world = json.load(open(a.world))
    paths = json.load(open(a.paths))

    def centroid(rings):
        ring = max(rings, key=len)
        return [round(sum(p[1] for p in ring) / len(ring), 2),
                round(sum(p[0] for p in ring) / len(ring), 2)]
    centroids = {cc: centroid(r) for cc, r in europe.items()}
    for name, a2, r in world:
        centroids.setdefault(a2, centroid(r))

    events = []
    for e in read_jsonl(a.scored):
        r = {cc: [x["score"], x["spread"], x["duration_component"], x["dependency"]]
             for cc, x in e["regions"].items()}
        events.append(dict(id=e["id"], leaker=e["leaker"], brief=e.get("brief", False),
                           n_points=e.get("n_points"), dur=hms(e.get("duration_s")),
                           best=max((v[0] for v in r.values()), default=0.0), r=r))
    events.sort(key=lambda e: -e["best"])

    j = lambda x: json.dumps(x, separators=(",", ":"))
    html = (TEMPLATE.replace("__LIB__", open(a.lib).read())
            .replace("__EUROPE__", j(europe)).replace("__WORLD__", j(world))
            .replace("__EVENTS__", j(events)).replace("__PATHS__", j(paths))
            .replace("__NAMES__", j(NAMES)).replace("__CENTROIDS__", j(centroids))
            .replace("__DATANOTE__", a.note))
    with open(a.out, "w") as f:
        f.write(html)
    print(f"wrote {a.out}: {len(events)} events")


if __name__ == "__main__":
    main()
