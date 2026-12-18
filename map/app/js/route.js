// Route model shared by both views. Pure: no DOM, no WebGL.
import { haversineKm } from './geo.js';

export const COLORS = {
  ocean: '#E0EAF2', land: '#F8FAFC', border: '#BDCFDC', link: '#A8BDD0', node: '#6B8DA9',
  text: '#11233A', muted: '#425974', panel: '#FFFFFF', outline: '#C4D4E4',
  announce: '#075FFF', suspect: '#E52265', withdraw: '#7C3AED', unknown: '#64748B',
  sevGreen: '#15803D', sevAmber: '#B45309', sevOrange: '#EA580C', sevRed: '#B91C1C',
};

/** Display name for an AS: organisation, else registry AS name, else null. */
export function asLabel(info) {
  return (info && (info.org || info.as_name)) || null;
}

/**
 * Build a route from a real event path.
 * path.ann is origin-first (announcement order); path.raw is the original
 * peer-first AS_PATH and is kept untouched for the details drawer.
 */
export function buildRoute(event, pathIndex, ases) {
  const path = event.paths[pathIndex];
  const n = path.ann.length;
  const hops = path.ann.map((asn, i) => {
    const info = ases[String(asn)] || {};
    let role = i === 0 ? 'origin' : i === n - 1 ? 'peer' : 'transit';
    if (asn === event.leaker) role = 'leaker';
    return {
      asn, role, name: asLabel(info), cc: info.cc || null, country: info.country || null,
      pos: info.pos || null, loc: info.loc || 'unregistered',
      loop: path.loop_asns.includes(asn),
    };
  });
  const segs = path.segments.map((s, i) => {
    const a = hops[i], b = hops[i + 1];
    const drawable = !!(a.pos && b.pos);
    const km = drawable ? haversineKm(a.pos, b.pos) : 0;
    return { i, from: s.from, to: s.to, kind: s.kind, why: s.why, a: a.pos, b: b.pos,
             km, drawable, coincident: drawable && km < 1 };
  });
  return {
    key: `e${event.id}p${pathIndex}`, simulation: false, eventId: event.id, pathIndex,
    hops, segs, raw: path.raw.slice(), ann: path.ann.slice(),
    suspectEdge: path.suspect_edge, suspectStatus: path.suspect_status,
    withdrawn: event.status === 'closed', approx: true,
  };
}

/** The isolated visual-test simulation from the brief. Clearly not data. */
export function simRoute() {
  const pts = [
    { asn: 64512, name: 'Dublin', pos: [53.3498, -6.2603] },
    { asn: 64513, name: 'London', pos: [51.5074, -0.1278] },
    { asn: 64514, name: 'Frankfurt', pos: [50.1109, 8.6821] },
    { asn: 64515, name: 'Warsaw', pos: [52.2297, 21.0122] },
  ];
  const hops = pts.map((p, i) => ({ ...p, role: i === 2 ? 'leaker' : i === 0 ? 'origin' : i === 3 ? 'peer' : 'transit',
                                    cc: null, loc: 'simulated', loop: false }));
  const kinds = ['announce', 'announce', 'suspect'];
  const segs = kinds.map((kind, i) => {
    const a = hops[i].pos, b = hops[i + 1].pos;
    return { i, from: hops[i].asn, to: hops[i + 1].asn, kind, why: null, a, b,
             km: haversineKm(a, b), drawable: true, coincident: false };
  });
  return { key: 'sim', simulation: true, hops, segs, raw: pts.map(p => p.asn).reverse(),
           ann: pts.map(p => p.asn), suspectEdge: [64514, 64515], suspectStatus: 'edge',
           withdrawn: false, approx: false };
}

/**
 * Replay timing. Beams advance by distance at a constant speed, each arrival
 * is followed by a short pause, then a rest before any loop. Hops without
 * geometry get a fixed slot so the order is still played out. Timing is
 * illustrative: hops carry no measured timestamps.
 *
 * For the simulation (cycleMs = 4000) this lands arrivals near 22%, 50%, 90%.
 */
export function routeTiming(route, opts = {}) {
  const cycleMs = opts.cycleMs ?? null;
  const pauseFrac = opts.pauseFrac ?? 0.025, restFrac = opts.restFrac ?? 0.10;
  const n = route.segs.length;
  const kms = route.segs.map(s => (s.drawable && !s.coincident ? Math.max(s.km, 40) : 0));
  const totalKm = kms.reduce((a, b) => a + b, 0);
  let total = cycleMs;
  if (!total) total = Math.min(11000, Math.max(3600, 1800 + totalKm * 1.4 + n * 260));
  const undrawSlot = 0.06;
  const undrawn = kms.filter(k => k === 0).length;
  const travelFrac = Math.max(0.2, 1 - restFrac - n * pauseFrac - undrawn * undrawSlot);
  const segs = [];
  let t = 0;
  for (let i = 0; i < n; i++) {
    const start = t + pauseFrac * total;
    const dur = kms[i] > 0 ? (kms[i] / (totalKm || 1)) * travelFrac * total : undrawSlot * total;
    segs.push({ start, end: start + dur });
    t = start + dur;
  }
  return { total, segs, restStart: t };
}

/** Where is playback at elapsed ms? */
export function progressAt(timing, elapsed) {
  const segs = timing.segs;
  if (!segs.length) return { hop: -1, t: 0, phase: 'done', done: true };
  if (elapsed >= timing.restStart) return { hop: segs.length - 1, t: 1, phase: 'rest', done: true };
  for (let i = 0; i < segs.length; i++) {
    if (elapsed < segs[i].start) return { hop: i, t: 0, phase: 'pause', done: false };
    if (elapsed < segs[i].end) {
      return { hop: i, t: (elapsed - segs[i].start) / (segs[i].end - segs[i].start), phase: 'travel', done: false };
    }
  }
  return { hop: segs.length - 1, t: 1, phase: 'rest', done: true };
}

/** Neighbourhood of an AS over observed adjacencies, up to `depth` hops. */
export function neighbourhood(edges, asn, depth = 1) {
  const adj = new Map();
  for (const [a, b] of edges) {
    if (!adj.has(a)) adj.set(a, []); if (!adj.has(b)) adj.set(b, []);
    adj.get(a).push(b); adj.get(b).push(a);
  }
  const seen = new Set([asn]);
  let frontier = [asn];
  for (let d = 0; d < depth; d++) {
    const next = [];
    for (const x of frontier) for (const y of adj.get(x) || []) if (!seen.has(y)) { seen.add(y); next.push(y); }
    frontier = next;
  }
  return seen;
}
