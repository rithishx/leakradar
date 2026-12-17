"""Build a self-contained map page from scored events.

Usage:
    python map/build_map.py out/scored.jsonl --europe map/europe.json --out out/map.html

Reads the per-region results written by `leakradar score` and produces one HTML
file with everything embedded: no internet, no server, no libraries. Open it in
any browser. Pick an event from the ranked list or the dropdown; each country
is shaded by that event's value; clicking a country shows the three components.

The page never shows a combined number without its parts (spread, duration,
dependency), so the map stays an analysis view, not a black-box grade.
"""
import argparse
import json


def read_jsonl(path):
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip() and not l.startswith("#")]


def hms(sec):
    if sec is None:
        return "open"
    sec = int(round(sec))
    if sec < 60:
        return f"{sec} s"
    if sec < 3600:
        return f"{sec // 60} min {sec % 60:02d} s"
    return f"{sec // 3600} h {sec % 3600 // 60:02d} min"


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>LeakRadar: route leak impact by European country</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root {
    --bg: #0b1220; --panel: #121c30; --line: #24344f; --text: #dbe6f5;
    --dim: #8fa3bf; --accent: #5fb4ff;
  }
  * { box-sizing: border-box; margin: 0; }
  body { background: var(--bg); color: var(--text);
         font: 15px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
  header { padding: 14px 20px 6px; }
  header h1 { font-size: 19px; font-weight: 650; }
  header p { color: var(--dim); font-size: 13px; margin-top: 2px; }
  .wrap { display: flex; flex-wrap: wrap; gap: 14px; padding: 12px 20px 20px; }
  .mapbox { flex: 1 1 560px; background: var(--panel); border: 1px solid var(--line);
            border-radius: 10px; padding: 10px; position: relative; }
  .side { flex: 0 1 330px; display: flex; flex-direction: column; gap: 14px; }
  .card { background: var(--panel); border: 1px solid var(--line);
          border-radius: 10px; padding: 14px 16px; }
  .card h2 { font-size: 13px; font-weight: 600; color: var(--dim);
             text-transform: uppercase; letter-spacing: .06em; margin-bottom: 8px; }
  select { width: 100%; background: #0e1626; color: var(--text); border: 1px solid var(--line);
           border-radius: 6px; padding: 8px; font-size: 14px; }
  svg { width: 100%; height: auto; display: block; }
  path.country { stroke: #33496b; stroke-width: .6; cursor: pointer;
                 transition: fill .3s ease, filter .1s; }
  path.country:hover { filter: brightness(1.35); }
  path.country.sel { stroke: var(--accent); stroke-width: 1.6; }
  .row { display: flex; justify-content: space-between; padding: 3px 0; font-size: 14px; }
  .big { font-size: 30px; font-weight: 700; margin: 2px 0 6px; }
  .brief { color: #f3b35c; font-size: 13px; }
  .note { color: var(--dim); font-size: 12.5px; margin-top: 8px; }
  .legend { display: flex; align-items: center; gap: 8px; margin-top: 10px; font-size: 12px;
            color: var(--dim); }
  .legend .bar { flex: 1; height: 10px; border-radius: 5px;
    background: linear-gradient(90deg, #16263f, #1d4f7a, #2a86b8, #53c5d8, #a8f0d4); }
  .bars div { margin: 6px 0 10px; }
  .bars .lbl { display: flex; justify-content: space-between; font-size: 13px;
               color: var(--dim); margin-bottom: 3px; }
  .bars .track { height: 8px; background: #0e1626; border-radius: 4px; overflow: hidden; }
  .bars .fill { height: 100%; background: var(--accent); border-radius: 4px; }
  .evlist { list-style: none; max-height: 300px; overflow-y: auto; }
  .evlist li { display: flex; justify-content: space-between; gap: 8px; padding: 6px 8px;
               border-radius: 6px; cursor: pointer; font-size: 13.5px; }
  .evlist li:hover { background: #0e1626; }
  .evlist li.on { background: #16263f; outline: 1px solid var(--line); }
  .evlist .sc { color: var(--accent); font-variant-numeric: tabular-nums; font-weight: 600; }
  .evlist .d { color: var(--dim); }
  #tip { position: absolute; pointer-events: none; background: #060b14; color: var(--text);
         border: 1px solid var(--line); border-radius: 6px; padding: 5px 9px;
         font-size: 13px; display: none; }
</style>
</head>
<body>
<header>
  <h1>Route leak impact by European country</h1>
  <p>Shading is the per-country value for the selected event. Click a country for its three parts. __DATANOTE__</p>
</header>
<div class="wrap">
  <div class="mapbox">
    <svg id="map" viewBox="0 0 860 740"></svg>
    <div id="tip"></div>
    <div class="legend"><span>0</span><div class="bar"></div><span>100</span>
      <span style="margin-left:10px">no data: dark</span></div>
  </div>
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
    </div>
    <div class="card" id="detail">
      <h2 id="cname">Pick a country</h2>
      <div id="cbody" class="note">Click a shaded country on the map.</div>
    </div>
    <div class="card">
      <h2>How to read this</h2>
      <div class="note">The value combines three measured parts. Spread is the share of
      observation points that saw the leak. Duration only counts above the brief cut-off.
      Dependency is how much this country's networks rely on the networks whose routes
      leaked. The value is low whenever any part is low. A country with no dependency
      data stays dark.</div>
    </div>
  </div>
</div>
<script>
const EUROPE = __EUROPE__;
const EVENTS = __EVENTS__;   // r[cc] = [score, spread, duration_part, dependency(, ci_lo, ci_hi)]
const LON0=-25, LON1=45, LAT0=34, LAT1=72, W=860, H=740;
function px(lon, lat){ return [(lon-LON0)/(LON1-LON0)*W, (LAT1-lat)/(LAT1-LAT0)*H]; }
function color(v){
  if (v == null) return "#141f33";
  const stops = [[0x16,0x26,0x3f],[0x1d,0x4f,0x7a],[0x2a,0x86,0xb8],[0x53,0xc5,0xd8],[0xa8,0xf0,0xd4]];
  const t = Math.max(0, Math.min(1, v/100)) * (stops.length-1);
  const i = Math.min(stops.length-2, Math.floor(t)), f = t-i;
  const c = stops[i].map((a,k)=>Math.round(a+(stops[i+1][k]-a)*f));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}
const svg = document.getElementById("map"), tip = document.getElementById("tip");
const paths = {};
for (const [cc, rings] of Object.entries(EUROPE)){
  let d = "";
  for (const ring of rings){
    ring.forEach((p,i)=>{ const [x,y]=px(p[0],p[1]); d += (i? "L":"M")+x.toFixed(1)+" "+y.toFixed(1); });
    d += "Z";
  }
  const el = document.createElementNS("http://www.w3.org/2000/svg","path");
  el.setAttribute("d", d); el.setAttribute("class","country"); el.dataset.cc = cc;
  el.addEventListener("click", ()=>select(cc));
  el.addEventListener("mousemove", e=>{
    const r = EVENTS[cur].r[cc];
    tip.style.display="block";
    tip.style.left=(e.offsetX+14)+"px"; tip.style.top=(e.offsetY+8)+"px";
    tip.textContent = cc + (r ? ": " + r[0].toFixed(1) : ": no data");
  });
  el.addEventListener("mouseleave", ()=>tip.style.display="none");
  svg.appendChild(el); paths[cc] = el;
}
const sel = document.getElementById("evsel"), list = document.getElementById("evlist");
EVENTS.forEach((e,i)=>{
  const o = document.createElement("option"); o.value = i;
  o.textContent = `Event ${e.id} · AS${e.leaker} · best ${e.best.toFixed(1)} · ${e.dur}` + (e.brief ? " · brief" : "");
  sel.appendChild(o);
});
EVENTS.slice(0, 12).forEach((e,i)=>{
  const li = document.createElement("li");
  li.innerHTML = `<span>AS${e.leaker}</span><span class="d">${e.dur}</span><span class="sc">${e.best.toFixed(1)}</span>`;
  li.addEventListener("click", ()=>{ setEvent(i); });
  list.appendChild(li);
});
document.getElementById("count").textContent =
  `${EVENTS.length} events in this dataset, ${EVENTS.filter(e=>e.brief).length} below the brief cut-off.`;
let cur = 0, selCC = null;
function setEvent(i){
  cur = i; sel.value = i;
  [...list.children].forEach((li,k)=>li.classList.toggle("on", k===i));
  paint();
}
function paint(){
  const ev = EVENTS[cur];
  for (const [cc, el] of Object.entries(paths)){
    const r = ev.r[cc];
    el.setAttribute("fill", color(r ? r[0] : null));
  }
  document.getElementById("evinfo").textContent =
    `Leaker AS${ev.leaker} · duration ${ev.dur} · seen by ${ev.n_points} observation point(s)` +
    (ev.brief ? " · below the brief cut-off, so duration counts as 0" : "");
  if (selCC) select(selCC);
}
function select(cc){
  if (selCC && paths[selCC]) paths[selCC].classList.remove("sel");
  selCC = cc; paths[cc].classList.add("sel");
  const r = EVENTS[cur].r[cc];
  document.getElementById("cname").textContent = cc;
  const body = document.getElementById("cbody");
  if (!r){ body.innerHTML = "No dependency data for this country in this run."; return; }
  const bar = (label, v) => `<div><div class="lbl"><span>${label}</span><span>${v.toFixed(2)}</span></div>
    <div class="track"><div class="fill" style="width:${Math.round(v*100)}%"></div></div></div>`;
  body.innerHTML =
    `<div class="big">${r[0].toFixed(1)}</div>` +
    (r.length > 4 ? `<div class="note">95% interval [${r[4].toFixed(1)}, ${r[5].toFixed(1)}]</div>` : "") +
    (EVENTS[cur].brief ? `<div class="brief">brief event: shorter than the cut-off</div>` : "") +
    `<div class="bars">` + bar("Spread", r[1]) + bar("Duration part", r[2]) +
    bar("Dependency", r[3]) + `</div>`;
}
sel.addEventListener("change", ()=>{ setEvent(+sel.value); });
setEvent(0);
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scored", help="scored.jsonl from `leakradar score`")
    ap.add_argument("--europe", default="map/europe.json")
    ap.add_argument("--out", default="out/map.html")
    ap.add_argument("--note", default="", help="shown in the header, e.g. 'Synthetic demo data.'")
    a = ap.parse_args()

    europe = json.load(open(a.europe))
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
            .replace("__EUROPE__", json.dumps(europe, separators=(",", ":")))
            .replace("__EVENTS__", json.dumps(events, separators=(",", ":")))
            .replace("__DATANOTE__", a.note))
    with open(a.out, "w") as f:
        f.write(html)
    print(f"wrote {a.out}: {len(events)} events, {len(europe)} countries")


if __name__ == "__main__":
    main()
