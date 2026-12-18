// Moving pulses for the live overview: cyan along the busiest announcement links (in the
// direction announcements travel), red along each suspected leak (leaker -> neighbour).
// Views own the geometry (curves / arcs per item); this owns timing and spawning only.

const TAIL = { a: 0.2, l: 0.28 };          // tail length, as a fraction of the link
const SAMPLES = 4;                          // points per pulse (tail ... head)

export class Flow {
  /**
   * budget: cyan pulses started per second across all links; max: pulses alive at once.
   */
  constructor({ budget = 140, max = 520, rand = Math.random } = {}) {
    this.budget = budget; this.max = max; this.rand = rand;
    this.lists = { a: [], l: [] };          // items per list, same order as the views' geometry
    this.pulses = [];                       // { list, key, i, t0, dur, rev }
    this.on = { a: true, l: true };
    this.dim = false;
  }

  /**
   * a: [{ key, km, perMin, share }]  share = fraction going a -> b, null if unknown
   * l: [{ key, km, s }]              s = score 0..100, always a -> b
   */
  set(list, items) {
    items = items || [];
    if (list === 'a') {
      const raw = items.map(it => Math.pow(Math.max(0.1, it.perMin || 0), 0.6));
      const sum = raw.reduce((x, y) => x + y, 0) || 1;
      items.forEach((it, i) => { it.rate = this.budget * raw[i] / sum; });
    } else {
      items.forEach(it => { it.rate = 0.15 + 0.6 * Math.min(1, (it.s || 0) / 60); });
    }
    items.forEach(it => { it.dur = Math.min(3.2, Math.max(0.9, 0.8 + (it.km || 0) / 3000)) * 1000; });
    this.lists[list] = items;
    const index = new Map(items.map((it, i) => [it.key, i]));      // pulses follow their link
    this.pulses = this.pulses.filter(p => {
      if (p.list !== list) return true;
      const i = index.get(p.key);
      if (i == null) return false;
      p.i = i; return true;
    });
  }

  enable(list, on) {
    this.on[list] = on;
    if (!on) this.pulses = this.pulses.filter(p => p.list !== list);
  }

  get alive() { return this.pulses.length > 0; }

  tick(now, dt, spawn = true) {
    const tl = p => (now - p.t0) / p.dur > 1 + TAIL[p.list];
    this.pulses = this.pulses.filter(p => !tl(p));
    if (!spawn || this.dim || dt <= 0) return;
    const sec = Math.min(dt, 100) / 1000;
    for (const list of ['l', 'a']) {
      if (!this.on[list]) continue;
      const items = this.lists[list];
      for (let i = 0; i < items.length; i++) {
        if (this.pulses.length >= this.max) return;
        const it = items[i];
        if (this.rand() >= it.rate * sec) continue;
        // each pulse picks its direction with the link's measured share (50/50 when unknown)
        const rev = list === 'a' ? this.rand() >= (it.share == null ? 0.5 : it.share) : false;
        this.pulses.push({ list, key: it.key, i, t0: now - this.rand() * 16, dur: it.dur, rev });
      }
    }
  }

  /** Screen geometry for the overlay. pointsAt(list, i, us) -> [[x, y, vis], ...] or null. */
  screen(now, pointsAt) {
    const out = [];
    for (const p of this.pulses) {
      const tail = TAIL[p.list];
      const uh = (now - p.t0) / p.dur * (1 + tail);
      const head = Math.min(1, uh), back = Math.max(0, uh - tail);
      if (head <= back) continue;
      const us = [];
      for (let k = 0; k < SAMPLES; k++) {
        const u = back + (head - back) * k / (SAMPLES - 1);
        us.push(p.rev ? 1 - u : u);
      }
      const pts = pointsAt(p.list, p.i, us);
      if (!pts) continue;
      const fade = Math.min(1, uh * 8, (1 + tail - uh) / tail * 1.5);
      const it = this.lists[p.list][p.i];
      const leak = p.list === 'l';
      const strength = leak ? 0.65 + 0.35 * Math.min(1, (it.s || 0) / 60) : 0.45 + 0.55 * Math.min(1, it.rate / 1.5);
      out.push({ pts, kind: leak ? 'suspect' : 'announce', a: fade * strength * (this.dim ? 0.3 : 1),
                 r: leak ? 3 : 2, w: leak ? 2.8 : 1.8 });
    }
    return out;
  }
}

/** Point at parameter u along a polyline of samples uniform in parameter (any dimension). */
export function along(pts, u) {
  const n = pts.length - 1;
  if (n <= 0) return pts[0];
  const f = Math.max(0, Math.min(1, u)) * n, i = Math.min(n - 1, Math.floor(f)), t = f - i;
  const a = pts[i], b = pts[i + 1];
  return a.map((x, d) => x + (b[d] - x) * t);
}
