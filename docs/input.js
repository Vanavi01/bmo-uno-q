/* BMO input layer: Joy-Con / gamepad (with a saved calibration), keyboard and on-screen buttons -> 7 actions.
 * Used by calibrate.html now and by the games later.
 *
 *   BMOInput.update()        call once per frame; returns {down:{up:..}, hit:{up:..}}  (hit = pressed this frame)
 *   BMOInput.virtual.up = true/false   for on-screen touch buttons
 *   BMOInput.needsCalibration()        true if a pad is connected but never calibrated
 *
 * An input is described by one of:
 *   {type:"button", index}                      a button
 *   {type:"axis",   index, dir:+1|-1}           an analog stick direction (rest near 0)
 *   {type:"axisval",index, value, rest}         a discrete axis value (e.g. a d-pad "hat" reported as one axis)
 */
const BMOInput = (() => {
  const ACTIONS = ["up", "down", "left", "right", "a", "b", "pause"];
  const LABEL = { up: "UP", down: "DOWN", left: "LEFT", right: "RIGHT", a: "A (main action)", b: "B (second action)", pause: "PAUSE / MENU" };
  const KEYS = { ArrowUp: "up", w: "up", ArrowDown: "down", s: "down", ArrowLeft: "left", a: "left", ArrowRight: "right", d: "right",
                 " ": "a", Enter: "a", z: "a", x: "b", Shift: "b", Escape: "pause", p: "pause" };
  const STORE = "bmoPad";
  const store = () => (typeof localStorage !== "undefined" ? localStorage : null);

  // ---------------------------------------------------------------- reading a pad
  function pad() {
    const list = (typeof navigator !== "undefined" && navigator.getGamepads) ? navigator.getGamepads() : [];
    for (const p of list) if (p && p.connected) return p;
    return null;
  }
  const snapshot = p => ({ buttons: [...p.buttons].map(b => !!(b.pressed || b.value > 0.6)), axes: [...p.axes] });

  // Compare against the resting snapshot; return what the user is pressing (or null).
  function detectChange(rest, cur) {
    let best = null;
    cur.buttons.forEach((on, i) => { if (on && !rest.buttons[i]) best = best || { type: "button", index: i }; });
    if (best) return best;
    let big = 0;
    cur.axes.forEach((v, i) => {
      const d = Math.abs(v - rest.axes[i]);
      if (d > 0.7 && d > big) {
        big = d;
        best = (Math.abs(rest.axes[i]) < 0.3 && Math.abs(v) > 0.6)
          ? { type: "axis", index: i, dir: v > 0 ? 1 : -1 }
          : { type: "axisval", index: i, value: v, rest: rest.axes[i] };
      }
    });
    return best;
  }
  function isActive(d, snap) {
    if (!d || !snap) return false;
    if (d.type === "button") return !!snap.buttons[d.index];
    const v = snap.axes[d.index];
    if (v === undefined) return false;
    if (d.type === "axis") return d.dir * v > 0.5;
    if (d.type === "axisval") return Math.abs(v - d.value) < 0.12;
    return false;
  }
  const same = (a, b) => !!a && !!b && a.type === b.type && a.index === b.index &&
    (a.type !== "axis" || a.dir === b.dir) && (a.type !== "axisval" || Math.abs(a.value - b.value) < 0.12);
  const describe = d => !d ? "not set" :
    d.type === "button" ? `button ${d.index}` :
    d.type === "axis" ? `stick axis ${d.index} ${d.dir > 0 ? "(+)" : "(-)"}` :
    `axis ${d.index} = ${d.value.toFixed(2)}`;

  // ---------------------------------------------------------------- saved calibration
  function load() { try { return JSON.parse(store().getItem(STORE)) || null; } catch (e) { return null; } }
  function save(id, map) { store() && store().setItem(STORE, JSON.stringify({ id, map, saved: Date.now() })); }
  function clear() { store() && store().removeItem(STORE); }

  // Reasonable guess for a pad that was never calibrated (standard layout + stick).
  function defaultMap() {
    return { up: { type: "button", index: 12 }, down: { type: "button", index: 13 }, left: { type: "button", index: 14 },
             right: { type: "button", index: 15 }, a: { type: "button", index: 0 }, b: { type: "button", index: 1 },
             pause: { type: "button", index: 9 },
             stick: { up: { type: "axis", index: 1, dir: -1 }, down: { type: "axis", index: 1, dir: 1 },
                      left: { type: "axis", index: 0, dir: -1 }, right: { type: "axis", index: 0, dir: 1 } } };
  }
  function needsCalibration() { const p = pad(); const s = load(); return !!p && (!s || s.id !== p.id); }

  // ---------------------------------------------------------------- per-frame state
  const down = {}, prev = {}, virtual = {}, keys = {};
  ACTIONS.forEach(a => { down[a] = prev[a] = virtual[a] = false; });
  if (typeof addEventListener !== "undefined") {
    addEventListener("keydown", e => { const a = KEYS[e.key] || KEYS[e.key.toLowerCase && e.key.toLowerCase()]; if (a) { keys[a] = true; if (e.key.startsWith("Arrow") || e.key === " ") e.preventDefault(); } });
    addEventListener("keyup", e => { const a = KEYS[e.key] || KEYS[e.key.toLowerCase && e.key.toLowerCase()]; if (a) keys[a] = false; });
  }
  function update() {
    const p = pad(), snap = p ? snapshot(p) : null, saved = load();
    const map = p ? ((saved && saved.id === p.id) ? saved.map : defaultMap()) : null;
    const hit = {};
    ACTIONS.forEach(a => {
      let on = !!keys[a] || !!virtual[a];
      if (map) {
        on = on || isActive(map[a], snap);
        if (map.stick) on = on || isActive(map.stick[a], snap);   // fallback sticks only for the uncalibrated default
      }
      prev[a] = down[a]; down[a] = on; hit[a] = on && !prev[a];
    });
    return { down: { ...down }, hit };
  }

  return { ACTIONS, LABEL, pad, snapshot, detectChange, isActive, same, describe, load, save, clear, defaultMap, needsCalibration, update, virtual };
})();
if (typeof module !== "undefined") module.exports = BMOInput;
