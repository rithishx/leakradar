// Laser overlay: one renderer for both views. Each view supplies screen-space
// geometry (projected every frame with occlusion), this draws beams, nodes,
// arrival rings and collision-free labels on a transparent 2D canvas.
import { COLORS } from './route.js';

const hexRgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const RGB = Object.fromEntries(Object.entries(COLORS).map(([k, v]) => [k, hexRgb(v)]));
const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${Math.max(0, Math.min(1, a))})`;
const mix = (a, b, t) => [0, 1, 2].map(i => Math.round(a[i] + (b[i] - a[i]) * t));
const WHITE = [255, 255, 255];

/** Point on a screen polyline at parameter u in [0,1] (samples are uniform in param). */
function at(pts, u) {
  const n = pts.length - 1;
  if (n <= 0) return pts[0];
  const f = Math.max(0, Math.min(1, u)) * n, i = Math.min(n - 1, Math.floor(f)), t = f - i;
  const a = pts[i], b = pts[i + 1];
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] && b[2]];
}

/** Stroke the visible runs of a polyline between params u0..u1. */
function strokeRange(ctx, pts, u0, u1) {
  if (u1 <= u0 || pts.length < 2) return;
  const n = pts.length - 1;
  const i0 = Math.floor(u0 * n), i1 = Math.ceil(u1 * n);
  let open = false;
  ctx.beginPath();
  for (let i = i0; i <= i1; i++) {
    const p = i === i0 ? at(pts, u0) : i === i1 ? at(pts, u1) : pts[i];
    const vis = i === i0 ? pts[Math.min(n, i0)][2] : i === i1 ? pts[Math.min(n, i1)][2] : p[2];
    if (!vis) { open = false; continue; }
    if (!open) { ctx.moveTo(p[0], p[1]); open = true; } else ctx.lineTo(p[0], p[1]);
  }
  ctx.stroke();
}

export class LaserOverlay {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.dpr = 1;
    this.lastLabels = [];   // what was drawn last frame (for tests and hit-testing)
  }

  resize(w, h, dpr) {
    this.dpr = dpr;
    this.canvas.width = Math.round(w * dpr); this.canvas.height = Math.round(h * dpr);
    this.canvas.style.width = w + 'px'; this.canvas.style.height = h + 'px';
    this.w = w; this.h = h;
  }

  clear() { this.ctx.setTransform(1, 0, 0, 1, 0, 0); this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height); this.lastLabels = []; }

  /**
   * frame: {
   *   segs:  [{ kind, pts: [[x,y,vis]...] }]  (one per hop; empty pts if not drawable)
   *   nodes: [{ x, y, vis, kind, role, name, sub, ring?: [[x,y,vis]...] }]
   *   prog:  { hop, t, phase, done }, reduced, withdraw (0..1), arrivals: [{ hop, age }]
   *   cities: [{ x, y, text, pri }], prefs, mode
   * }
   */
  draw(frame) {
    const { ctx, dpr } = this;
    const P = frame.prefs;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, this.w, this.h);
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';

    // ---- labels: reserve route labels first, cities fill the gaps --------
    const boxes = [];
    const routeLabels = [];
    for (const n of frame.nodes) if (n.vis) boxes.push([n.x - 14, n.y - 14, n.x + 14, n.y + 14]);
    if (P.labels) {
      for (const n of frame.nodes) {
        if (!n.vis || !n.name) continue;
        const placed = this._placeNodeLabel(n, boxes);
        if (placed) routeLabels.push(placed);
      }
    }
    const cityLabels = [];
    if (P.labels && frame.cities) {
      ctx.font = '500 12px Inter, system-ui, sans-serif';
      for (const c of frame.cities) {
        const w = ctx.measureText(c.text).width;
        const box = [c.x - w / 2 - 4, c.y - 8, c.x + w / 2 + 4, c.y + 9];
        if (frame.nodes.some(n => n.vis && Math.hypot(n.x - c.x, n.y - c.y) < 34)) continue;
        if (box[2] < 0 || box[0] > this.w || box[3] < 0 || box[1] > this.h) continue;
        if (boxes.some(b => overlap(b, box))) continue;
        boxes.push(box); cityLabels.push(c);
      }
    }
    // city labels sit under everything
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.font = '500 12px Inter, system-ui, sans-serif';
    for (const c of cityLabels) {
      ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(248,250,252,0.9)'; ctx.strokeText(c.text, c.x, c.y);
      ctx.fillStyle = rgba(RGB.muted, 0.82 * P.brightness); ctx.fillText(c.text, c.x, c.y);
    }

    // ---- live pulses (overview) -----------------------------------------
    if (frame.flow && frame.flow.length) this._drawFlow(frame.flow, P);

    // ---- beams ----------------------------------------------------------
    const { hop, t, phase, done } = frame.prog;
    const glow = P.glow, thick = P.thickness, bright = P.brightness, tailLen = P.tail;
    frame.segs.forEach((s, i) => {
      if (!s.pts || s.pts.length < 2) return;
      let col = s.kind === 'suspect' ? RGB.suspect : s.kind === 'unknown' ? RGB.unknown : RGB.announce;
      if (frame.withdraw > 0) col = mix(col, RGB.withdraw, frame.withdraw);
      const lit = frame.reduced || done || i < hop || (i === hop && phase === 'rest');
      const active = !frame.reduced && !done && i === hop && phase === 'travel';

      // dim continuous track
      ctx.globalCompositeOperation = 'source-over';
      if (s.kind === 'unknown') ctx.setLineDash([3, 4]); else ctx.setLineDash([]);
      ctx.strokeStyle = rgba(col, 0.30 * bright);
      ctx.lineWidth = 1.25 * thick;
      strokeRange(ctx, s.pts, 0, 1);
      ctx.setLineDash([]);

      const upto = lit ? 1 : active ? t : 0;
      if (upto <= 0) return;
      const fade = 1 - 0.45 * frame.withdraw;
      // lit section with a gentle glow
      ctx.strokeStyle = rgba(col, 0.10 * glow * fade); ctx.lineWidth = 7 * thick * glow;
      strokeRange(ctx, s.pts, 0, upto);
      ctx.strokeStyle = rgba(col, 0.92 * bright * fade); ctx.lineWidth = 1.8 * thick;
      strokeRange(ctx, s.pts, 0, upto);

      if (!active) return;
      // tapered tail: colour -> white towards the head, widening and brightening
      const u1 = t, u0 = Math.max(0, t - tailLen), N = 18;
      for (let k = 0; k < N; k++) {
        const a = u0 + (u1 - u0) * k / N, b = u0 + (u1 - u0) * (k + 1) / N, f = (k + 1) / N;
        ctx.strokeStyle = rgba(col, 0.09 * f * glow); ctx.lineWidth = (5 + 7 * f) * thick * glow;
        strokeRange(ctx, s.pts, a, b);
      }
      for (let k = 0; k < N; k++) {
        const a = u0 + (u1 - u0) * k / N, b = u0 + (u1 - u0) * (k + 1) / N, f = (k + 1) / N;
        ctx.strokeStyle = rgba(mix(col, WHITE, 0.3 * Math.pow(f, 3)), (0.25 + 0.75 * f) * bright);
        ctx.lineWidth = (1.4 + 1.6 * f) * thick;
        strokeRange(ctx, s.pts, a, b);
      }
      // head: soft bloom + white core
      const hp = at(s.pts, t);
      const vis = s.pts[Math.min(s.pts.length - 1, Math.round(t * (s.pts.length - 1)))][2];
      if (vis) {
        const g = ctx.createRadialGradient(hp[0], hp[1], 0, hp[0], hp[1], 11 * glow);
        g.addColorStop(0, rgba(col, 0.30 * glow)); g.addColorStop(1, rgba(col, 0));
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(hp[0], hp[1], 11 * glow, 0, 7); ctx.fill();
        ctx.fillStyle = '#ffffff'; ctx.beginPath(); ctx.arc(hp[0], hp[1], 2.8 * thick, 0, 7); ctx.fill();
        ctx.strokeStyle = rgba(col, 1); ctx.lineWidth = 1.4; ctx.stroke();
      }
    });
    ctx.globalCompositeOperation = 'source-over';

    // ---- arrival rings ----------------------------------------------------
    if (!frame.reduced) for (const r of frame.arrivals) {
      const n = frame.nodes[r.hop + 1];
      if (!n || !n.vis) continue;
      const a = Math.min(1, r.age / 900);
      const col = n.kind === 'suspect' ? RGB.suspect : RGB.announce;
      const rad = 6 + 22 * a;
      const g = ctx.createRadialGradient(n.x, n.y, 0, n.x, n.y, 26);
      g.addColorStop(0, rgba(col, 0.14 * (1 - a) * glow)); g.addColorStop(1, rgba(col, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(n.x, n.y, 26, 0, 7); ctx.fill();
      ctx.strokeStyle = rgba(col, 0.6 * Math.pow(1 - a, 1.5)); ctx.lineWidth = 1.3;
      if (n.ring) this._ellipse(n, rad / 7); else { ctx.beginPath(); ctx.arc(n.x, n.y, rad, 0, 7); }
      ctx.stroke();
    }

    // ---- nodes ------------------------------------------------------------
    const ns = P.nodeSize;
    for (const n of frame.nodes) {
      if (!n.vis) continue;
      let col = n.kind === 'suspect' ? RGB.suspect : n.kind === 'unknown' ? RGB.unknown : RGB.announce;
      if (frame.withdraw > 0) col = mix(col, RGB.withdraw, frame.withdraw);
      if (n.ring) {                                   // 3D: rings lying on the surface
        ctx.strokeStyle = rgba(col, 0.45); ctx.lineWidth = 1;
        this._ellipse(n, 1.9 * ns); ctx.stroke();
        ctx.strokeStyle = rgba(col, 0.95); ctx.lineWidth = 1.6;
        this._ellipse(n, 1.0 * ns); ctx.stroke();
        ctx.fillStyle = rgba(col, 0.16); ctx.fill();
        ctx.fillStyle = '#ffffff'; ctx.beginPath(); ctx.arc(n.x, n.y, 2.4 * ns, 0, 7); ctx.fill();
        ctx.strokeStyle = rgba(col, 0.95); ctx.lineWidth = 1.2; ctx.stroke();
      } else {                                        // 2D: ring, dark gap, filled core
        ctx.fillStyle = rgba(col, 0.14); ctx.beginPath(); ctx.arc(n.x, n.y, 9 * ns, 0, 7); ctx.fill();
        ctx.strokeStyle = rgba(col, 0.95); ctx.lineWidth = 1.6;
        ctx.beginPath(); ctx.arc(n.x, n.y, 7 * ns, 0, 7); ctx.stroke();
        ctx.fillStyle = '#ffffff'; ctx.beginPath(); ctx.arc(n.x, n.y, 5.6 * ns, 0, 7); ctx.fill();
        ctx.fillStyle = rgba(col, 1); ctx.beginPath(); ctx.arc(n.x, n.y, 4 * ns, 0, 7); ctx.fill();
      }
    }

    // ---- route labels on top --------------------------------------------
    for (const L of routeLabels) this._drawNodeLabel(L);
    this.lastLabels = routeLabels.map(l => l.text).concat(cityLabels.map(c => c.text));
  }

  _ellipse(n, scale) {
    const { ctx } = this;
    ctx.beginPath();
    n.ring.forEach((p, i) => {
      const x = n.x + (p[0] - n.x) * scale, y = n.y + (p[1] - n.y) * scale;
      i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
    });
    ctx.closePath();
  }

  /** Moving pulses: a tail that brightens towards a glowing head. */
  _drawFlow(list, P) {
    const ctx = this.ctx, bright = P.brightness, thick = P.thickness, glow = P.glow;
    ctx.save();
    ctx.globalCompositeOperation = 'source-over';
    ctx.setLineDash([]);
    for (const f of list) {
      const pts = f.pts, n = pts.length;
      if (n < 2 || f.a <= 0.01) continue;
      const col = f.kind === 'suspect' ? RGB.suspect : RGB.announce;
      for (let i = 1; i < n; i++) {
        const p = pts[i - 1], q = pts[i];
        if (!p[2] || !q[2]) continue;
        const k = i / (n - 1);
        ctx.strokeStyle = rgba(col, f.a * k * 0.85 * bright);
        ctx.lineWidth = f.w * (0.45 + 0.55 * k) * thick;
        ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.stroke();
      }
      const h = pts[n - 1];
      if (!h[2]) continue;
      ctx.fillStyle = rgba(col, 0.16 * f.a * glow);
      ctx.beginPath(); ctx.arc(h[0], h[1], f.r * 2.8, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = rgba(WHITE, f.a);
      ctx.beginPath(); ctx.arc(h[0], h[1], f.r, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = rgba(col, f.a * bright); ctx.lineWidth = 1; ctx.stroke();
    }
    ctx.restore();
  }

  _placeNodeLabel(n, boxes) {
    const { ctx } = this;
    ctx.font = '650 15px Inter, system-ui, sans-serif';
    const w1 = ctx.measureText(n.name).width;
    ctx.font = '500 11px "JetBrains Mono", ui-monospace, Menlo, monospace';
    const w2 = n.sub ? ctx.measureText(n.sub).width : 0;
    const w = Math.max(w1, w2), h = n.sub ? 32 : 18;
    const off = 12;
    const cands = [
      ['below', n.x - w / 2, n.y + off],
      ['above', n.x - w / 2, n.y - off - h],
      ['right', n.x + off, n.y - h / 2],
      ['left', n.x - off - w, n.y - h / 2],
    ];
    let best = null, bestOv = Infinity;
    for (const [pos, x, y] of cands) {
      const box = [x - 3, y - 2, x + w + 3, y + h + 2];
      const ov = boxes.reduce((s, b) => s + area(b, box), 0);
      if (ov < bestOv) { best = { pos, x, y, w, h, box }; bestOv = ov; if (ov === 0) break; }
    }
    boxes.push(best.box);
    return { ...best, name: n.name, sub: n.sub, text: n.name + (n.sub ? ' ' + n.sub : '') };
  }

  _drawNodeLabel(L) {
    const { ctx } = this;
    const cx = L.pos === 'right' ? L.x : L.pos === 'left' ? L.x + L.w : L.x + L.w / 2;
    ctx.textAlign = L.pos === 'right' ? 'left' : L.pos === 'left' ? 'right' : 'center';
    ctx.textBaseline = 'top';
    const lines = L.pos === 'above' && L.sub
      ? [['sub', L.y], ['name', L.y + 13]]
      : [['name', L.y], ['sub', L.y + 19]];
    for (const [k, y] of lines) {
      if (k === 'sub' && !L.sub) continue;
      ctx.font = k === 'name' ? '650 15px Inter, system-ui, sans-serif'
                              : '500 11px "JetBrains Mono", ui-monospace, Menlo, monospace';
      const txt = k === 'name' ? L.name : L.sub;
      ctx.lineWidth = 4; ctx.strokeStyle = 'rgba(248,250,252,0.92)'; ctx.strokeText(txt, cx, y);
      ctx.fillStyle = k === 'name' ? COLORS.text : COLORS.muted; ctx.fillText(txt, cx, y);
    }
  }
}

function overlap(a, b) { return a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1]; }
function area(a, b) {
  const w = Math.min(a[2], b[2]) - Math.max(a[0], b[0]), h = Math.min(a[3], b[3]) - Math.max(a[1], b[1]);
  return w > 0 && h > 0 ? w * h : 0;
}
