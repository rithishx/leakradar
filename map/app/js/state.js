// Shared app state for both views, plus persisted preferences. Pure.

export const DEFAULT_PREFS = {
  mode: '2d',            // remembered view: '2d' | '3d'
  speed: 1, glow: 1, brightness: 1, tail: 0.2, thickness: 1, nodeSize: 1,
  labels: true, links: true, borders: true, nightLights: true, atmosphere: true,
  drift: false, impactOpacity: 0.55, quality: 'auto',
};

export function createStore(initial) {
  let state = { ...initial };
  const listeners = new Set();
  return {
    get: () => state,
    set(patch) {
      const prev = state;
      state = { ...state, ...patch };
      for (const fn of listeners) fn(state, prev);
    },
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    get listenerCount() { return listeners.size; },
  };
}

export function loadPrefs(storage, key = 'bgp-map-prefs') {
  try {
    const raw = storage && storage.getItem(key);
    return { ...DEFAULT_PREFS, ...(raw ? JSON.parse(raw) : {}) };
  } catch { return { ...DEFAULT_PREFS }; }
}
export function savePrefs(storage, prefs, key = 'bgp-map-prefs') {
  try { storage && storage.setItem(key, JSON.stringify(prefs)); } catch { /* private mode */ }
}

/** The shared view centre/scale handed from one renderer to the other. */
export function initialView() {
  return { lat: 51.0, lon: 10.0, zoom: 3.75 };
}
