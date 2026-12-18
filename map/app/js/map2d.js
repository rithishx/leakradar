// 2D "Midnight Laser" view: MapLibre GL with a data-only style (no tiles, no keys).
import { COLORS } from './route.js';
import { curve2D } from './geo.js';
import { along } from './flow.js';

const EUROPE_VIEW = { center: [10.0, 51.0], zoom: 3.75 };

export class View2D {
  constructor(el, data) {
    this.el = el;
    this.data = data;
    this.route = null;
    this.routeGeom = [];
    this.moved = true;
    this.inputHandlers = new Set();
  }

  init() {
    const { data } = this;
    const asPos = data.asPos;
    const links = data.bgEdges
      .filter(([a, b]) => asPos[a] && asPos[b])
      .map(([a, b, w], i) => ({
        type: 'Feature', id: i, properties: { a, b, w },
        geometry: { type: 'LineString', coordinates: curve2D(asPos[a], asPos[b], 16, 0.14) },
      }));
    this.linkIndex = new Map(links.map(f => [`${f.properties.a}-${f.properties.b}`, f.id]));
    // c = 1: placed at a known city (PeeringDB) or no city data at all; 0: country fallback, drawn hollow
    const anyCity = Object.values(data.ases).some(a => a.loc === 'city');
    const nodes = Object.entries(asPos).map(([asn, p]) => ({
      type: 'Feature', properties: { asn: +asn, c: !anyCity || (data.ases[asn] && data.ases[asn].loc === 'city') ? 1 : 0 },
      geometry: { type: 'Point', coordinates: [p[1], p[0]] },
    }));

    this.map = new maplibregl.Map({
      container: this.el,
      style: {
        version: 8,
        sources: {
          countries: { type: 'geojson', data: data.countries, promoteId: 'cc' },
          links: { type: 'geojson', data: { type: 'FeatureCollection', features: links } },
          nodes: { type: 'geojson', data: { type: 'FeatureCollection', features: nodes },
                   cluster: true, clusterRadius: 18, clusterMaxZoom: 5 },
          focus: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
          activity: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
          leaks: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
          leakers: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
        },
        layers: [
          { id: 'ocean', type: 'background', paint: { 'background-color': COLORS.ocean } },
          { id: 'land', type: 'fill', source: 'countries', paint: { 'fill-color': COLORS.land } },
          { id: 'impact', type: 'fill', source: 'countries',
            paint: {
              'fill-color': ['interpolate', ['linear'], ['coalesce', ['feature-state', 'v'], 0],
                0, '#D7EAEA', 15, '#BCDDDC', 35, '#8DC3C2', 60, '#4F9FA1', 100, '#1F6F75'],
              'fill-opacity': ['case', ['==', ['coalesce', ['feature-state', 'v'], -1], -1], 0, 0.55],
            } },
          { id: 'borders', type: 'line', source: 'countries',
            paint: { 'line-color': COLORS.border, 'line-width': ['interpolate', ['linear'], ['zoom'], 2, 0.45, 6, 1.0] } },
          { id: 'links', type: 'line', source: 'links',
            paint: { 'line-color': COLORS.link, 'line-width': 0.7,
                     'line-opacity': ['case', ['boolean', ['feature-state', 'dim'], false], 0.10,
                                      ['boolean', ['feature-state', 'hi'], false], 0.95, 0.38] } },
          { id: 'clusters', type: 'circle', source: 'nodes', filter: ['has', 'point_count'],
            paint: { 'circle-color': COLORS.node, 'circle-opacity': 0.6,
                     'circle-radius': ['interpolate', ['linear'], ['get', 'point_count'], 2, 2.6, 50, 6],
                     'circle-stroke-color': '#FFFFFF', 'circle-stroke-width': 0.6 } },
          { id: 'nodes', type: 'circle', source: 'nodes', filter: ['!', ['has', 'point_count']],
            paint: { 'circle-color': COLORS.node, 'circle-radius': 1.8,
                     'circle-opacity': ['case', ['==', ['get', 'c'], 1], 0.9, 0],
                     'circle-stroke-color': COLORS.node, 'circle-stroke-opacity': 0.8,
                     'circle-stroke-width': ['case', ['==', ['get', 'c'], 1], 0, 0.8] } },
          { id: 'focus-nodes', type: 'circle', source: 'focus',
            paint: { 'circle-color': COLORS.announce, 'circle-radius': 2.6, 'circle-opacity': 0.9,
                     'circle-stroke-color': '#FFFFFF', 'circle-stroke-width': 0.8 } },
          // live announcements: busiest links in the feed, brighter and wider = more updates
          { id: 'activity', type: 'line', source: 'activity', layout: { 'line-cap': 'round' },
            paint: { 'line-color': COLORS.announce, 'line-blur': 0.4,
                     'line-width': ['interpolate', ['linear'], ['get', 'w'], 0, 0.3, 1, 1.5],
                     'line-opacity': ['get', 'o'] } },
          // overview: every current leak's suspect hop (shown when no incident is selected)
          { id: 'leaks-glow', type: 'line', source: 'leaks', layout: { 'line-cap': 'round' },
            paint: { 'line-color': COLORS.suspect, 'line-blur': 5,
                     'line-width': ['interpolate', ['linear'], ['get', 's'], 0, 5, 100, 14],
                     'line-opacity': ['interpolate', ['linear'], ['get', 's'], 0, 0.10, 100, 0.32] } },
          { id: 'leaks', type: 'line', source: 'leaks', layout: { 'line-cap': 'round' },
            paint: { 'line-color': COLORS.suspect,
                     'line-width': ['interpolate', ['linear'], ['get', 's'], 0, 1.3, 30, 2.6, 100, 5],
                     'line-opacity': ['interpolate', ['linear'], ['get', 's'], 0, 0.55, 30, 0.85, 100, 1] } },
          { id: 'leakers', type: 'circle', source: 'leakers',
            paint: { 'circle-color': COLORS.suspect, 'circle-opacity': 0.95,
                     'circle-radius': ['interpolate', ['linear'], ['get', 's'], 0, 2.5, 100, 7],
                     'circle-stroke-color': '#FFFFFF', 'circle-stroke-width': 1.2 } },
          { id: 'leakers-fresh', type: 'circle', source: 'leakers', filter: ['==', ['get', 'fresh'], 1],
            paint: { 'circle-radius': 11, 'circle-opacity': 0, 'circle-stroke-color': COLORS.suspect,
                     'circle-stroke-width': 1.6, 'circle-stroke-opacity': 0.9 } },
        ],
      },
      center: EUROPE_VIEW.center, zoom: EUROPE_VIEW.zoom,
      minZoom: 1.2, maxZoom: 9, renderWorldCopies: false, dragRotate: false, pitchWithRotate: false,
      attributionControl: { compact: true, customAttribution:
        'Natural Earth · RIPE RIS · CAIDA · IIJ IHR · <a href="https://maplibre.org" target="_blank" rel="noopener">MapLibre</a>' },
      fadeDuration: 0, maxPitch: 0,
    });
    this.map.touchZoomRotate.disableRotation();
    const mark = () => { this.moved = true; };
    this.map.on('move', mark);
    this.map.on('resize', mark);
    for (const ev of ['mousedown', 'touchstart', 'wheel']) this.map.on(ev, () => this.inputHandlers.forEach(f => f()));
    // a click on an overview leak wins over the country or AS underneath it
    const onLeak = e => this.map.getLayer('leaks') &&
      this.map.queryRenderedFeatures(e.point, { layers: ['leaks', 'leakers'] }).length > 0;
    this.map.on('click', 'land', e => {
      const f = e.features && e.features[0];
      if (f && this.onCountry && !onLeak(e)) this.onCountry(f.properties.cc);
    });
    this.map.on('click', 'nodes', e => {
      const f = e.features && e.features[0];
      if (f && this.onAsn && !onLeak(e)) this.onAsn(f.properties.asn);
    });
    for (const l of ['leaks', 'leakers']) {
      this.map.on('click', l, e => {
        const f = e.features && e.features[0];
        if (f && this.onEvent) this.onEvent(f.properties.id);
      });
    }
    for (const l of ['nodes', 'land', 'leaks', 'leakers']) {
      this.map.on('mouseenter', l, () => { this.map.getCanvas().style.cursor = 'pointer'; });
      this.map.on('mouseleave', l, () => { this.map.getCanvas().style.cursor = ''; });
    }
    return new Promise(res => this.map.on('load', () => {
      this.ready = true;
      if (this.pendingOverview !== undefined) this.setOverview(this.pendingOverview);
      if (this.pendingActivity !== undefined) this.setActivity(...this.pendingActivity);
      res();
    }));
  }

