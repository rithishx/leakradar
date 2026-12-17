// 3D "Orbital Earth" view: a real sphere in geographic coordinates (Three.js).
import * as THREE from '../vendor/three.module.min.js';
import { vec3, arc3D, toRad, latLonOf } from './geo.js';
import { COLORS } from './route.js';

export const EUROPE_CAM = { lat: 45.5, lon: 13.5, alt: 0.62, tilt: 56, heading: -4 };
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const ease = t => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

export class View3D {
  constructor(el, data) {
    this.el = el;
    this.data = data;
    this.cam = { ...EUROPE_CAM };
    this.route = null;
    this.routeGeom = [];
    this.inputHandlers = new Set();
    this.anim = null;
    this.drift = false;
    this.ready = false;
  }

  onInput(fn) { this.inputHandlers.add(fn); return () => this.inputHandlers.delete(fn); }
  _input() { this.inputHandlers.forEach(f => f()); }

  init(quality = 1.5) {
    const W = this.el.clientWidth || 800, H = this.el.clientHeight || 600;
    const r = this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: 'high-performance' });
    r.setPixelRatio(Math.min(window.devicePixelRatio || 1, quality));
    r.setSize(W, H, false);
    r.setClearColor(0x02060d, 1);
    r.domElement.className = 'gl';
    r.domElement.setAttribute('aria-hidden', 'true');
    this.el.prepend(r.domElement);
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(40, W / H, 0.005, 200);

    this._buildEarth();
    this._buildBorders();
    this._buildLights();
    this._buildTopology();
    this._buildAtmosphere();
    this._buildStars();
    this._bindInput(r.domElement);
    this._applyCamera();
    this.ready = true;
  }

  // ---- scene ---------------------------------------------------------------
  _drawBase() {
    const c = document.createElement('canvas'); c.width = 4096; c.height = 2048;
    const g = c.getContext('2d');
    g.fillStyle = '#03101f'; g.fillRect(0, 0, c.width, c.height);
    g.fillStyle = '#123a60';
    this._eachRing((ring, poly) => {
      if (poly) g.beginPath();
      ring.forEach(([lon, lat], i) => {
        const x = (lon + 180) / 360 * c.width, y = (90 - lat) / 180 * c.height;
        i ? g.lineTo(x, y) : g.moveTo(x, y);
      });
      g.closePath();
    }, () => g.fill('evenodd'));
    return c;
  }
  _eachRing(fn, endPoly) {
    for (const f of this.data.countries.features) {
      const geom = f.geometry;
      const polys = geom.type === 'Polygon' ? [geom.coordinates] : geom.coordinates;
      for (const poly of polys) { poly.forEach((ring, k) => fn(ring, k === 0)); endPoly && endPoly(); }
    }
  }

  _buildEarth() {
    const base = new THREE.CanvasTexture(this._drawBase());
    base.colorSpace = THREE.SRGBColorSpace;
    base.minFilter = THREE.LinearFilter; base.generateMipmaps = false;
    base.anisotropy = this.renderer.capabilities.getMaxAnisotropy();
    this.impactCanvas = document.createElement('canvas');
    this.impactCanvas.width = 2048; this.impactCanvas.height = 1024;
    const impact = this.impactTex = new THREE.CanvasTexture(this.impactCanvas);
    impact.colorSpace = THREE.SRGBColorSpace;
    impact.minFilter = THREE.LinearFilter; impact.generateMipmaps = false;
    this.earthMat = new THREE.ShaderMaterial({
      uniforms: { baseTex: { value: base }, impactTex: { value: impact }, impactOpacity: { value: 0.55 },
                  camPos: { value: new THREE.Vector3() } },
      vertexShader: `
        varying vec3 vPos;
        void main(){ vPos = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
      fragmentShader: `
        uniform sampler2D baseTex; uniform sampler2D impactTex; uniform float impactOpacity; uniform vec3 camPos;
        varying vec3 vPos;
        void main(){
          vec3 p = normalize(vPos);
          float lat = asin(clamp(p.y,-1.0,1.0)); float lon = atan(p.x, p.z);
          vec2 uv = vec2(lon / 6.2831853 + 0.5, lat / 3.1415927 + 0.5);
          vec3 col = texture2D(baseTex, uv).rgb;
          vec4 imp = texture2D(impactTex, uv);
          col = mix(col, imp.rgb, imp.a * impactOpacity);
          vec3 V = normalize(camPos - p);
          float ndv = max(dot(p, V), 0.0);
          col *= 0.42 + 0.78 * pow(ndv, 0.55);
          col += vec3(0.03, 0.10, 0.24) * pow(1.0 - ndv, 2.5);
          gl_FragColor = vec4(col, 1.0);
          #include <colorspace_fragment>
        }`,
    });
    this.earth = new THREE.Mesh(new THREE.SphereGeometry(1, 160, 112), this.earthMat);
    this.scene.add(this.earth);
  }

  _buildBorders() {
    const pos = [];
    this._eachRing(ring => {
      for (let i = 1; i < ring.length; i++) {
        pos.push(...vec3(ring[i - 1][1], ring[i - 1][0], 1.0007), ...vec3(ring[i][1], ring[i][0], 1.0007));
      }
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    this.borders = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color: 0x3b6688, transparent: true, opacity: 0.55 }));
    this.scene.add(this.borders);
  }

  _buildLights() {
    const pos = [], size = [];
    for (const [, , lat, lon, pop] of this.data.places) {
      if (pop < 20000) continue;
      pos.push(...vec3(lat, lon, 1.0012));
      size.push(Math.min(7.5, 1.2 + Math.log10(pop / 10000) * 1.9));
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute('size', new THREE.Float32BufferAttribute(size, 1));
    this.lightsMat = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      uniforms: { intensity: { value: 1 }, pr: { value: this.renderer.getPixelRatio() } },
      vertexShader: `
        attribute float size; uniform float pr; varying float vFade;
        void main(){ vec4 mv = modelViewMatrix * vec4(position,1.0);
          vec3 n = normalize(position); vec3 toCam = normalize(cameraPosition - position);
          vFade = smoothstep(0.0, 0.25, dot(n, toCam));
          gl_PointSize = size * pr * clamp(1.6 / -mv.z, 0.6, 2.2); gl_Position = projectionMatrix * mv; }`,
      fragmentShader: `
        uniform float intensity; varying float vFade;
        void main(){ vec2 d = gl_PointCoord - 0.5; float r = length(d);
          float a = smoothstep(0.5, 0.0, r); a = a * a;
          gl_FragColor = vec4(vec3(1.0, 0.86, 0.62) * a * 0.75 * intensity * vFade, 1.0); }`,
    });
    this.lights = new THREE.Points(g, this.lightsMat);
    this.scene.add(this.lights);
  }

  _buildTopology() {
    const asPos = this.data.asPos, pos = [], col = [], keys = [];
    const base = new THREE.Color(COLORS.link);
    for (const [a, b] of this.data.bgEdges) {
      if (!asPos[a] || !asPos[b]) continue;
      const arc = arc3D(asPos[a], asPos[b], 12, { scale: 0.22, cap: 0.04, base: 0.0015 });
      if (arc.coincident) continue;
      for (let i = 1; i < arc.pts.length; i++) {
        pos.push(...arc.pts[i - 1], ...arc.pts[i]);
        col.push(base.r, base.g, base.b, base.r, base.g, base.b);
        keys.push(a, b);
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
    this.linkKeys = keys;
    this.links = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.5 }));
    this.scene.add(this.links);

    const np = [];
    for (const p of Object.values(asPos)) np.push(...vec3(p[0], p[1], 1.0015));
    const ng = new THREE.BufferGeometry();
    ng.setAttribute('position', new THREE.Float32BufferAttribute(np, 3));
    this.nodes = new THREE.Points(ng, new THREE.PointsMaterial({ color: COLORS.node, size: 2.4, sizeAttenuation: false,
                                                                  transparent: true, opacity: 0.75 }));
    this.scene.add(this.nodes);
  }

  _buildAtmosphere() {
    this.atmoMat = new THREE.ShaderMaterial({
      transparent: true, side: THREE.BackSide, blending: THREE.AdditiveBlending, depthWrite: false,
      uniforms: { strength: { value: 1 } },
      vertexShader: `varying vec3 vN; varying vec3 vV;
        void main(){ vec4 mv = modelViewMatrix * vec4(position,1.0); vN = normalize(normalMatrix * normal); vV = normalize(-mv.xyz);
          gl_Position = projectionMatrix * mv; }`,
      fragmentShader: `uniform float strength; varying vec3 vN; varying vec3 vV;
        void main(){ float f = 1.0 - abs(dot(vN, vV)); float a = pow(f, 9.0) * 2.4 + pow(f, 22.0) * 3.0;
          gl_FragColor = vec4(vec3(0.24, 0.56, 1.0) * a * strength, 1.0); }`,
    });
    this.atmo = new THREE.Mesh(new THREE.SphereGeometry(1.028, 96, 64), this.atmoMat);
    this.scene.add(this.atmo);
  }

  _buildStars() {
    let s = 7; const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647);
    const pos = [];
    for (let i = 0; i < 2200; i++) {
      const u = rnd() * 2 - 1, th = rnd() * Math.PI * 2, rr = Math.sqrt(1 - u * u);
      pos.push(rr * Math.cos(th) * 60, u * 60, rr * Math.sin(th) * 60);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    this.stars = new THREE.Points(g, new THREE.PointsMaterial({ color: 0xb8c8e0, size: 1.1, sizeAttenuation: false,
                                                                transparent: true, opacity: 0.55 }));
    this.scene.add(this.stars);
  }

  // ---- data hooks ------------------------------------------------------------
  setRoute(route) {
    this.route = route;
    this.routeGeom = route ? route.segs.map(s => (s.drawable && !s.coincident ? arc3D(s.a, s.b, 64).pts : null)) : [];
  }

  setImpact(values) {
    const c = this.impactCanvas, g = c.getContext('2d');
    g.clearRect(0, 0, c.width, c.height);
    if (!values) { this.impactTex.needsUpdate = true; return; }
    const stops = [[0, [0x14, 0x32, 0x4b]], [15, [0x18, 0x47, 0x6a]], [35, [0x1f, 0x6a, 0x8c]],
                   [60, [0x2a, 0x95, 0xb0]], [100, [0x46, 0xc9, 0xd8]]];
    const colorFor = v => {
      let i = 0; while (i < stops.length - 2 && v > stops[i + 1][0]) i++;
      const [v0, c0] = stops[i], [v1, c1] = stops[i + 1], t = Math.max(0, Math.min(1, (v - v0) / (v1 - v0)));
      return `rgb(${c0.map((x, k) => Math.round(x + (c1[k] - x) * t)).join(',')})`;
    };
    for (const f of this.data.countries.features) {
      const v = values[f.properties.cc];
      if (v == null) continue;
      g.fillStyle = colorFor(v);
      const geom = f.geometry, polys = geom.type === 'Polygon' ? [geom.coordinates] : geom.coordinates;
      for (const poly of polys) {
        g.beginPath();
        for (const ring of poly) ring.forEach(([lon, lat], i) => {
          const x = (lon + 180) / 360 * c.width, y = (90 - lat) / 180 * c.height;
          i ? g.lineTo(x, y) : g.moveTo(x, y);
        });
        g.fill('evenodd');
      }
    }
    this.impactTex.needsUpdate = true;
  }

  setFocus(asnSet) {
    const attr = this.links.geometry.getAttribute('color');
    const base = new THREE.Color(COLORS.link), hi = new THREE.Color('#5d93b8'), dim = new THREE.Color('#0d1d2c');
    for (let i = 0; i < this.linkKeys.length; i += 2) {
      const a = this.linkKeys[i], b = this.linkKeys[i + 1];
      const c = !asnSet ? base : (asnSet.has(a) && asnSet.has(b) ? hi : dim);
      const k = i;   // two vertices per key pair
      attr.setXYZ(k, c.r, c.g, c.b); attr.setXYZ(k + 1, c.r, c.g, c.b);
    }
    attr.needsUpdate = true;
  }

  setPrefs(p) {
    this.links.visible = p.links; this.nodes.visible = p.topology;
    this.borders.visible = p.borders;
    this.lights.visible = p.nightLights;
    this.lightsMat.uniforms.intensity.value = 0.9 * p.brightness;
    this.atmo.visible = p.atmosphere;
    this.earthMat.uniforms.impactOpacity.value = p.impact ? p.impactOpacity : 0;
    this.drift = p.drift;
  }

  // ---- camera ------------------------------------------------------------
  _applyCamera() {
    const { lat, lon, alt, tilt, heading } = this.cam;
    const T = new THREE.Vector3(...vec3(lat, lon));
    const U = T.clone().normalize();
    const E = new THREE.Vector3(U.z, 0, -U.x).normalize();
    const N = new THREE.Vector3().crossVectors(U, E).normalize();
    const h = toRad(heading), tl = toRad(tilt);
    const F = N.clone().multiplyScalar(Math.cos(h)).add(E.clone().multiplyScalar(Math.sin(h)));
    const pos = T.clone().add(U.clone().multiplyScalar(alt * Math.cos(tl))).sub(F.clone().multiplyScalar(alt * Math.sin(tl)));
    this.camera.position.copy(pos);
    this.camera.up.copy(U.clone().multiplyScalar(Math.sin(tl)).add(F.clone().multiplyScalar(Math.cos(tl))).normalize());
    // aim a little above the target so the horizon sits in the upper third
    const aim = T.clone().add(F.clone().multiplyScalar(alt * 0.18));
    this.camera.lookAt(aim);
    this.camera.updateMatrixWorld();
    this.earthMat.uniforms.camPos.value.copy(pos);
    this.moved = true;
  }

  getView() { return { lat: this.cam.lat, lon: this.cam.lon, zoom: 3.6 - Math.log2(this.cam.alt / 0.62) + 0.15 }; }
  setView(v, duration = 0) {
    const alt = 0.62 * Math.pow(2, 3.75 - v.zoom);
    this.animateTo({ lat: clamp(v.lat - 5 * Math.min(1, alt), -80, 80), lon: v.lon, alt: clamp(alt, 0.07, 4.5) }, duration);
  }
  animateTo(target, duration = 800) {
    const from = { ...this.cam }, to = { ...this.cam, ...target };
    let dl = to.lon - from.lon; while (dl > 180) dl -= 360; while (dl < -180) dl += 360; to.lon = from.lon + dl;
    if (!duration) { this.cam = to; this._applyCamera(); return; }
    this.anim = { from, to, t0: performance.now(), dur: duration };
  }
  zoomBy(d) { this.animateTo({ alt: clamp(this.cam.alt * Math.pow(2, -d), 0.07, 4.5) }, 250); }
  resetEurope(reduced) { this.animateTo({ ...EUROPE_CAM }, reduced ? 0 : 900); }
  fitRoute(route, reduced) {
    const pts = route.hops.filter(h => h.pos).map(h => vec3(h.pos[0], h.pos[1]));
    if (!pts.length) return;
    const c = pts.reduce((s, p) => [s[0] + p[0], s[1] + p[1], s[2] + p[2]], [0, 0, 0]);
    const [lat, lon] = latLonOf(c);
    const cn = new THREE.Vector3(...c).normalize();
    const spread = Math.max(...pts.map(p => Math.acos(clamp(cn.dot(new THREE.Vector3(...p)), -1, 1))));
    const alt = clamp(spread * 2.3 + 0.12, 0.12, 3.2);
    this.animateTo({ lat: lat - 6 * Math.min(1, alt), lon, alt, tilt: alt > 1.6 ? 25 : EUROPE_CAM.tilt }, reduced ? 0 : 900);
  }

  _bindInput(dom) {
    let drag = null;
    const pt = new Map();
    dom.style.touchAction = 'none';
    dom.addEventListener('contextmenu', e => e.preventDefault());
    dom.addEventListener('pointerdown', e => {
      dom.setPointerCapture(e.pointerId); pt.set(e.pointerId, [e.clientX, e.clientY]);
      drag = { x: e.clientX, y: e.clientY, rot: e.button === 2 || e.ctrlKey || e.shiftKey, moved: 0,
               pinch: pt.size === 2 ? this._pinchDist(pt) : null };
      this.anim = null; this._input();
    });
    dom.addEventListener('pointermove', e => {
      if (!drag) return;
      pt.set(e.pointerId, [e.clientX, e.clientY]);
      if (pt.size === 2) {
        const d = this._pinchDist(pt);
        if (drag.pinch) this.cam.alt = clamp(this.cam.alt * drag.pinch / d, 0.07, 4.5);
        drag.pinch = d; this._applyCamera(); return;
      }
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag.x = e.clientX; drag.y = e.clientY; drag.moved += Math.abs(dx) + Math.abs(dy);
      if (drag.rot) {
        this.cam.heading += dx * 0.3;
        this.cam.tilt = clamp(this.cam.tilt - dy * 0.25, 0, 72);
      } else {
        const k = this.cam.alt * 0.0021;
        const h = toRad(this.cam.heading);
        const fwd = dy * k, side = -dx * k;
        // move the target along the ground, relative to the camera heading
        this.cam.lat = clamp(this.cam.lat + (fwd * Math.cos(h) - side * Math.sin(h)) * 57.3, -82, 82);
        const coslat = Math.max(0.2, Math.cos(toRad(this.cam.lat)));
        this.cam.lon += (fwd * Math.sin(h) + side * Math.cos(h)) * 57.3 / coslat;
      }
      this._applyCamera();
    });
    const up = e => {
      pt.delete(e.pointerId);
      if (drag && drag.moved < 4 && this.onPick) this.onPick(e.offsetX, e.offsetY);
      if (!pt.size) drag = null;
    };
    dom.addEventListener('pointerup', up); dom.addEventListener('pointercancel', up);
    dom.addEventListener('wheel', e => {
      e.preventDefault(); this.anim = null; this._input();
      this.cam.alt = clamp(this.cam.alt * Math.exp(e.deltaY * 0.0012), 0.07, 4.5);
      this._applyCamera();
    }, { passive: false });
  }
  _pinchDist(pt) { const [a, b] = [...pt.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]) || 1; }

  /** Pick the country under a screen point (for the impact ranking panel). */
  pickLatLon(x, y) {
    const W = this.el.clientWidth, H = this.el.clientHeight;
    const ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(x / W * 2 - 1, -(y / H) * 2 + 1), this.camera);
    const hit = ray.intersectObject(this.earth)[0];
    return hit ? latLonOf([hit.point.x, hit.point.y, hit.point.z]) : null;
  }

  // ---- per-frame ---------------------------------------------------------
  update(now, dt) {
    if (this.anim) {
      const a = this.anim, t = Math.min(1, (now - a.t0) / a.dur), e = ease(t);
      for (const k of ['lat', 'lon', 'alt', 'tilt', 'heading']) this.cam[k] = a.from[k] + (a.to[k] - a.from[k]) * e;
      this._applyCamera();
      if (t >= 1) this.anim = null;
    } else if (this.drift) {
      this.cam.lon += dt * 0.0011; this.cam.heading += dt * 0.0006; this._applyCamera();
    }
  }
  render() { this.renderer.render(this.scene, this.camera); this.moved = false; }

  resize() {
    if (!this.renderer) return;
    const W = this.el.clientWidth, H = this.el.clientHeight;
    this.renderer.setSize(W, H, false);
    this.camera.aspect = W / H; this.camera.updateProjectionMatrix(); this.moved = true;
  }
  setQuality(q) { if (this.renderer) { this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, q)); this.resize(); } }

  /** Project a world point to screen, with occlusion by the globe. */
  _proj(p, W, H, C) {
    const v = new THREE.Vector3(p[0], p[1], p[2]).project(this.camera);
    let vis = v.z < 1 && v.z > -1;
    if (vis) {
      const dx = p[0] - C.x, dy = p[1] - C.y, dz = p[2] - C.z, len = Math.hypot(dx, dy, dz);
      const ux = dx / len, uy = dy / len, uz = dz / len;
      const b = C.x * ux + C.y * uy + C.z * uz, c = C.x * C.x + C.y * C.y + C.z * C.z - 1, disc = b * b - c;
      if (disc > 0) { const t0 = -b - Math.sqrt(disc); if (t0 > 0 && t0 < len - 1e-4) vis = false; }
    }
    return [(v.x + 1) / 2 * W, (1 - v.y) / 2 * H, vis];
  }

  frame(cities) {
    const W = this.el.clientWidth, H = this.el.clientHeight, C = this.camera.position;
    const proj = p => this._proj(p, W, H, C);
    const segs = this.route ? this.route.segs.map((s, i) => ({ kind: s.kind, pts: this.routeGeom[i] ? this.routeGeom[i].map(proj) : [] })) : [];
    const fovK = 2 * Math.tan(toRad(this.camera.fov / 2)) / H;
    const nodes = this.route ? this.route.hops.map(h => {
      if (!h.pos) return { vis: false };
      const p = vec3(h.pos[0], h.pos[1], 1.001);
      const [x, y, vis] = proj(p);
      const U = new THREE.Vector3(...p).normalize();
      const E = new THREE.Vector3(U.z, 0, -U.x).normalize(), N = new THREE.Vector3().crossVectors(U, E);
      const dist = C.distanceTo(new THREE.Vector3(...p)), r = 7 * dist * fovK;
      const ring = [];
      for (let k = 0; k <= 24; k++) {
        const a = k / 24 * Math.PI * 2;
        const q = [p[0] + (E.x * Math.cos(a) + N.x * Math.sin(a)) * r, p[1] + (E.y * Math.cos(a) + N.y * Math.sin(a)) * r,
                   p[2] + (E.z * Math.cos(a) + N.z * Math.sin(a)) * r];
        ring.push(proj(q));
      }
      const onSuspect = this.route.suspectEdge && this.route.suspectEdge.includes(h.asn);
      return { x, y, vis: vis && x > -40 && y > -40 && x < W + 40 && y < H + 40, ring,
               kind: onSuspect ? 'suspect' : 'announce', role: h.role,
               name: h.name || `AS${h.asn}`, sub: h.name ? `AS${h.asn}` + (h.cc && !this.route.simulation ? ` · ${h.cc}` : '') : (h.cc || null) };
    }) : [];
    const zoom = this.getView().zoom;
    const cityOut = [];
    for (const c of cities) {
      if (c.minZoom > zoom) continue;
      const [x, y, vis] = proj(vec3(c.lat, c.lon, 1.002));
      if (!vis || x < -50 || y < -20 || x > W + 50 || y > H + 20) continue;
      cityOut.push({ x, y: y - 10, text: c.name, pri: c.pop });
    }
    return { segs, nodes, cities: cityOut };
  }

  pause() { this.paused = true; }
  resume() { this.paused = false; this.resize(); }

  /** Release GPU memory when the globe has been hidden for a while. */
  dispose() {
    if (!this.renderer) return;
    this.scene.traverse(o => { o.geometry && o.geometry.dispose(); o.material && o.material.dispose(); });
    this.earthMat.uniforms.baseTex.value.dispose(); this.impactTex.dispose();
    this.renderer.dispose(); this.renderer.domElement.remove();
    this.renderer = null; this.ready = false;
  }
}
