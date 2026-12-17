"""Build the TheNet-style topology view: a dense AS graph backdrop with the
leak events drawn on top.

Usage:
    python map/build_topo.py out/scored.jsonl --paths out/paths.json \
        --layout map/topo_layout.json --out out/topo.html

The backdrop is a baked layout of an AS-like graph. For the demo it is a
synthetic 9000-node graph whose degree distribution follows the power law
measured for real AS topologies (Mahadevan et al., SIGCOMM 2007); with real
data, bake the layout of the observed AS adjacencies instead and nothing
else changes.
"""
import argparse
import json

from build_map import hms, read_jsonl

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>LeakRadar topology: leak routes over the AS graph</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root { --bg:#0b1220; --panel:#121c30ee; --line:#24344f; --text:#dbe6f5;
          --dim:#8fa3bf; --accent:#5fb4ff; }
  * { box-sizing:border-box; margin:0; }
  html, body { height:100%; }
  body { background:var(--bg); color:var(--text); overflow:hidden;
         font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif; }
  canvas { position:absolute; inset:0; cursor:grab; }
  header { position:absolute; top:0; left:0; right:0; padding:14px 20px;
           pointer-events:none; z-index:2; }
  header h1 { font-size:19px; font-weight:650; }
  header p { color:var(--dim); font-size:13px; margin-top:2px; }
  header a { color:var(--accent); pointer-events:auto; }
  .side { position:absolute; top:70px; right:14px; width:320px; z-index:2;
          display:flex; flex-direction:column; gap:12px; max-height:calc(100% - 90px);
          overflow-y:auto; }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:10px;
          padding:12px 14px; backdrop-filter:blur(4px); }
  .card h2 { font-size:12.5px; font-weight:600; color:var(--dim);
             text-transform:uppercase; letter-spacing:.06em; margin-bottom:7px; }
  select { width:100%; background:#0e1626; color:var(--text); border:1px solid var(--line);
           border-radius:6px; padding:7px; font-size:13.5px; }
  .evlist { list-style:none; max-height:260px; overflow-y:auto; }
  .evlist li { display:flex; justify-content:space-between; gap:8px; padding:5px 8px;
               border-radius:6px; cursor:pointer; font-size:13.5px; }
  .evlist li:hover { background:#0e1626; }
  .evlist li.on { background:#16263f; outline:1px solid var(--line); }
  .evlist .sc { color:var(--accent); font-weight:600; font-variant-numeric:tabular-nums; }
  .evlist .d { color:var(--dim); }
  .note { color:var(--dim); font-size:12.5px; margin-top:6px; }
</style>
</head>
<body>
<canvas id="c"></canvas>
<header>
  <h1>Leak routes over the AS graph</h1>
  <p>Every dot is an AS. Drag to pan, scroll to zoom. Green hops are the route,
     red hops touch the leaker. <a href="index.html">Globe</a> ·
     <a href="map2d.html">2D map</a>. __DATANOTE__</p>
</header>
<div class="side">
  <div class="card">
    <h2>Most severe events</h2>
    <ul class="evlist" id="evlist"></ul>
  </div>
  <div class="card">
    <h2>All events</h2>
    <select id="evsel"></select>
    <div class="note" id="evinfo"></div>
  </div>
  <div class="card">
    <h2>About this view</h2>
    <div class="note">The grey backdrop is the AS graph: hubs in the middle, small
    networks outside. The demo backdrop is synthetic with an internet-like degree
    distribution; real data replaces it with the observed AS adjacencies. Leak
    routes are pinned onto it, so the same AS always sits at the same spot.</div>
  </div>
</div>
<script>
const TOPO = __TOPO__;
const EVENTS = __EVENTS__;
const PATHS = __PATHS__;
const cv = document.getElementById("c"), ctx = cv.getContext("2d");

// --- backdrop prerender (once) -------------------------------------------
let minX=1e9, minY=1e9, maxX=-1e9, maxY=-1e9;
for (const [x,y] of TOPO.nodes){ minX=Math.min(minX,x); maxX=Math.max(maxX,x);
                                 minY=Math.min(minY,y); maxY=Math.max(maxY,y); }
const PAD = 40, SIZE = 2400;
const S0 = (SIZE - 2*PAD) / Math.max(maxX-minX, maxY-minY);
const px = x => (x-minX)*S0 + PAD, py = y => (y-minY)*S0 + PAD;
const off = document.createElement("canvas"); off.width = off.height = SIZE;
{
  const o = off.getContext("2d");
  o.fillStyle = "#0b1220"; o.fillRect(0,0,SIZE,SIZE);
  o.strokeStyle = "rgba(95,130,175,0.07)"; o.lineWidth = 0.5;
  o.beginPath();
  for (const [a,b] of TOPO.links){
    o.moveTo(px(TOPO.nodes[a][0]), py(TOPO.nodes[a][1]));
    o.lineTo(px(TOPO.nodes[b][0]), py(TOPO.nodes[b][1]));
  }
  o.stroke();
  for (const [x,y,d] of TOPO.nodes){
    const r = 0.7 + Math.sqrt(d)*0.45;
    o.fillStyle = d > 50 ? "rgba(160,190,230,0.75)" :
                  d > 8  ? "rgba(140,165,200,0.5)" : "rgba(120,145,180,0.3)";
    o.beginPath(); o.arc(px(x), py(y), r, 0, 7); o.fill();
  }
}

// --- AS pinning: same AS, same backdrop node every time -------------------
const byDeg = TOPO.nodes.map((n,i)=>[n[2],i]).sort((a,b)=>b[0]-a[0]).map(x=>x[1]);
function hash(a){ a=(a*2654435761)>>>0; a^=a>>>13; return (a*2246822519)>>>0; }
const pinCache = {};
function pin(asn, kind){
  const key = asn;
  if (pinCache[key] !== undefined) return pinCache[key];
  // transit and leaker ASes sit among the hubs, origins and peers further out
  const pool = kind === "transit" || kind === "leaker"
    ? byDeg.slice(0, 300) : byDeg.slice(300, 4000);
  const idx = pool[hash(asn) % pool.length];
  pinCache[key] = idx; return idx;
}

// --- view state ------------------------------------------------------------
let k = 1, tx = 0, ty = 0, cur = -1, dragging = null;
function fit(){
  cv.width = innerWidth; cv.height = innerHeight;
  const s = Math.min(cv.width, cv.height) / SIZE * 1.15;
  k = s; tx = (cv.width - SIZE*s)/2; ty = (cv.height - SIZE*s)/2;
  draw();
}
const sx = X => X*k + tx, sy = Y => Y*k + ty;   // backdrop px -> screen

function eventSegments(ev){
  const info = PATHS[String(ev.id)];
  if (!info) return { segs: [], nodes: new Map() };
  const segs = [], nodes = new Map();
  for (const path of info.paths){
    const idx = path.map((a,i) => {
      const kind = a === info.leaker ? "leaker" : i === path.length-1 ? "origin" : "transit";
      const n = pin(a, kind);
      if (!nodes.has(a) || kind !== "transit") nodes.set(a, { n, kind });
      return n;
    });
    for (let i = 0; i < idx.length-1; i++){
      const leak = path[i] === info.leaker || path[i+1] === info.leaker;
      segs.push([idx[i], idx[i+1], leak]);
    }
  }
  return { segs, nodes };
}
const COL = { leaker:"#ff5a5a", origin:"#53c5d8", transit:"#cfe0f5" };

function draw(){
  ctx.clearRect(0,0,cv.width,cv.height);
  ctx.imageSmoothingEnabled = true;
  ctx.drawImage(off, tx, ty, SIZE*k, SIZE*k);
  const list = cur === -1
    ? EVENTS.filter(e => !e.brief && PATHS[String(e.id)]).slice(0, 60)
    : [EVENTS[cur]];
  const single = list.length === 1;
  for (const ev of list){
    const { segs, nodes } = eventSegments(ev);
    for (const [a,b,leak] of segs){
      const [x1,y1] = TOPO.nodes[a], [x2,y2] = TOPO.nodes[b];
      ctx.strokeStyle = leak ? (single ? "#ff5a5a" : "rgba(255,90,90,0.45)")
                             : (single ? "#39d98a" : "rgba(57,217,138,0.35)");
      ctx.lineWidth = leak ? (single ? 0.5 : 0.3) : (single ? 0.35 : 0.2);
      ctx.shadowColor = leak ? "#ff5a5a" : "#39d98a";
      ctx.shadowBlur = single ? 3 : 1;
      ctx.beginPath();
      const mx = (px(x1)+px(x2))/2 + (py(x1&1?y1:y2)%7-3)*4;   // slight bow
      ctx.moveTo(sx(px(x1)), sy(py(y1)));
      ctx.quadraticCurveTo(sx(mx), sy((py(y1)+py(y2))/2 - 14*k), sx(px(x2)), sy(py(y2)));
      ctx.stroke();
    }
    ctx.shadowBlur = 0;
    for (const [asn, {n, kind}] of nodes){
      const [x,y] = TOPO.nodes[n];
      ctx.fillStyle = COL[kind];
      ctx.beginPath(); ctx.arc(sx(px(x)), sy(py(y)), kind==="leaker"?3:2, 0, 7); ctx.fill();
      if (kind === "leaker"){
        ctx.strokeStyle = "#ff5a5a"; ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.arc(sx(px(x)), sy(py(y)), 8, 0, 7); ctx.stroke();
      }
      if (single || kind === "leaker"){
        const label = "AS" + asn, fx = sx(px(x)) + 8, fy = sy(py(y)) - 8;
        ctx.font = "11px ui-monospace, monospace";
        const w = ctx.measureText(label).width;
        ctx.fillStyle = "rgba(6,11,20,0.9)";
        ctx.fillRect(fx-3, fy-11, w+6, 15);
        ctx.strokeStyle = "#24344f"; ctx.lineWidth = 1;
        ctx.strokeRect(fx-3, fy-11, w+6, 15);
        ctx.fillStyle = COL[kind];
        ctx.fillText(label, fx, fy);
      }
    }
  }
}

// --- interactions ----------------------------------------------------------
cv.addEventListener("mousedown", e => { dragging = [e.clientX, e.clientY]; cv.style.cursor="grabbing"; });
addEventListener("mousemove", e => {
  if (!dragging) return;
  tx += e.clientX - dragging[0]; ty += e.clientY - dragging[1];
  dragging = [e.clientX, e.clientY]; draw();
});
addEventListener("mouseup", () => { dragging = null; cv.style.cursor="grab"; });
cv.addEventListener("wheel", e => {
  e.preventDefault();
  const f = Math.exp(-e.deltaY * 0.0012);
  tx = e.clientX - (e.clientX - tx) * f; ty = e.clientY - (e.clientY - ty) * f;
  k *= f; draw();
}, { passive:false });
addEventListener("resize", fit);

// --- event list ------------------------------------------------------------
const sel = document.getElementById("evsel"), list = document.getElementById("evlist");
{ const o = document.createElement("option"); o.value = -1;
  o.textContent = "Overview · all events at once"; sel.appendChild(o); }
EVENTS.forEach((e,i)=>{
  const o = document.createElement("option"); o.value = i;
  o.textContent = `Event ${e.id} · AS${e.leaker} · best ${e.best.toFixed(1)} · ${e.dur}` + (e.brief ? " · brief" : "");
  sel.appendChild(o);
});
{ const li = document.createElement("li");
  li.innerHTML = `<span><b>Overview</b></span><span class="d">all events</span><span class="sc">&#9679;</span>`;
  li.addEventListener("click", ()=>setEvent(-1)); list.appendChild(li); }
EVENTS.slice(0, 12).forEach((e,i)=>{
  const li = document.createElement("li");
  li.innerHTML = `<span>AS${e.leaker}</span><span class="d">${e.dur}</span><span class="sc">${e.best.toFixed(1)}</span>`;
  li.addEventListener("click", ()=>setEvent(i));
  list.appendChild(li);
});
function setEvent(i){
  cur = i; sel.value = i;
  [...list.children].forEach((li,n)=>li.classList.toggle("on", n===i+1));
  document.getElementById("evinfo").textContent = i === -1
    ? "All sustained events drawn at once. Pick one event for labels on every AS."
    : `Leaker AS${EVENTS[i].leaker} · duration ${EVENTS[i].dur} · seen by ${EVENTS[i].n_points} observation point(s)`;
  draw();
}
sel.addEventListener("change", ()=>setEvent(+sel.value));
fit(); setEvent(-1);
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scored")
    ap.add_argument("--paths", required=True)
    ap.add_argument("--layout", default="map/topo_layout.json")
    ap.add_argument("--out", default="out/topo.html")
    ap.add_argument("--note", default="")
    a = ap.parse_args()

    topo = json.load(open(a.layout))
    paths = json.load(open(a.paths))
    scored = read_jsonl(a.scored)
    events = []
    for e in scored:
        best = max((x["score"] for x in e["regions"].values()), default=0.0)
        events.append(dict(id=e["id"], leaker=e["leaker"], brief=e.get("brief", False),
                           n_points=e.get("n_points"), dur=hms(e.get("duration_s")), best=best))
    events.sort(key=lambda e: -e["best"])

    html = (TEMPLATE
            .replace("__TOPO__", json.dumps(topo, separators=(",", ":")))
            .replace("__EVENTS__", json.dumps(events, separators=(",", ":")))
            .replace("__PATHS__", json.dumps(paths, separators=(",", ":")))
            .replace("__DATANOTE__", a.note))
    with open(a.out, "w") as f:
        f.write(html)
    print(f"wrote {a.out}: {len(events)} events over {len(topo['nodes'])} backdrop ASes")


if __name__ == "__main__":
    main()