  onInput(fn) { this.inputHandlers.add(fn); return () => this.inputHandlers.delete(fn); }

  setRoute(route) {
    this.route = route;
    this.routeGeom = route ? route.segs.map(s => (s.drawable && !s.coincident ? curve2D(s.a, s.b, 48, 0.2) : null)) : [];
    this.moved = true;
  }

  /** items: [{id, a:[lat,lon], b:[lat,lon], s:score}] or null to hide. Highest scores drawn on top. */
  setOverview(items) {
    if (!this.ready) { this.pendingOverview = items; return; }
    const all = items || [];
    this.leakGeom = all.map(it => curve2D(it.a, it.b, 24, 0.2));      // item order, for the pulses
    const order = all.map((_, i) => i).sort((x, y) => all[x].s - all[y].s);
    const lines = order.map(i => ({ type: 'Feature', properties: { id: all[i].id, s: all[i].s },
      geometry: { type: 'LineString', coordinates: this.leakGeom[i] } }));
    const pts = order.map(i => ({ type: 'Feature', properties: { id: all[i].id, s: all[i].s, fresh: all[i].fresh ? 1 : 0 },
      geometry: { type: 'Point', coordinates: [all[i].a[1], all[i].a[0]] } }));
    this.map.getSource('leaks').setData({ type: 'FeatureCollection', features: lines });
    this.map.getSource('leakers').setData({ type: 'FeatureCollection', features: pts });
    this.moved = true;
  }

