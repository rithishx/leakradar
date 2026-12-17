// Pure geometry helpers shared by both views. No DOM, no WebGL.
export const R_EARTH_KM = 6371;
export const toRad = d => d * Math.PI / 180;
export const toDeg = r => r * 180 / Math.PI;
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

/** Great-circle distance in km. a, b = [lat, lon]. */
export function haversineKm(a, b) {
  const [la1, lo1] = a.map(toRad), [la2, lo2] = b.map(toRad);
  const h = Math.sin((la2 - la1) / 2) ** 2 +
            Math.cos(la1) * Math.cos(la2) * Math.sin((lo2 - lo1) / 2) ** 2;
  return 2 * R_EARTH_KM * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Longitude of b moved by ±360 so it sits on the short side of a. */
export function unwrapLon(lon0, lon1) {
  let d = lon1 - lon0;
  while (d > 180) d -= 360;
  while (d < -180) d += 360;
  return lon0 + d;
}

/** Unit-sphere position. lon 0 faces +z, north is +y. */
export function vec3(lat, lon, r = 1) {
  const la = toRad(lat), lo = toRad(lon);
  return [r * Math.cos(la) * Math.sin(lo), r * Math.sin(la), r * Math.cos(la) * Math.cos(lo)];
}
export function latLonOf(v) {
  const r = Math.hypot(v[0], v[1], v[2]) || 1;
  return [toDeg(Math.asin(clamp(v[1] / r, -1, 1))), toDeg(Math.atan2(v[0], v[2]))];
}

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

/** Peak altitude (Earth radii) for a 3D arc: scaled to distance, capped. */
export function arcPeak(angleRad, scale = 0.32, cap = 0.11) {
  return clamp(scale * angleRad, 0.012, cap);
}

/**
 * Great-circle arc with a smooth altitude profile (zero at both endpoints).
 * Returns { pts: [[x,y,z]...], angle, coincident }.
 * Slerp works across the antimeridian without special casing.
 */
export function arc3D(a, b, n = 64, opts = {}) {
  const p = vec3(a[0], a[1]), q = vec3(b[0], b[1]);
  const angle = Math.acos(clamp(dot(p, q), -1, 1));
  if (angle < 1e-5) return { pts: [p, q], angle: 0, coincident: true };
  const peak = arcPeak(angle, opts.scale, opts.cap);
  const s = Math.sin(angle), pts = [];
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    const w1 = Math.sin((1 - t) * angle) / s, w2 = Math.sin(t * angle) / s;
    const h = 1 + (opts.base || 0) + peak * Math.sin(Math.PI * t);
    pts.push([(w1 * p[0] + w2 * q[0]) * h, (w1 * p[1] + w2 * q[1]) * h, (w1 * p[2] + w2 * q[2]) * h]);
  }
  return { pts, angle, coincident: false };
}

// --- 2D: curved schematic links in Web Mercator ------------------------------
const mercY = lat => Math.log(Math.tan(Math.PI / 4 + toRad(clamp(lat, -85, 85)) / 2));
const invMercY = y => toDeg(2 * Math.atan(Math.exp(y)) - Math.PI / 2);

/**
 * Quadratic curve between a and b ([lat, lon]) drawn in Mercator space,
 * bulging to the left of the direction of travel (north for eastward links,
 * like the references). Returns [[lon, lat], ...]; longitudes are unwrapped
 * so a link never crosses the whole map.
 */
export function curve2D(a, b, n = 40, bend = 0.18) {
  const x0 = toRad(a[1]), y0 = mercY(a[0]);
  const x1 = toRad(unwrapLon(a[1], b[1])), y1 = mercY(b[0]);
  const dx = x1 - x0, dy = y1 - y0, len = Math.hypot(dx, dy);
  if (len < 1e-9) return [[a[1], a[0]], [a[1], a[0]]];
  let nx = -dy / len, ny = dx / len;           // left normal
  if (dx < 0) { nx = -nx; ny = -ny; }          // keep bulge upward-ish both ways
  const cx = (x0 + x1) / 2 + nx * bend * len, cy = (y0 + y1) / 2 + ny * bend * len;
  const out = [];
  for (let i = 0; i <= n; i++) {
    const t = i / n, u = 1 - t;
    const x = u * u * x0 + 2 * u * t * cx + t * t * x1;
    const y = u * u * y0 + 2 * u * t * cy + t * t * y1;
    out.push([toDeg(x), invMercY(y)]);
  }
  return out;
}

// --- polyline utilities (screen or world space) -----------------------------
export function cumulative(pts) {
  const cum = [0];
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1], b = pts[i];
    let d = 0;
    for (let k = 0; k < a.length; k++) d += (b[k] - a[k]) ** 2;
    cum.push(cum[i - 1] + Math.sqrt(d));
  }
  return cum;
}

/** Point at distance d along a polyline with precomputed cumulative lengths. */
export function pointAt(pts, cum, d) {
  const L = cum[cum.length - 1];
  if (d <= 0) return pts[0].slice();
  if (d >= L) return pts[pts.length - 1].slice();
  let lo = 0, hi = cum.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (cum[m] < d) lo = m; else hi = m; }
  const t = (d - cum[lo]) / ((cum[hi] - cum[lo]) || 1);
  return pts[lo].map((v, k) => v + (pts[hi][k] - v) * t);
}

/** Sub-polyline between distances d0 and d1 (inclusive endpoints). */
export function slice(pts, cum, d0, d1) {
  const out = [pointAt(pts, cum, d0)];
  for (let i = 0; i < pts.length; i++) if (cum[i] > d0 && cum[i] < d1) out.push(pts[i]);
  out.push(pointAt(pts, cum, d1));
  return out;
}

/** Mapping between the 2D zoom level and the 3D camera altitude (Earth radii). */
export const zoomToAlt = z => 0.84 * Math.pow(2, 3.6 - z);
export const altToZoom = a => 3.6 - Math.log2(Math.max(1e-6, a) / 0.84);
