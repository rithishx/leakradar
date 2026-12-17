// 2D "Midnight Laser" view: MapLibre GL with a data-only style (no tiles, no keys).
import { COLORS } from './route.js';
import { curve2D } from './geo.js';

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
    const nodes = Object.entries(asPos).map(([asn, p]) => ({
      type: 'Feature', properties: { asn: +asn }, geometry: { type: 'Point', coordinates: [p[1], p[0]] },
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
        },
        layers: [
          { id: 'ocean', type: 'background', paint: { 'background-color': COLORS.ocean } },
          { id: 'land', type: 'fill', source: 'countries', paint: { 'fill-color': COLORS.land } },
          { id: 'impact', type: 'fill', source: 'countries',
            paint: {
              'fill-color': ['interpolate', ['linear'], ['coalesce', ['feature-state', 'v'], 0],
                0, '#14324b', 15, '#18476a', 35, '#1f6a8c', 60, '#2a95b0', 100, '#46c9d8'],
              'fill-opacity': ['case', ['==', ['coalesce', ['feature-state', 'v'], -1], -1], 0, 0.55],
            } },
          { id: 'borders', type: 'line', source: 'countries',
            paint: { 'line-color': COLORS.border, 'line-width': ['interpolate', ['linear'], ['zoom'], 2, 0.4, 6, 0.9] } },
          { id: 'links', type: 'line', source: 'links',
            paint: { 'line-color': COLORS.link, 'line-width': 0.6,
                     'line-opacity': ['case', ['boolean', ['feature-state', 'dim'], false], 0.06,
                                      ['boolean', ['feature-state', 'hi'], false], 0.85, 0.30] } },
          { id: 'clusters', type: 'circle', source: 'nodes', filter: ['has', 'point_count'],
            paint: { 'circle-color': COLORS.node, 'circle-opacity': 0.55,
                     'circle-radius': ['interpolate', ['linear'], ['get', 'point_count'], 2, 2.6, 50, 6] } },
          { id: 'nodes', type: 'circle', source: 'nodes', filter: ['!', ['has', 'point_count']],
            paint: { 'circle-color': COLORS.node, 'circle-radius': 1.8, 'circle-opacity': 0.8 } },
          { id: 'focus-nodes', type: 'circle', source: 'focus',
            paint: { 'circle-color': COLORS.announce, 'circle-radius': 2.6, 'circle-opacity': 0.9 } },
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
    this.map.on('click', 'land', e => {
      const f = e.features && e.features[0];
      if (f && this.onCountry) this.onCountry(f.properties.cc);
    });
    this.map.on('click', 'nodes', e => {
      const f = e.features && e.features[0];
      if (f && this.onAsn) this.onAsn(f.properties.asn);
    });
    for (const l of ['nodes', 'land']) {
      this.map.on('mouseenter', l, () => { this.map.getCanvas().style.cursor = 'pointer'; });
      this.map.on('mouseleave', l, () => { this.map.getCanvas().style.cursor = ''; });
    }
    return new Promise(res => this.map.on('load', () => { this.ready = true; res(); }));
  }

  onInput(fn) { this.inputHandlers.add(fn); return () => this.inputHandlers.delete(fn); }

  setRoute(route) {
    this.route = route;
    this.routeGeom = route ? route.segs.map(s => (s.drawable && !s.coincident ? curve2D(s.a, s.b, 48, 0.2) : null)) : [];
    this.moved = true;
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