  /** items: [{a:[lat,lon], b:[lat,lon], w:0..1}] or null; dim while a route is shown. */
  setActivity(items, dim) {
    if (!this.ready) { this.pendingActivity = [items, dim]; return; }
    const k = dim ? 0.25 : 1;
    const all = items || [];
    this.actGeom = all.map(it => curve2D(it.a, it.b, 16, 0.14));       // item order, for the pulses
    const order = all.map((_, i) => i).sort((x, y) => all[x].w - all[y].w);
    const feats = order.map(i => ({ type: 'Feature', properties: { w: all[i].w, o: k * (0.04 + 0.42 * Math.pow(all[i].w, 1.6)) },
      geometry: { type: 'LineString', coordinates: this.actGeom[i] } }));
    this.map.getSource('activity').setData({ type: 'FeatureCollection', features: feats });
    this.moved = true;
  }

  /** Screen points along item i of list 'a' (announcements) or 'l' (leaks) at params us. */
  flowPts(list, i, us) {
    const g = list === 'l' ? this.leakGeom : this.actGeom, c = g && g[i];
    if (!c || !this.ready) return null;
    return us.map(u => { const q = along(c, u); const p = this.map.project([q[0], q[1]]); return [p.x, p.y, true]; });
  }

  setImpact(values) {
    if (!this.ready) return;
    const m = this.map;
    for (const f of this.data.countries.features) {
      const cc = f.properties.cc;
      const v = values ? values[cc] : undefined;
      m.setFeatureState({ source: 'countries', id: cc }, { v: v == null ? null : v });
    }
  }

  setFocus(asnSet) {
    if (!this.ready) return;
    const m = this.map;
    for (const [k, id] of this.linkIndex) {
      const [a, b] = k.split('-').map(Number);
      const inside = asnSet && asnSet.has(a) && asnSet.has(b);
      m.setFeatureState({ source: 'links', id }, { dim: !!asnSet && !inside, hi: !!inside });
    }
    const feats = asnSet ? [...asnSet].filter(a => this.data.asPos[a]).map(a => ({
      type: 'Feature', properties: {}, geometry: { type: 'Point', coordinates: [this.data.asPos[a][1], this.data.asPos[a][0]] } })) : [];
    m.getSource('focus').setData({ type: 'FeatureCollection', features: feats });
  }

