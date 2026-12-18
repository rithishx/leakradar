// Bootstrap and UI. One store, one playback clock, one animation loop, two views.
import { PlaybackClock, FrameLoop } from './clock.js';
import { createStore, loadPrefs, savePrefs, DEFAULT_PREFS } from './state.js';
import { buildRoute, simRoute, routeTiming, neighbourhood, asLabel } from './route.js';
import { haversineKm } from './geo.js';
import { LaserOverlay } from './laser.js';
import { Flow } from './flow.js';
import { View2D } from './map2d.js';

const $ = s => document.querySelector(s);
const params = new URLSearchParams(location.search);
const reducedMQ = matchMedia('(prefers-reduced-motion: reduce)');
let reduced = reducedMQ.matches;

const REGIONS = {
  europe: { lat: 51, lon: 10, zoom: 3.75 }, west: { lat: 48, lon: 1, zoom: 4.6 },
  nordics: { lat: 62, lon: 16, zoom: 4.1 }, east: { lat: 50, lon: 23, zoom: 4.6 },
  south: { lat: 41, lon: 11, zoom: 4.6 }, world: { lat: 28, lon: 10, zoom: 1.4 },
};
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtUTC = s => (s == null ? 'unknown' : new Date(s * 1000).toISOString().slice(11, 19));
const fmtDate = s => new Date(s * 1000).toISOString().slice(0, 10);
const fmtDur = s => {
  if (s == null) return 'unknown';
  if (s < 1) return `${Math.round(s * 1000)} ms`;
  if (s < 60) return `${s.toFixed(1)} s`;
  const t = Math.round(s), m = Math.floor(t / 60), r = t % 60;
  return m < 60 ? `${m} min ${String(r).padStart(2, '0')} s` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min`;
};
const num = (v, d = 1) => (v == null || Number.isNaN(v) ? 'unknown' : Number(v).toFixed(d));

function hasWebGL() {
  try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')); }
  catch { return false; }
}

async function loadData() {
  const get = async u => { const r = await fetch(u); if (!r.ok) throw new Error(`${u}: HTTP ${r.status}`); return r.json(); };
  const [bundle, countries, places] = await Promise.all([get('data/bundle.json'), get('data/countries.geojson'), get('data/places.json')]);
  const asPos = {};
  for (const [asn, a] of Object.entries(bundle.ases)) if (a.pos) asPos[asn] = a.pos;
  const eu = new Set(bundle.meta.europe);
  const cities = [];
  for (const [name, cc, lat, lon, pop] of places) {
    let mz = null;
    if (eu.has(cc)) mz = pop >= 5e6 ? 2.6 : pop >= 1.5e6 ? 3.7 : pop >= 8e5 ? 4.6 : pop >= 4e5 ? 5.3 : pop >= 1.5e5 ? 6.3 : null;
    else mz = pop >= 8e6 ? 2.0 : pop >= 3e6 ? 3.2 : pop >= 1e6 ? 4.8 : null;
    if (mz != null) cities.push({ name, cc, lat, lon, pop, minZoom: mz });
  }
  const bbox = f => {
    let b = [180, 90, -180, -90];
    const walk = c => (typeof c[0] === 'number' ? (b = [Math.min(b[0], c[0]), Math.min(b[1], c[1]), Math.max(b[2], c[0]), Math.max(b[3], c[1])]) : c.forEach(walk));
    walk(f.geometry.coordinates); return b;
  };
  countries.features.forEach(f => { f.bbox = bbox(f); });
  const bgEdges = bundle.edges.filter(([a, b]) => asPos[a] && asPos[b] && haversineKm(asPos[a], asPos[b]) <= 2500);
  return { ...bundle, bgEdges, countries, places, asPos, cities, byId: new Map(bundle.events.map(e => [e.id, e])),
           ccName: Object.fromEntries(countries.features.map(f => [f.properties.cc, f.properties.name])) };
}

function countryAt(data, lat, lon) {
  const inRing = (ring, x, y) => {
    let inside = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [xi, yi] = ring[i], [xj, yj] = ring[j];
      if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  };
  for (const f of data.countries.features) {
    const b = f.bbox; if (lon < b[0] || lon > b[2] || lat < b[1] || lat > b[3]) continue;
    const polys = f.geometry.type === 'Polygon' ? [f.geometry.coordinates] : f.geometry.coordinates;
    for (const p of polys) if (inRing(p[0], lon, lat) && !p.slice(1).some(h => inRing(h, lon, lat))) return f.properties.cc;
  }
  return null;
}

// ============================================================================
async function main() {
  const app = $('#app');
  let data;
  try { data = await loadData(); }
  catch (e) { $('#loading').textContent = `Could not load the event data (${e.message}). Run the app through the local server.`; return; }

  const prefs = loadPrefs(localStorage);
  if (params.get('mode') === '3d' || params.get('mode') === '2d') prefs.mode = params.get('mode');
  const store = createStore({
    // live: open on the overview of every current leak; archive: on the top incident, as before
    selected: data.meta.live ? null : data.events.length ? data.events.find(e => !e.brief)?.id ?? data.events[0].id : null,
    pathIndex: 0, demo: params.has('demo'), repeat: false,
    focus: null, focusDepth: 1, country: null,
    layers: { propagation: true, topology: true, impact: true, observers: true, cities: true, announcements: true },
    filters: { sustained: true, country: '', from: '', to: '' },
  });
  const clock = new PlaybackClock();
  clock.setSpeed(prefs.speed);
  const loop = new FrameLoop();
  const sr = msg => { $('#sr').textContent = msg; };

  if (!hasWebGL()) { renderFallback(data, 'WebGL is not available in this browser, so the maps cannot be drawn.'); $('#loading').hidden = true; return; }

  // ---- views ----------------------------------------------------------------
  const views = {
    '2d': { view: new View2D($('#map2d'), data), laser: new LaserOverlay($('#ov2d')), el: $('#view2d') },
    '3d': { view: null, laser: new LaserOverlay($('#ov3d')), el: $('#view3d') },
  };
  try { await views['2d'].view.init(); }
  catch (e) { renderFallback(data, `The 2D map failed to start (${e.message}).`); return; }
  let route = null, timing = null, rings = [], endedAt = null, impact = null, focusSet = null;
  const flow = new Flow();          // live overview: moving pulses on announcement links and leaks
  let mode = '2d', switching = false, needsDraw = true, disposeTimer = null, drawerWanted = false;
  const dprCap = () => ({ high: 2, balanced: 1.5, low: 1 }[prefs.quality] || Math.min(2, window.devicePixelRatio || 1));

  const drawPrefs = () => ({ ...prefs, ...store.get().layers, labels: prefs.labels && store.get().layers.cities !== undefined ? prefs.labels : prefs.labels });
  const viewPrefs = () => ({ ...prefs, ...store.get().layers });

  async function ensure3D() {
    const v = views['3d'];
    if (v.view && v.view.ready) return v.view;
    if (!v.loading) v.loading = (async () => {
      const { View3D } = await import('./globe3d.js');
      const g = v.view && !v.view.ready ? v.view : new View3D(v.el, data);
      g.init(dprCap());
      if (!v.el.querySelector('.attrib3d')) {
        const a = document.createElement('div'); a.className = 'attrib3d';
        a.innerHTML = 'Natural Earth · RIPE RIS · CAIDA · IIJ IHR · <a href="https://threejs.org" target="_blank" rel="noopener">three.js</a>';
        v.el.appendChild(a);
      }
      g.onInput(() => { if (prefs.drift) { g.drift = false; } });
      g.onPick = (x, y) => { const ll = g.pickLatLon(x, y); if (ll) { const cc = countryAt(data, ll[0], ll[1]); if (cc) store.set({ country: cc }); } };
      g.setRoute(route); g.setImpact(impact); g.setFocus(focusSet); g.setPrefs(viewPrefs()); g.setOverview(overviewItems());
      g.setActivity(activityItems(), store.get().demo || store.get().selected != null);
      v.view = g; v.loading = null; sizeAll();
      return g;
    })();
    return v.loading;
  }

  function sizeAll() {
    for (const k of ['2d', '3d']) {
      const v = views[k], w = v.el.clientWidth, h = v.el.clientHeight;
      if (!w || !h) continue;
      v.laser.resize(w, h, dprCap());
      v.view && v.view.resize();
    }
    needsDraw = true;
  }
  addEventListener('resize', sizeAll);

  // ---- clock events ----------------------------------------------------------
  clock.on(ev => {
    if (ev.type === 'arrive') {
      rings.push({ hop: ev.hop, t0: performance.now() });
      const h = route && route.hops[ev.hop + 1];
      if (h) sr(`Announcement reached AS${h.asn}${h.name ? ' ' + h.name : ''}.`);
    }
    if (ev.type === 'ended') endedAt = performance.now();
    if (ev.type === 'seek' || ev.type === 'restart' || ev.type === 'loop') { endedAt = null; if (ev.type !== 'loop') rings = []; }
    needsDraw = true;
    syncPlayButtons();
  });

  // ---- per-frame drawing -------------------------------------------------------
  function drawView(k, now, dt) {
    const v = views[k];
    if (!v.view || (k === '3d' && !v.view.ready)) return;
    if (k === '3d') {
      v.view.update(now, dt);
      if (v.view.moved || v.view.drift || needsDraw || clock.playing || rings.length) v.view.render();
    }
    const active = clock.playing || rings.length || needsDraw || v.view.moved || (endedAt && now - endedAt < 1800) || switching || flow.alive;
    if (!active) return;
    const lay = store.get().layers;
    const fr = v.view.frame(lay.cities ? data.cities : []);
    if (!lay.propagation) { fr.segs = []; fr.nodes = []; }
    if (lay.observers) for (const n of fr.nodes) if (n.role === 'peer' && n.sub && !route.simulation) n.sub += ' · observer';
    const withdraw = route && route.withdrawn && !clock.loop && endedAt && !reduced ? Math.min(1, (now - endedAt) / 1600) * 0.9 : 0;
    fr.flow = flow.alive && v.view.flowPts ? flow.screen(now, (l, i, us) => v.view.flowPts(l, i, us)) : null;
    v.laser.draw({ ...fr, prog: clock.state, reduced, withdraw,
                   arrivals: rings.map(r => ({ hop: r.hop, age: now - r.t0 })), prefs: drawPrefs(), mode: k });
    if (k === '2d') v.view.moved = false;
  }
  const frameFn = k => (now, dt) => drawView(k, now, dt);
  loop.add('2d', frameFn('2d'));

  let last = performance.now(), uiAcc = 0;
  function raf(now) {
    const dt = Math.min(64, now - last); last = now;
    if (!document.hidden) {
      if (!reduced) clock.tick(dt);
      rings = rings.filter(r => now - r.t0 < 950);
      if (!reduced) flow.tick(now, dt); else if (flow.alive) flow.pulses = [];
      loop.tick(now, dt);
      needsDraw = false;
      uiAcc += dt; if (uiAcc > 66) { uiAcc = 0; syncTimeline(); }
    }
    requestAnimationFrame(raf);
  }

  // ---- selection ----------------------------------------------------------------
  function overviewImpact() {
    const out = {};
    for (const e of filteredEvents()) for (const [cc, r] of Object.entries(e.regions)) if (out[cc] == null || r[0] > out[cc]) out[cc] = r[0];
    return out;
  }
  function applyImpact() {
    const s = store.get();
    impact = s.demo ? null : (s.selected != null ? Object.fromEntries(Object.entries(data.byId.get(s.selected).regions).map(([cc, r]) => [cc, r[0]])) : overviewImpact());
    for (const k of ['2d', '3d']) views[k].view && views[k].view.ready !== false && views[k].view.setImpact(impact);
  }
  // overview: with no incident selected, both views draw every filtered leak's suspect hop
  function overviewItems() {
    const s = store.get();
    if (s.demo || s.selected != null) return null;
    const out = [], now = data.meta.live ? data.meta.live.stream_now : null;
    for (const e of filteredEvents()) {
      const p = e.paths.find(q => q.suspect_edge && data.asPos[q.suspect_edge[0]] && data.asPos[q.suspect_edge[1]]);
      if (p) {
        const a = data.asPos[p.suspect_edge[0]], b = data.asPos[p.suspect_edge[1]];
        out.push({ id: e.id, key: e.id, a, b, s: e.best || 0, km: haversineKm(a, b),
                   fresh: now != null && e.start != null && e.start >= now - FRESH_S });
      }
    }
    return out;
  }
  function applyOverview() {
    const items = overviewItems();
    for (const k of ['2d', '3d']) views[k].view && views[k].view.setOverview && views[k].view.setOverview(items);
    flow.set('l', items);
    applyActivity();
  }
  // live announcements: the busiest links in the feed, behind the leaks (live bundles only)
  const FRESH_S = 120;
  function activityItems() {
    const A = data.activity;
    if (!A || !A.links || !A.links.length) return null;
    // w: 0 = least busy link shown, 1 = busiest (log scale, the counts span several decades)
    const hi = Math.log1p(A.links[0][2]), lo = Math.log1p(A.links[A.links.length - 1][2]), span = hi - lo || 1;
    return A.links.filter(l => data.asPos[l[0]] && data.asPos[l[1]])
      .map(l => ({ a: data.asPos[l[0]], b: data.asPos[l[1]], w: Math.max(0, Math.min(1, (Math.log1p(l[2]) - lo) / span)),
                   key: `${l[0]}-${l[1]}`, perMin: l[3], share: l.length > 5 ? l[5] : null,
                   km: haversineKm(data.asPos[l[0]], data.asPos[l[1]]) }));
  }
  function applyActivity() {
    const s = store.get(), items = activityItems(), dim = s.demo || s.selected != null;
    for (const k of ['2d', '3d']) views[k].view && views[k].view.setActivity && views[k].view.setActivity(items, dim);
    flow.set('a', items);
    flow.dim = dim;                                  // a route is shown: no new pulses, old ones fade
    flow.enable('a', s.layers.announcements !== false);
    needsDraw = true;
  }
  function applySelection({ fit = true } = {}) {
    const s = store.get();
    const ev = s.selected != null ? data.byId.get(s.selected) : null;
    route = s.demo ? simRoute() : ev ? buildRoute(ev, Math.min(s.pathIndex, ev.paths.length - 1), data.ases) : null;
    timing = route ? routeTiming(route, s.demo ? { cycleMs: 4000 } : {}) : null;
    const key = route ? route.key : null;
    const changed = key !== clock.key;
    clock.setRoute(key, timing, { loop: s.demo || s.repeat });
    if (changed) {
      rings = []; endedAt = null;
      if (reduced) { clock.seek(timing ? timing.total : 0); clock.pause(); } else clock.play();
    }
    for (const k of ['2d', '3d']) views[k].view && views[k].view.setRoute(route);
    applyImpact(); applyOverview();
    $('#simBadge').hidden = !s.demo;
    $('#demoBtn').setAttribute('aria-pressed', String(s.demo));
    app.classList.toggle('demo', s.demo);
    renderDrawer(); renderTicks(); renderIncidentList();
    if (fit && route && changed) views[mode].view.fitRoute(route, reduced);
    if (route) sr(s.demo ? 'Simulation route selected.' : `Incident ${ev.id} selected, leaker AS${ev.leaker}.`);
    needsDraw = true;
  }

  store.subscribe((s, p) => {
    if (s.selected !== p.selected || s.demo !== p.demo) drawerWanted = !s.demo;
    if (s.selected !== p.selected || s.pathIndex !== p.pathIndex || s.demo !== p.demo) applySelection();
    if (s.repeat !== p.repeat) { clock.loop = s.demo || s.repeat; $('#tRepeat').setAttribute('aria-pressed', String(s.repeat)); }
    if (s.focus !== p.focus || s.focusDepth !== p.focusDepth) applyFocus();
    if (s.layers !== p.layers) { for (const k of ['2d', '3d']) views[k].view && views[k].view.setPrefs(viewPrefs()); flow.enable('a', s.layers.announcements !== false); renderLayers(); }
    if (s.filters !== p.filters) { renderIncidentList(); if (s.selected == null) { applyImpact(); applyOverview(); renderTicks(); } }
    if (s.country !== p.country) renderCountry();
    needsDraw = true;
  });

  // ---- focus (ASN neighbourhood) --------------------------------------------------
  function applyFocus() {
    const s = store.get();
    focusSet = s.focus != null ? neighbourhood(data.edges, s.focus, s.focusDepth) : null;
    for (const k of ['2d', '3d']) views[k].view && views[k].view.ready !== false && views[k].view.setFocus(focusSet);
    renderFocus();
  }
  function renderFocus() {
    const s = store.get(), el = $('#focusCard');
    if (s.focus == null) { el.hidden = true; return; }
    const a = data.ases[String(s.focus)] || {};
    const involved = data.events.filter(e => e.leaker === s.focus || e.paths.some(p => p.ann.includes(s.focus)));
    const n = focusSet ? focusSet.size - 1 : 0;
    el.hidden = false; $('#incidents').hidden = true; $('#incBtn').setAttribute('aria-expanded', 'false');
    el.innerHTML = `
      <div class="pop-head"><strong class="mono">AS${s.focus}</strong><button class="x" id="focusClose" aria-label="Clear ASN focus">✕</button></div>
      <div>${esc(asLabel(a) || 'No registry name')}</div>
      <div class="note">${a.loc === 'city' ? `${esc(a.city || '')}${a.cc ? ` · registered in ${esc(a.country || a.cc)}` : ''} · home city from PeeringDB, location approximate`
        : a.cc ? `${esc(a.country || a.cc)} · registration country, location approximate` : 'No registration country: not placed on the map'}</div>
      <div class="actions" role="group" aria-label="Neighbourhood depth">
        ${[1, 2, 3].map(d => `<button class="btn" data-depth="${d}" aria-pressed="${s.focusDepth === d}">${d} hop${d > 1 ? 's' : ''}</button>`).join('')}
      </div>
      <div class="note" style="margin-top:6px">${n} observed neighbour${n === 1 ? '' : 's'} within ${s.focusDepth} hop${s.focusDepth > 1 ? 's' : ''} (adjacencies seen in this dataset's leaked paths).</div>
      <h3 style="margin-top:10px;font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.08em">Incidents involving AS${s.focus} (${involved.length})</h3>
      <ol class="inc-list" style="max-height:200px">${involved.slice(0, 30).map(e => incRow(e)).join('')}</ol>`;
    $('#focusClose').onclick = () => store.set({ focus: null });
    el.querySelectorAll('[data-depth]').forEach(b => { b.onclick = () => store.set({ focusDepth: +b.dataset.depth }); });
    el.querySelectorAll('[data-ev]').forEach(b => { b.onclick = () => store.set({ selected: +b.dataset.ev, pathIndex: 0, demo: false }); });
  }
  function focusAsn(asn) {
    store.set({ focus: asn, focusDepth: store.get().focusDepth || 1 });
    const p = data.asPos[asn];
    if (p) views[mode].view.setView({ lat: p[0], lon: p[1], zoom: Math.max(views[mode].view.getView().zoom, 4.6) }, reduced ? 0 : 700);
  }

  // ---- incidents ------------------------------------------------------------------
  function filteredEvents() {
    const f = store.get().filters;
    const day = data.meta.session_start ? Math.floor(data.meta.session_start / 86400) * 86400 : 0;
    const tsec = t => { if (!t) return null; const [h, m, s] = t.split(':').map(Number); return day + h * 3600 + m * 60 + (s || 0); };
    const from = tsec(f.from), to = tsec(f.to);
    return data.events.filter(e => (!f.sustained || !e.brief) && (!f.country || (e.regions[f.country] && e.regions[f.country][0] > 0))
      && (from == null || e.start >= from) && (to == null || e.start <= to));
  }
  function incRow(e) {
    const a = data.ases[String(e.leaker)] || {};
    const cur = store.get().selected === e.id && !store.get().demo;
    return `<li><button data-ev="${e.id}" aria-current="${cur}"><span class="t">#${e.id} · AS${e.leaker} ${esc(asLabel(a) || '')}</span>
      <span class="s">${num(e.best)}</span><span class="m">${fmtUTC(e.start)} UTC · ${fmtDur(e.duration_s)} · ${e.n_points} obs. points${e.brief ? ' · brief' : ''}</span></button></li>`;
  }
  function renderIncidentList() {
    const evs = filteredEvents();
    $('#incCount').textContent = String(evs.length);
    $('#incList').innerHTML = evs.slice(0, 200).map(incRow).join('') || '<li class="note">No incidents match these filters.</li>';
    $('#incList').querySelectorAll('[data-ev]').forEach(b => { b.onclick = () => store.set({ selected: +b.dataset.ev, pathIndex: 0, demo: false }); });
  }
  const fc = $('#fCountry');
  [...new Set(data.events.flatMap(e => Object.keys(e.regions)))].sort().forEach(cc => {
    const o = document.createElement('option'); o.value = cc; o.textContent = `${data.ccName[cc] || cc}`; fc.appendChild(o);
  });
  const setFilter = patch => store.set({ filters: { ...store.get().filters, ...patch } });
  $('#fSustained').onchange = e => setFilter({ sustained: e.target.checked });
  fc.onchange = e => setFilter({ country: e.target.value });
  if (data.meta.session_start) {
    $('#fFrom').min = $('#fTo').min = fmtUTC(data.meta.session_start); $('#fFrom').max = $('#fTo').max = fmtUTC(data.meta.session_end);
  }
  $('#fFrom').onchange = e => setFilter({ from: e.target.value });
  $('#fTo').onchange = e => setFilter({ to: e.target.value });
  const togglePop = (btn, el) => {
    const open = el.hidden; el.hidden = !open; btn.setAttribute('aria-expanded', String(open));
    if (open) { const first = el.querySelector('button, input, select'); first && first.focus(); }
  };
  $('#incBtn').onclick = () => { $('#focusCard').hidden = true; togglePop($('#incBtn'), $('#incidents')); };
  document.querySelectorAll('[data-close]').forEach(b => { b.onclick = () => { $('#' + b.dataset.close).hidden = true; }; });

  // ---- drawer -------------------------------------------------------------------------
  function renderDrawer() {
    const s = store.get(), el = $('#drawer');
    if (!route || !drawerWanted) { el.hidden = true; return; }
    if (route.simulation) {
      el.hidden = false;
      el.innerHTML = `<div class="pop-head"><h2 id="drawerTitle">Simulation route</h2><button class="x" id="dClose" aria-label="Close details">✕</button></div>
        <p class="warn">SIMULATION · visual test only. These ASNs (64512–64515) are private-use numbers and none of this is measured data.</p>
        <section><h3>Announcement order</h3>${pathChips(route)}</section>
        <section><p class="note">Dublin → London → Frankfurt are announcements (blue). Frankfurt → Warsaw is a simulated suspect export (rose). Timing loops on purpose in demo mode.</p></section>
        <div class="actions"><button class="btn" id="dReplay">Replay</button><button class="btn" id="dFit">Fit</button><button class="btn" id="dExit">Leave demo</button></div>`;
      $('#dClose').onclick = () => { drawerWanted = false; el.hidden = true; };
      $('#dReplay').onclick = () => { clock.restart(); clock.play(); };
      $('#dFit').onclick = () => views[mode].view.fitRoute(route, reduced);
      $('#dExit').onclick = () => store.set({ demo: false });
      return;
    }
    const e = data.byId.get(s.selected), p = e.paths[route.pathIndex], M = data.meta;
    const leaker = data.ases[String(e.leaker)] || {};
    const regions = Object.entries(e.regions).sort((a, b) => b[1][0] - a[1][0]);
    const origins = e.origins.map(o => `AS${o}${data.ases[o] ? ' ' + esc(asLabel(data.ases[o]) || '') : ''}`).join(', ');
    const hege = e.origins.flatMap(o => Object.entries(data.hegemony[String(o)] || {}).map(([cc, h]) => [o, cc, h]))
      .sort((a, b) => b[2] - a[2]).slice(0, 6);
    const sus = p.suspect_edge;
    el.hidden = false;
    el.innerHTML = `
      <div class="pop-head"><div><h2 id="drawerTitle">Incident #${e.id} · suspected route leak</h2>
        <div class="sub">Leaker <span class="mono">AS${e.leaker}</span> ${esc(asLabel(leaker) || '')}${leaker.cc ? ' · ' + esc(leaker.cc) : ''}</div></div>
        <button class="x" id="dClose" aria-label="Close details">✕</button></div>
      ${e.paths.length > 1 ? `<label class="note">Example path <select id="dPath" class="btn">${e.paths.map((_, i) => `<option value="${i}" ${i === route.pathIndex ? 'selected' : ''}>${i + 1} of ${e.paths.length}</option>`).join('')}</select></label>` : ''}
      <section><h3>Announcement order (origin → observing peer)</h3>${pathChips(route)}
        ${route.hops.some(h => !h.pos) ? `<p class="note" style="margin-top:6px">Dashed hops have no registration location. They stay in the path but are not drawn, and their links are shown as unknown.</p>` : ''}
        ${p.loop_asns.length ? `<p class="warn" style="margin-top:6px">This path repeats ${p.loop_asns.map(a => 'AS' + a).join(', ')}; links touching it are marked unknown.</p>` : ''}</section>
      <section><h3>Raw AS_PATH as observed (peer first)</h3><div class="raw" id="dRaw">${p.raw.join(' ')}</div>
        ${p.prepend_removed ? '<p class="note">Prepends were compressed by the pipeline.</p>' : ''}</section>
      <section><h3>Suspected export evidence</h3>
        ${sus ? `<p>Valley-free violation at <span class="mono">AS${sus[0]} → AS${sus[1]}</span>${p.leak_type ? `, RFC 7908 type ${p.leak_type}` : ''}. Source: pipeline <span class="mono">detect.valley_free</span> with CAIDA relationships.</p>`
              : `<p>The pipeline flags AS${e.leaker} as the leaker, but the exact edge touches an unlocated or repeated hop, so no edge is highlighted.</p>`}
        ${p.unknown_links ? `<p class="note">${p.unknown_links} link(s) on this path have no CAIDA relationship.</p>` : ''}</section>
      <section><h3>Observation</h3><dl>
        <dt>Start (UTC)</dt><dd class="mono">${fmtDate(e.start)} ${fmtUTC(e.start)}</dd>
        <dt>End (UTC)</dt><dd class="mono">${e.end ? fmtUTC(e.end) : 'still open'}</dd>
        <dt>Duration</dt><dd>${fmtDur(e.duration_s)}${e.brief ? ' · below cut-off' : ''}</dd>
        <dt>Observation points</dt><dd>${e.n_points} of ${M.total_points ?? 'unknown'}</dd>
        <dt>Collectors</dt><dd>${e.n_collectors} <span class="note">${esc(e.collectors.map(c => c.split('.')[0]).join(', '))}</span></dd>
        <dt>Affected prefixes</dt><dd>${e.n_prefixes} <span class="pill unknown" title="${esc(M.notes.prefixes)}">list not stored</span></dd>
        <dt>Origins</dt><dd>${origins || 'unknown'}</dd>
        <dt>Leak types</dt><dd>${e.leak_types.length ? e.leak_types.map(t => 'type ' + t).join(', ') : 'unknown'}</dd>
      </dl></section>
      <section><h3>Regional measurements (top countries)</h3>
        <table class="rank"><thead><tr><th>Country</th><th class="n">Score</th><th class="n">95% CI</th><th class="n">Dep.</th></tr></thead><tbody>
        ${regions.slice(0, 8).map(([cc, r]) => `<tr class="click" data-cc="${cc}"><td>${esc(data.ccName[cc] || cc)}</td><td class="n">${num(r[0])}</td>
          <td class="n">${r[1] == null ? 'unknown' : `${num(r[1])}–${num(r[2])}`}</td><td class="n">${num(r[5], 2)}</td></tr>`).join('')}
        </tbody></table>
        <p class="note">Score = 100 × weighted geometric mean of spread, duration part and regional dependency (pipeline <span class="mono">severity.py</span>). The pipeline defines no severity bands.</p></section>
      <section><h3>AS Hegemony of origins (IIJ IHR)</h3>
        ${hege.length ? `<table class="rank"><tbody>${hege.map(([o, cc, h]) => `<tr><td class="mono">AS${o}</td><td>${esc(data.ccName[cc] || cc)}</td><td class="n">${h.toFixed(3)}</td></tr>`).join('')}</tbody></table>`
                      : '<p class="note">No hegemony values for these origins in the loaded table.</p>'}</section>
      <section><h3>Validation</h3><dl>
        <dt>ASPA path</dt><dd><span class="pill unknown" title="${esc(M.notes.aspa)}">unknown</span></dd>
        <dt>RPKI origin</dt><dd><span class="pill unknown" title="${esc(M.notes.rpki)}">unknown</span></dd>
        <dt>Detection confidence</dt><dd><span class="pill unknown" title="The pipeline does not model detection confidence. Score intervals above are bootstrap CIs.">not modelled</span></dd>
      </dl></section>
      <section><p class="note">Source: ${esc(M.source)} · <span class="mono">${esc(M.events_file)}</span>. ${esc(M.notes.arcs)} ${esc(M.notes.locations)} ${esc(M.notes.timing)}</p></section>
      <div class="actions"><button class="btn" id="dReplay">Replay</button><button class="btn" id="dFit">Fit</button>
        <button class="btn" id="dCopy">Copy path</button><button class="btn" id="dFull" aria-expanded="false">Full details</button></div>
      <pre id="dJson" class="raw" hidden style="white-space:pre-wrap;margin-top:8px;max-height:260px;overflow:auto"></pre>`;
    $('#dClose').onclick = () => { drawerWanted = false; el.hidden = true; store.set({ selected: null, pathIndex: 0 }); if (mode === '3d') views['3d'].view.resetEurope(reduced); };
    $('#dReplay').onclick = () => { clock.restart(); clock.play(); };
    $('#dFit').onclick = () => views[mode].view.fitRoute(route, reduced);
    $('#dCopy').onclick = async () => {
      try { await navigator.clipboard.writeText(p.raw.join(' ')); $('#dCopy').textContent = 'Copied'; }
      catch { const r = document.createRange(); r.selectNodeContents($('#dRaw')); getSelection().removeAllRanges(); getSelection().addRange(r); $('#dCopy').textContent = 'Selected, press ⌘C'; }
    };
    $('#dFull').onclick = () => {
      const pre = $('#dJson'), open = pre.hidden; pre.hidden = !open; $('#dFull').setAttribute('aria-expanded', String(open));
      if (open) pre.textContent = JSON.stringify({ ...e, point_spans: `${e.point_spans.length} spans` }, null, 1);
    };
    const dp = $('#dPath'); if (dp) dp.onchange = () => store.set({ pathIndex: +dp.value });
    el.querySelectorAll('tr[data-cc]').forEach(tr => { tr.onclick = () => store.set({ country: tr.dataset.cc }); });
  }
  function pathChips(r) {
    return `<div class="path">${r.hops.map((h, i) => {
      const seg = r.segs[i];
      const susNode = r.suspectEdge && r.suspectEdge.includes(h.asn);
      const chip = `<span class="as ${h.pos ? '' : 'unl'} ${susNode ? 'sus' : ''}" title="${esc(h.name || '')}${h.cc ? ' · ' + h.cc : ''}">AS${h.asn}</span>`;
      const arr = seg ? `<span class="arr ${seg.kind === 'suspect' ? 'sus' : ''}" title="${seg.kind}${seg.why ? ': ' + esc(seg.why) : ''}">${seg.kind === 'unknown' ? '⇢?' : '→'}</span>` : '';
      return chip + arr;
    }).join('')}</div>`;
  }

  // ---- country panel ------------------------------------------------------------------
  function renderCountry() {
    const s = store.get(), el = $('#countryPanel');
    if (!s.country) { el.hidden = true; return; }
    const cc = s.country, name = data.ccName[cc] || cc;
    const ranked = filteredEvents().filter(e => e.regions[cc]).sort((a, b) => b.regions[cc][0] - a.regions[cc][0]).slice(0, 12);
    const cur = s.selected != null && !s.demo ? data.byId.get(s.selected) : null;
    const r = cur && cur.regions[cc];
    const nets = new Map();
    for (const e of (cur ? [cur] : ranked)) for (const p of e.paths) for (const a of p.ann)
      if ((data.ases[String(a)] || {}).cc === cc) nets.set(a, (nets.get(a) || 0) + 1);
    el.hidden = false;
    el.innerHTML = `<div class="pop-head"><strong>${esc(name)}</strong><button class="x" id="cClose" aria-label="Close country panel">✕</button></div>
      ${cur ? (r ? `<dl style="display:grid;grid-template-columns:auto 1fr;gap:3px 12px;font-size:12.8px">
          <dt class="note">Score #${cur.id}</dt><dd class="mono" style="text-align:right">${num(r[0])}${r[1] != null ? ` (${num(r[1])}–${num(r[2])})` : ''}</dd>
          <dt class="note">Spread</dt><dd class="mono" style="text-align:right">${num(r[3], 3)}</dd>
          <dt class="note">Duration part</dt><dd class="mono" style="text-align:right">${num(r[4], 2)}</dd>
          <dt class="note">Dependency</dt><dd class="mono" style="text-align:right">${num(r[5], 3)}</dd></dl>`
        : `<p class="note">No measurement for ${esc(name)} in incident #${cur.id} (not the same as zero: the country is outside the dependency table).</p>`) : ''}
      <h3 style="margin:10px 0 4px;font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.08em">Incident ranking for ${esc(name)}</h3>
      ${ranked.length ? `<table class="rank"><tbody>${ranked.map((e, i) => `<tr class="click" data-ev="${e.id}"><td class="n">${i + 1}</td><td>#${e.id} AS${e.leaker}</td><td class="n">${num(e.regions[cc][0])}</td></tr>`).join('')}</tbody></table>`
                      : '<p class="note">No incidents with a measurement here under the current filters.</p>'}
      <h3 style="margin:10px 0 4px;font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.08em">Affected networks registered here</h3>
      ${nets.size ? `<div class="path">${[...nets].sort((a, b) => b[1] - a[1]).slice(0, 18).map(([a]) => `<button class="as btn" data-asn="${a}">AS${a}</button>`).join('')}</div>`
                  : '<p class="note">None on these paths.</p>'}`;
    $('#cClose').onclick = () => store.set({ country: null });
    el.querySelectorAll('tr[data-ev]').forEach(t => { t.onclick = () => store.set({ selected: +t.dataset.ev, pathIndex: 0, demo: false }); });
    el.querySelectorAll('[data-asn]').forEach(b => { b.onclick = () => focusAsn(+b.dataset.asn); });
  }
  views['2d'].view.onCountry = cc => store.set({ country: cc });
  views['2d'].view.onEvent = id => store.set({ selected: id, pathIndex: 0, demo: false });
  views['2d'].view.onAsn = asn => focusAsn(asn);

  // ---- search -------------------------------------------------------------------------
  const index = [];
  for (const [asn, a] of Object.entries(data.ases))
    index.push({ type: 'asn', key: `as${asn} ${(a.org || '')} ${(a.as_name || '')}`.toLowerCase(), label: `AS${asn}`, sub: asLabel(a) || a.cc || '', asn: +asn });
  for (const f of data.countries.features) if (f.properties.eu)
    index.push({ type: 'country', key: `${f.properties.name} ${f.properties.cc}`.toLowerCase(), label: f.properties.name, sub: f.properties.cc, cc: f.properties.cc });
  for (const e of data.events)
    index.push({ type: 'incident', key: `#${e.id} incident ${e.id}`, label: `Incident #${e.id}`, sub: `AS${e.leaker} · ${num(e.best)}`, id: e.id });
  const sIn = $('#search'), sOut = $('#results');
  let hits = [], hi = -1;
  function runSearch() {
    const q = sIn.value.trim().toLowerCase();
    if (!q) { sOut.hidden = true; sIn.setAttribute('aria-expanded', 'false'); return; }
    const looksPrefix = /^[0-9a-f:.]+\/\d+$|^\d+\.\d+\.\d+/.test(q);
    const qq = q.replace(/^as\s*/, 'as');
    hits = index.filter(x => x.key.includes(qq) || (x.type === 'asn' && x.key.startsWith('as' + qq))).slice(0, 8);
    hi = hits.length ? 0 : -1;
    sOut.innerHTML = (looksPrefix ? `<li class="note" role="presentation">Prefix search is unavailable: the event builder stores prefix counts, not prefixes.</li>` : '')
      + hits.map((h, i) => `<li role="option" id="r${i}" aria-selected="${i === hi}" data-i="${i}"><span>${esc(h.label)}</span><span class="k">${esc(h.type)} · ${esc(h.sub)}</span></li>`).join('')
      + (!hits.length && !looksPrefix ? '<li class="note" role="presentation">No match in this dataset.</li>' : '');
    sOut.hidden = false; sIn.setAttribute('aria-expanded', 'true');
    sOut.querySelectorAll('[data-i]').forEach(li => { li.onmousedown = ev => { ev.preventDefault(); pick(+li.dataset.i); }; });
  }
  function pick(i) {
    const h = hits[i]; if (!h) return;
    sOut.hidden = true; sIn.setAttribute('aria-expanded', 'false'); sIn.value = h.label;
    if (h.type === 'asn') focusAsn(h.asn);
    else if (h.type === 'country') { store.set({ country: h.cc }); const f = data.countries.features.find(x => x.properties.cc === h.cc);
      if (f) views[mode].view.setView({ lat: (f.bbox[1] + f.bbox[3]) / 2, lon: (f.bbox[0] + f.bbox[2]) / 2, zoom: 5 }, reduced ? 0 : 700); }
    else store.set({ selected: h.id, pathIndex: 0, demo: false });
  }
  sIn.addEventListener('input', runSearch);
  sIn.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault(); if (!hits.length) return;
      hi = (hi + (e.key === 'ArrowDown' ? 1 : -1) + hits.length) % hits.length;
      sOut.querySelectorAll('[data-i]').forEach(li => li.setAttribute('aria-selected', String(+li.dataset.i === hi)));
      sIn.setAttribute('aria-activedescendant', 'r' + hi);
    } else if (e.key === 'Enter') { e.preventDefault(); pick(hi); }
    else if (e.key === 'Escape') { sOut.hidden = true; sIn.blur(); }
  });
  sIn.addEventListener('blur', () => setTimeout(() => { sOut.hidden = true; sIn.setAttribute('aria-expanded', 'false'); }, 120));

  // ---- timeline -------------------------------------------------------------------------
  let scrubbing = false;
  const scrub = $('#tScrub');
  scrub.addEventListener('input', () => { scrubbing = true; if (timing) { clock.seek(scrub.value / 1000 * timing.total); needsDraw = true; } });
  scrub.addEventListener('change', () => { scrubbing = false; });
  $('#tPlay').onclick = $('#pauseBtn').onclick = () => { clock.toggle(); needsDraw = true; };
  $('#tRestart').onclick = () => { clock.restart(); if (!reduced) clock.play(); };
  $('#tBack').onclick = () => clock.stepHop(-1);
  $('#tFwd').onclick = () => clock.stepHop(1);
  $('#tSpeed').value = String(prefs.speed);
  $('#tSpeed').onchange = e => { clock.setSpeed(+e.target.value); prefs.speed = +e.target.value; savePrefs(localStorage, prefs); };
  $('#tRepeat').onclick = () => store.set({ repeat: !store.get().repeat });
  function syncPlayButtons() {
    const t = clock.playing ? '❚❚' : '▶', l = clock.playing ? 'Pause' : 'Play';
    for (const id of ['#tPlay', '#pauseBtn']) { $(id).textContent = t; $(id).setAttribute('aria-label', l + ' animation'); }
  }
  function renderTicks() {
    $('#tTicks').innerHTML = timing ? timing.segs.map(s => `<i style="left:${(s.end / timing.total * 100).toFixed(1)}%"></i>`).join('') : '';
    const s = store.get();
    if (s.demo) $('#tObs').textContent = 'Simulation · illustrative timing, loops in demo mode';
    else if (route) {
      const e = data.byId.get(s.selected);
      $('#tObs').textContent = `Observed ${fmtUTC(e.start)}–${e.end ? fmtUTC(e.end) : 'open'} UTC · ${fmtDur(e.duration_s)} · replay timing illustrative`;
    } else {
      const n = (overviewItems() || []).length, A = data.activity;
      const ann = A && A.links ? ` · ${A.links.length.toLocaleString('en')} busiest announcement links` : '';
      $('#tHop').textContent = '';
      $('#tObs').textContent = `Overview · ${n} suspected leak${n === 1 ? '' : 's'} in red${ann} · click a red leak for its route`;
    }
  }
  function syncTimeline() {
    if (!timing) return;
    if (!scrubbing) scrub.value = String(Math.round(clock.elapsed / timing.total * 1000));
    const st = clock.state, sg = route.segs[st.hop];
    const kind = sg ? (sg.kind === 'suspect' ? 'suspected export' : sg.kind === 'unknown' ? 'unknown link' : 'announcement') : '';
    $('#tHop').textContent = st.phase === 'rest' || st.done ? `Replay complete · ${route.segs.length} hops`
      : sg ? `Hop ${st.hop + 1}/${route.segs.length} · AS${sg.from} → AS${sg.to} · ${kind}` : '';
  }

  // ---- layers -------------------------------------------------------------------------
  function renderLayers() {
    const L = store.get().layers, el = $('#layers');
    const row = (k, label, why, disabled) => `<label><input type="checkbox" data-layer="${k}" ${L[k] ? 'checked' : ''} ${disabled ? 'disabled' : ''}>
      <span>${label}${why ? `<span class="why">${why}</span>` : ''}</span></label>`;
    el.innerHTML = `<div class="pop-head"><strong>Layers</strong><button class="x" data-close="layers" aria-label="Close layers">✕</button></div>
      ${row('propagation', 'Propagation', 'Selected route and laser replay')}
      ${row('topology', 'Topology', 'Observed adjacencies on leaked paths')}
      ${row('impact', 'Regional impact', 'Country shading from the pipeline score')}
      ${row('observers', 'Observation points', 'Marks the observing peer of each path')}
      ${row('cities', 'City labels', 'Natural Earth populated places')}
      ${row('announcements', 'Live announcements', data.activity ? 'Busiest links in the RIS Live feed, brighter = more updates; fades over minutes' : 'Live mode only', !data.activity)}
      <label><input type="checkbox" disabled><span>ASPA<span class="why">${esc(data.meta.notes.aspa)}</span></span></label>
      <label><input type="checkbox" disabled><span>RPKI<span class="why">${esc(data.meta.notes.rpki)}</span></span></label>`;
    el.querySelector('[data-close]').onclick = () => { el.hidden = true; $('#layBtn').setAttribute('aria-expanded', 'false'); };
    el.querySelectorAll('[data-layer]').forEach(c => { c.onchange = () => store.set({ layers: { ...store.get().layers, [c.dataset.layer]: c.checked } }); });
  }
  $('#layBtn').onclick = () => togglePop($('#layBtn'), $('#layers'));

  // ---- settings ------------------------------------------------------------------------
  const SLIDERS = [['glow', 'Glow', 0, 2, 0.05], ['brightness', 'Brightness', 0.5, 1.5, 0.05], ['tail', 'Tail length', 0.08, 0.4, 0.01],
                   ['thickness', 'Thickness', 0.6, 2, 0.05], ['nodeSize', 'Node size', 0.6, 1.6, 0.05], ['impactOpacity', 'Impact opacity', 0, 1, 0.05]];
  const CHECKS = [['labels', 'Labels'], ['links', 'Background links'], ['borders', 'Borders'], ['nightLights', 'Night lights (3D)'],
                  ['atmosphere', 'Atmosphere (3D)'], ['drift', 'Camera drift (3D presentation)']];
  function renderSettings() {
    $('#settings').innerHTML = `<div class="pop-head"><strong>Settings</strong><button class="x" data-close="settings" aria-label="Close settings">✕</button></div>
      <h3>Laser</h3>${SLIDERS.map(([k, l, a, b, st]) => `<div class="row"><label for="s_${k}">${l}</label><input id="s_${k}" type="range" min="${a}" max="${b}" step="${st}" value="${prefs[k]}" data-k="${k}"><output>${(+prefs[k]).toFixed(2)}</output></div>`).join('')}
      <div class="row"><label for="s_speed">Speed</label><select id="s_speed" data-k="speed">${[0.5, 1, 2, 5, 10].map(v => `<option ${+prefs.speed === v ? 'selected' : ''} value="${v}">${v}×</option>`).join('')}</select><span></span></div>
      <h3>Display</h3>${CHECKS.map(([k, l]) => `<label class="check"><input type="checkbox" data-k="${k}" ${prefs[k] ? 'checked' : ''}>${l}</label>`).join('')}
      <div class="row"><label for="s_quality">Quality</label><select id="s_quality" data-k="quality">${['auto', 'high', 'balanced', 'low'].map(v => `<option ${prefs.quality === v ? 'selected' : ''}>${v}</option>`).join('')}</select><span></span></div>
      <div class="actions"><button class="btn" id="sReset">Reset to defaults</button></div>`;
    const el = $('#settings');
    el.querySelector('[data-close]').onclick = () => { el.hidden = true; $('#setBtn').setAttribute('aria-expanded', 'false'); };
    el.querySelectorAll('[data-k]').forEach(inp => {
      inp.addEventListener('input', () => {
        const k = inp.dataset.k;
        prefs[k] = inp.type === 'checkbox' ? inp.checked : (inp.tagName === 'SELECT' && k === 'quality' ? inp.value : +inp.value);
        if (inp.nextElementSibling && inp.nextElementSibling.tagName === 'OUTPUT') inp.nextElementSibling.textContent = (+inp.value).toFixed(2);
        if (k === 'speed') { clock.setSpeed(prefs.speed); $('#tSpeed').value = String(prefs.speed); }
        if (k === 'quality') { sizeAll(); views['3d'].view && views['3d'].view.setQuality(dprCap()); }
        for (const v of ['2d', '3d']) views[v].view && views[v].view.setPrefs(viewPrefs());
        savePrefs(localStorage, prefs); needsDraw = true;
      });
    });
    $('#sReset').onclick = () => {
      const keepMode = prefs.mode; Object.assign(prefs, DEFAULT_PREFS, { mode: keepMode });
      savePrefs(localStorage, prefs); clock.setSpeed(prefs.speed); renderSettings();
      for (const v of ['2d', '3d']) views[v].view && views[v].view.setPrefs(viewPrefs());
      needsDraw = true;
    };
  }
  $('#setBtn').onclick = () => togglePop($('#setBtn'), $('#settings'));

  // ---- legend ---------------------------------------------------------------------------
  $('#legendMore').innerHTML = `
    <span class="key"><i class="beam" style="--c:#7C3AED"></i>Withdrawn (route ended)</span>
    <span class="key"><i class="dash"></i>Unknown link or unlocated hop</span>
    <span class="key"><i class="beam" style="--c:#A8BDD0;box-shadow:none"></i>Observed adjacency (inactive)</span>
    ${Object.values(data.ases).some(a => a.loc === 'city')
      ? `<span class="key"><i class="swatch" style="background:#6B8DA9;border-radius:50%;width:9px;height:9px"></i>AS at its home city (PeeringDB)</span>
         <span class="key"><i class="swatch" style="background:none;border:1px solid #6B8DA9;border-radius:50%;width:9px;height:9px"></i>AS not in PeeringDB, at its registration country</span>`
      : `<span class="key"><i class="swatch" style="background:#6B8DA9;border-radius:50%;width:9px;height:9px"></i>AS, registration country</span>`}
    <div><div class="note">Regional impact (pipeline score, per country)</div>
      <div style="display:flex;align-items:center;gap:6px"><span class="mono note">0</span><span class="ramp"></span><span class="mono note">100</span>
      <span class="swatch" style="background:#F8FAFC"></span><span class="note">no measurement</span></div></div>
    <div class="note">Severity bands: none defined by the pipeline, so scores are shown as numbers. Suspicion (rose beam) and score (country shading) are separate.</div>
    ${data.meta.live ? `<div class="note">Live overview: blue links are the busiest announcement links touching Europe in the last few minutes (brighter = more updates). Red = suspected leak (thicker = higher score; ring = started in the last ${FRESH_S / 60} min). Click a red leak for its route.</div>` : ''}
    <div class="note">Arcs are schematic control-plane adjacencies, not packet or fibre paths. AS positions are approximate (country of registration). Replay timing is illustrative.</div>`;
  $('#legendBtn').onclick = () => { const m = $('#legendMore'); m.hidden = !m.hidden; $('#legendBtn').setAttribute('aria-expanded', String(!m.hidden)); };

  // ---- top right -------------------------------------------------------------------------
  const isLive = !!data.meta.live;          // served by map/live_server.py
  let liveOn = isLive, liveBusy = false;
  function renderConn() {
    const M = data.meta, L = M.live;
    const range = M.session_start
      ? `${fmtDate(M.session_start)} ${fmtUTC(M.session_start).slice(0, 5)}–${fmtUTC(M.session_end).slice(0, 5)} UTC` : '';
    const dot = $('#conn .dot');
    if (!L) {
      $('#connText').textContent = range ? `Archive · ${M.source} · ${range}` : `Archive · ${M.source}`;
      $('#conn').title = 'Offline: reading the pipeline output file. There is no live connection in this build.';
      return;
    }
    const age = L.snapshot_written_utc ? Math.max(0, Math.round(Date.now() / 1000 - L.snapshot_written_utc)) : null;
    const stale = age != null && age > 30;
    const state = L.waiting ? 'Live · waiting for data' : !liveOn ? 'Live · paused' : stale ? 'Live · no new data' : 'Live';
    $('#connText').textContent = `${state} · ${M.source.replace(' (live)', '')}${range ? ' · ' + range : ''}`
      + (age != null ? ` · updated ${age} s ago` : '');
    $('#conn').title = L.waiting ? 'No data yet: start bash scripts/collect_live.sh (or scripts/replay_live.sh).'
      : 'Live data from map/live_server.py, checked every 5 s. Live scores have no 95% interval; the cut-off is provisional.';
    const on = liveOn && !stale && !L.waiting;
    if (dot) { dot.style.background = on ? 'var(--sus)' : ''; dot.style.boxShadow = on ? '0 0 8px var(--sus)' : ''; }
  }
  renderConn();
  $('#demoBtn').onclick = () => store.set({ demo: !store.get().demo });
  $('#fsBtn').onclick = () => { document.fullscreenElement ? document.exitFullscreen() : app.requestFullscreen && app.requestFullscreen().catch(() => {}); };

  // ---- map controls -------------------------------------------------------------------------
  $('#zIn').onclick = () => views[mode].view.zoomBy(0.6);
  $('#zOut').onclick = () => views[mode].view.zoomBy(-0.6);
  $('#fitBtn').onclick = () => route && views[mode].view.fitRoute(route, reduced);
  $('#resetBtn').onclick = () => { views[mode].view.resetEurope(reduced); $('#region').value = 'europe'; };
  $('#region').onchange = e => {
    const r = REGIONS[e.target.value];
    if (mode === '3d' && e.target.value === 'europe') views['3d'].view.resetEurope(reduced);
    else views[mode].view.setView(r, reduced ? 0 : 800);
  };

  // ---- view toggle ----------------------------------------------------------------------------
  const tbtns = [...document.querySelectorAll('.toggle [role=radio]')];
  function syncToggle() {
    tbtns.forEach(b => { const on = b.dataset.mode === mode; b.setAttribute('aria-checked', String(on)); b.tabIndex = on ? 0 : -1; });
    app.dataset.mode = mode;
  }
  async function setMode(next) {
    if (next === mode || switching) return;
    switching = true;
    const prev = mode, out = views[prev], inn = views[next];
    const v = out.view.getView();
    if (next === '3d') { clearTimeout(disposeTimer); await ensure3D(); }
    // the 3D overview shows the whole globe; with a route selected, follow the 2D view as before
    if (next === '3d' && store.get().selected == null && !store.get().demo) inn.view.resetEurope(true);
    else inn.view.setView(v, 0);
    inn.view.resume(); inn.view.setRoute(route); inn.view.setImpact(impact); inn.view.setFocus(focusSet); inn.view.setPrefs(viewPrefs());
    inn.el.classList.add('fading-in'); inn.el.classList.remove('off');
    sizeAll();
    loop.add(next, frameFn(next));
    needsDraw = true; drawView(next, performance.now(), 0);         // first frame before reveal: no blank frame
    void inn.el.offsetWidth;
    inn.el.classList.remove('fading-in'); out.el.classList.add('fading-out');
    mode = next; prefs.mode = next; savePrefs(localStorage, prefs); syncToggle();
    sr(next === '3d' ? '3D globe view' : '2D map view');
    await new Promise(r => setTimeout(r, reduced ? 0 : 720));
    out.el.classList.add('off'); out.el.classList.remove('fading-out');
    loop.remove(prev); out.view.pause();
    if (prev === '3d') disposeTimer = setTimeout(() => { if (mode !== '3d' && views['3d'].view) { views['3d'].view.dispose(); } }, 90000);
    switching = false;
  }
  tbtns.forEach(b => {
    b.onclick = () => setMode(b.dataset.mode);
    b.onkeydown = e => {
      if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) {
        e.preventDefault(); const next = mode === '2d' ? '3d' : '2d';
        setMode(next).then(() => tbtns.find(x => x.dataset.mode === next).focus());
      }
    };
    if (b.dataset.mode === '3d') { b.addEventListener('pointerenter', () => ensure3D()); b.addEventListener('focus', () => ensure3D()); }
  });

  // ---- keyboard --------------------------------------------------------------------------------
  addEventListener('keydown', e => {
    const typing = /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName);
    if (e.key === '/' && !typing) { e.preventDefault(); sIn.focus(); }
    else if (e.key === ' ' && !typing && !/BUTTON/.test(document.activeElement.tagName)) { e.preventDefault(); clock.toggle(); }
    else if (e.key === 'Escape') {
      for (const id of ['#settings', '#layers', '#incidents', '#countryPanel']) $(id).hidden = true;
      ['#setBtn', '#layBtn', '#incBtn'].forEach(id => $(id).setAttribute('aria-expanded', 'false'));
      if (!typing) $('#drawer').hidden = true;
    }
  });
  reducedMQ.addEventListener('change', e => { reduced = e.matches; if (reduced && timing) { clock.seek(timing.total); clock.pause(); } needsDraw = true; });
  document.addEventListener('visibilitychange', () => { last = performance.now(); });

  // ---- live updates ----------------------------------------------------------------------------
  // With map/live_server.py, the app asks for data/live.json every 5 s and merges each newer
  // snapshot in place: incident list, country colours and the open detail panel update, while the
  // current replay and selection are kept. New ASes get positions; the faint background network
  // is drawn once at load, so its new links appear after a reload. History pauses the updates.
  function setLiveMode(on) {
    liveOn = on;
    $('#liveBtn').setAttribute('aria-pressed', String(on));
    $('#histBtn').setAttribute('aria-pressed', String(!on));
    $('#tLive').disabled = on;
    renderConn();
    if (on) pullLive();
  }
  async function pullLive() {
    if (!liveOn || liveBusy) return;
    liveBusy = true;
    try {
      const r = await fetch('data/live.json', { cache: 'no-store' });
      if (r.ok) {
        const b = await r.json(), was = data.meta.live || {}, now = (b.meta && b.meta.live) || {};
        if (liveOn && (now.snapshot_written_utc !== was.snapshot_written_utc || now.events_in_snapshot !== was.events_in_snapshot)) applyLive(b);
      }
    } catch { /* server restarting or busy: try again on the next tick */ }
    liveBusy = false;
  }
  function applyLive(b) {
    const s = store.get();
    for (const [asn, a] of Object.entries(b.ases)) { data.ases[asn] = a; if (a.pos) data.asPos[asn] = a.pos; }
    const kept = s.selected != null && !b.events.some(e => e.id === s.selected) ? data.byId.get(s.selected) : null;
    data.events = kept ? [...b.events, kept] : b.events;        // the incident on screen never disappears
    data.byId = new Map(data.events.map(e => [e.id, e]));
    data.edges = b.edges; data.hegemony = b.hegemony; data.meta = b.meta; data.activity = b.activity;
    const have = new Set([...fc.options].map(o => o.value));
    [...new Set(data.events.flatMap(e => Object.keys(e.regions)))].sort().forEach(cc => {
      if (!have.has(cc)) { const o = document.createElement('option'); o.value = cc; o.textContent = `${data.ccName[cc] || cc}`; fc.appendChild(o); }
    });
    if (data.meta.session_start) {
      $('#fFrom').min = $('#fTo').min = fmtUTC(data.meta.session_start); $('#fFrom').max = $('#fTo').max = fmtUTC(data.meta.session_end);
    }
    const ev = s.selected != null ? data.byId.get(s.selected) : null;
    if (!s.demo && route && ev && route.pathIndex >= ev.paths.length) applySelection({ fit: false });
    else { applyImpact(); applyOverview(); renderIncidentList(); if (!s.demo) { renderDrawer(); renderTicks(); } }
    if (s.country) renderCountry();
    renderConn();
    needsDraw = true;
  }
  if (isLive) {
    const lb = $('#liveBtn');
    lb.disabled = false; lb.removeAttribute('aria-disabled');
    lb.title = 'Live: new events from the running collection, checked every 5 s';
    lb.onclick = () => setLiveMode(true);
    $('#histBtn').title = 'Pause live updates and keep the current data';
    $('#histBtn').onclick = () => setLiveMode(false);
    $('#tLive').title = 'Back to live updates';
    $('#tLive').onclick = () => setLiveMode(true);
    setLiveMode(true);
    setInterval(pullLive, 5000);
    setInterval(renderConn, 1000);
  }

  // ---- start --------------------------------------------------------------------------------------
  renderLayers(); renderSettings(); syncToggle(); syncPlayButtons();
  views['2d'].view.setPrefs(viewPrefs());
  sizeAll();
  applySelection({ fit: false });
  if (store.get().demo && route) views['2d'].view.fitRoute(route, true);
  $('#loading').hidden = true;
  requestAnimationFrame(t => { last = t; requestAnimationFrame(raf); });
  if (prefs.mode === '3d') { mode = '2d'; await setMode('3d'); }
  else if ('requestIdleCallback' in window) requestIdleCallback(() => ensure3D(), { timeout: 4000 });

  // read-only handles for automated checks
  window.__bgp = {
    get mode() { return mode; }, store, clock, loop, get route() { return route; }, setMode,
    labels: () => views[mode].laser.lastLabels, get switching() { return switching; },
    listeners: () => ({ clock: clock.listenerCount, store: store.listenerCount, loop: loop.size }),
  };
}

function renderFallback(data, why) {
  const el = $('#fallback');
  el.hidden = false;
  const rows = data.events.filter(e => !e.brief).slice(0, 60).map(e => {
    const a = data.ases[String(e.leaker)] || {};
    const p = e.paths[0];
    return `<tr><td>#${e.id}</td><td class="mono">AS${e.leaker}</td><td>${esc(asLabel(a) || '')}</td><td class="mono">${num(e.best)}</td>
      <td>${fmtUTC(e.start)} UTC</td><td>${fmtDur(e.duration_s)}</td><td class="mono">${p ? p.raw.join(' ') : ''}</td></tr>`;
  }).join('');
  el.innerHTML = `<h1>BGP route leak incidents</h1><p class="note">${esc(why)} The incident list below is the same data, without the map.</p>
    <table class="rank" style="margin-top:12px"><thead><tr><th>Incident</th><th>Leaker</th><th>Organisation</th><th>Best score</th><th>Start</th><th>Duration</th><th>AS_PATH (peer first)</th></tr></thead><tbody>${rows}</tbody></table>`;
}

main();