  setPrefs(p) {
    if (!this.ready) return;
    const m = this.map;
    m.setLayoutProperty('links', 'visibility', p.links ? 'visible' : 'none');
    m.setLayoutProperty('borders', 'visibility', p.borders ? 'visible' : 'none');
    m.setLayoutProperty('activity', 'visibility', p.announcements !== false ? 'visible' : 'none');
    m.setLayoutProperty('impact', 'visibility', p.impact ? 'visible' : 'none');
    m.setLayoutProperty('nodes', 'visibility', p.topology ? 'visible' : 'none');
    m.setLayoutProperty('clusters', 'visibility', p.topology ? 'visible' : 'none');
    m.setPaintProperty('impact', 'fill-opacity',
      ['case', ['==', ['coalesce', ['feature-state', 'v'], -1], -1], 0, p.impactOpacity]);
    this.moved = true;
  }

  getView() {
    const c = this.map.getCenter();
    return { lat: c.lat, lon: c.lng, zoom: this.map.getZoom() };
  }
  setView(v, duration = 0) {
    const opts = { center: [v.lon, v.lat], zoom: Math.max(1.2, Math.min(9, v.zoom)) };
    duration ? this.map.easeTo({ ...opts, duration }) : this.map.jumpTo(opts);
  }
  zoomBy(d) { this.map.easeTo({ zoom: this.map.getZoom() + d, duration: 250 }); }
  resetEurope() { this.map.easeTo({ ...EUROPE_VIEW, duration: 700 }); }
  fitRoute(route, reduced) {
    const pts = route.hops.filter(h => h.pos).map(h => [h.pos[1], h.pos[0]]);
    if (!pts.length) return;
    const b = pts.reduce((bb, p) => [Math.min(bb[0], p[0]), Math.min(bb[1], p[1]), Math.max(bb[2], p[0]), Math.max(bb[3], p[1])],
                         [999, 999, -999, -999]);
    this.map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: { top: 130, bottom: 150, left: 120, right: 140 },
                                                         maxZoom: 6, duration: reduced ? 0 : 800 });
  }
  resize() { this.map && this.map.resize(); this.moved = true; }

  /** Screen-space frame for the laser overlay. 2D has no occlusion. */
  frame(cities) {
    const m = this.map, W = this.el.clientWidth, H = this.el.clientHeight;
    const proj = (lon, lat) => { const p = m.project([lon, lat]); return [p.x, p.y, true]; };
    const segs = this.route ? this.route.segs.map((s, i) => ({
      kind: s.kind, pts: this.routeGeom[i] ? this.routeGeom[i].map(([lon, lat]) => proj(lon, lat)) : [] })) : [];
    const nodes = this.route ? this.route.hops.map((h, i) => {
      if (!h.pos) return { vis: false };
      const [x, y] = proj(h.pos[1], h.pos[0]);
      const onSuspect = this.route.suspectEdge && this.route.suspectEdge.includes(h.asn);
      return { x, y, vis: x > -40 && y > -40 && x < W + 40 && y < H + 40,
               kind: onSuspect ? 'suspect' : 'announce', role: h.role,
               name: h.name || `AS${h.asn}`, sub: h.name ? `AS${h.asn}` + (h.cc && !this.route.simulation ? ` · ${h.cc}` : '') : (h.cc || null) };
    }) : [];
    const z = m.getZoom();
    const cityOut = [];
    for (const c of cities) {
      if (c.minZoom > z) continue;
      const p = m.project([c.lon, c.lat]);
      if (p.x < -50 || p.y < -20 || p.x > W + 50 || p.y > H + 20) continue;
      cityOut.push({ x: p.x, y: p.y, text: c.name, pri: c.pop });
    }
    return { segs, nodes, cities: cityOut };
  }

  pause() { this.paused = true; }
  resume() { this.paused = false; this.resize(); }
}
