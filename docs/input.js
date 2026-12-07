/* BMO input layer v2: any number of gamepads (e.g. two Joy-Cons), keyboard and on-screen buttons -> 2 players x 7 actions.
 *
 *   const s = BMOInput.update();   // once per frame
 *   s.p1.down.up, s.p1.hit.a   player 1 (hit = pressed this frame)
 *   s.p2.down.up, s.p2.hit.a   player 2
 *   s.down / s.hit             either player (for one-player games)
 *   BMOInput.virtual.up = true/false     on-screen touch buttons (player 1)
 *
 * A player's mapping is saved per PLAYER SLOT, and every input remembers WHICH pad it came from, so it works both
 * with two separate Joy-Cons (P1 = left one, P2 = right one) and with one merged device (P1 = left stick, P2 = right stick).
 * An input is {pad, type:"button", index} | {pad, type:"axis", index, dir:+1|-1} | {pad, type:"axisval", index, value, rest}.
 */
const BMOInput = (() => {
  const ACTIONS = ["up", "down", "left", "right", "a", "b", "pause"];
  const LABEL = { up: "UP", down: "DOWN", left: "LEFT", right: "RIGHT", a: "A (main action)", b: "B (second action)", pause: "PAUSE / MENU" };
  const KEYS1 = { w: "up", s: "down", a: "left", d: "right", " ": "a", x: "b", Escape: "pause", p: "pause" };      // player 1 keyboard
  const KEYS2 = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "a", Shift: "b" }; // player 2 keyboard
  const SLOTS = ["p1", "p2"], STORE = "bmoPad";
  const store = () => (typeof localStorage !== "undefined" ? localStorage : null);

  // ---------------------------------------------------------------- pads
  function pads() {
    const raw = (typeof navigator !== "undefined" && navigator.getGamepads) ? [...navigator.getGamepads()] : [];
    const list = raw.filter(p => p && p.connected), count = {};
    list.forEach(p => { count[p.id] = (count[p.id] || 0) + 1; });
    return list.map(p => ({ key: count[p.id] > 1 ? `${p.id}#${p.index}` : p.id, pad: p }));   // same name twice -> add index
  }
  const snapshot = p => ({ buttons: [...p.buttons].map(b => !!(b.pressed || b.value > 0.6)), axes: [...p.axes] });
  const snapshots = list => Object.fromEntries(list.map(({ key, pad }) => [key, snapshot(pad)]));
  const nice = key => { const k = key || "?", m = /\((L|R)\)/.exec(k) || /(Left|Right)\s+Joy-Con/i.exec(k); return m ? "Joy-Con " + m[1][0].toUpperCase() : k.replace(/\(.*?\)/g, "").trim().slice(0, 22); };

  // What is the user pressing, compared with each pad's resting snapshot? (null = nothing)
  function detectChange(rests, curs) {
    for (const key in curs) {
      const rest = rests[key]; if (!rest) continue;
      const i = curs[key].buttons.findIndex((on, n) => on && !rest.buttons[n]);
      if (i >= 0) return { pad: key, type: "button", index: i };
    }
    let best = null, big = 0;
    for (const key in curs) {
      const rest = rests[key]; if (!rest) continue;
      curs[key].axes.forEach((v, i) => {
        const d = Math.abs(v - rest.axes[i]);
        if (d > 0.7 && d > big) {
          big = d;
          best = (Math.abs(rest.axes[i]) < 0.3 && Math.abs(v) > 0.6)
            ? { pad: key, type: "axis", index: i, dir: v > 0 ? 1 : -1 }
            : { pad: key, type: "axisval", index: i, value: v, rest: rest.axes[i] };
        }
      });
    }
    return best;
  }
  function isActive(d, snaps, fallbackKey) {
    if (!d) return false;
    const s = snaps[d.pad ?? fallbackKey]; if (!s) return false;
    if (d.type === "button") return !!s.buttons[d.index];
    const v = s.axes[d.index]; if (v === undefined) return false;
    if (d.type === "axis") return d.dir * v > 0.5;
    if (d.type === "axisval") return Math.abs(v - d.value) < 0.12;
    return false;
  }
  const same = (a, b) => !!a && !!b && a.pad === b.pad && a.type === b.type && a.index === b.index &&
    (a.type !== "axis" || a.dir === b.dir) && (a.type !== "axisval" || Math.abs(a.value - b.value) < 0.12);
  const describe = d => !d ? "not set" : `${nice(d.pad)}: ` + (
    d.type === "button" ? `button ${d.index}` : d.type === "axis" ? `stick axis ${d.index} ${d.dir > 0 ? "(+)" : "(-)"}` : `axis ${d.index} = ${d.value.toFixed(2)}`);

  // ---------------------------------------------------------------- saved calibration (per player slot)
  function load() {
    try {
      const raw = JSON.parse(store().getItem(STORE)); if (!raw) return null;
      if (raw.v === 2) return raw;
      if (raw.map) {                                   // migrate the old single-controller format
        const m = {}; ACTIONS.forEach(a => { m[a] = raw.map[a] ? { ...raw.map[a], pad: raw.id } : null; });
        return { v: 2, slots: { p1: m } };
      }
    } catch (e) { /* fall through */ }
    return null;
  }
  function saveSlot(slot, map) { const cur = load() || { v: 2, slots: {} }; cur.slots[slot] = map; cur.saved = Date.now(); store() && store().setItem(STORE, JSON.stringify(cur)); }
  function clearSlot(slot) { const cur = load(); if (cur) { delete cur.slots[slot]; store().setItem(STORE, JSON.stringify(cur)); } }
  function clearAll() { store() && store().removeItem(STORE); }
  function slotMap(slot) { const s = load(); return (s && s.slots && s.slots[slot]) || null; }

  // A guess for a pad that was never calibrated (standard layout + left stick).
  function defaultFor(key) {
    const b = (index) => ({ pad: key, type: "button", index });
    return { up: b(12), down: b(13), left: b(14), right: b(15), a: b(0), b: b(1), pause: b(9),
             stick: { up: { pad: key, type: "axis", index: 1, dir: -1 }, down: { pad: key, type: "axis", index: 1, dir: 1 },
                      left: { pad: key, type: "axis", index: 0, dir: -1 }, right: { pad: key, type: "axis", index: 0, dir: 1 } } };
  }
  function needsCalibration() { return pads().length > 0 && !slotMap("p1"); }

  // ---------------------------------------------------------------- per-frame state
  const down = { p1: {}, p2: {} }, prev = { p1: {}, p2: {} }, virtual = {}, k1 = {}, k2 = {};
  SLOTS.forEach(s => ACTIONS.forEach(a => { down[s][a] = prev[s][a] = false; })); ACTIONS.forEach(a => { virtual[a] = false; });
  const norm = e => (e.key && e.key.length === 1 ? e.key.toLowerCase() : e.key);
  if (typeof addEventListener !== "undefined") {
    const handle = (e, on) => {
      const k = norm(e), a1 = KEYS1[k], a2 = KEYS2[k];
      if (a1) k1[a1] = on; if (a2) k2[a2] = on;
      if ((a1 || a2) && (k.startsWith("Arrow") || k === " ")) e.preventDefault();
    };
    addEventListener("keydown", e => handle(e, true)); addEventListener("keyup", e => handle(e, false));
  }
  function update() {
    const list = pads(), snaps = snapshots(list), saved = load(), first = list[0] && list[0].key;
    const maps = { p1: (saved && saved.slots.p1) || (list[0] ? defaultFor(list[0].key) : null),
                   p2: (saved && saved.slots.p2) || (list[1] ? defaultFor(list[1].key) : null) };
    const res = { p1: { down: {}, hit: {} }, p2: { down: {}, hit: {} }, down: {}, hit: {} };
    SLOTS.forEach(slot => {
      const m = maps[slot];
      ACTIONS.forEach(a => {
        let on = slot === "p1" ? !!(k1[a] || virtual[a]) : !!k2[a];
        if (m) { on = on || isActive(m[a], snaps, first); if (m.stick) on = on || isActive(m.stick[a], snaps, first); }
        prev[slot][a] = down[slot][a]; down[slot][a] = on;
        res[slot].down[a] = on; res[slot].hit[a] = on && !prev[slot][a];
      });
    });
    ACTIONS.forEach(a => { res.down[a] = res.p1.down[a] || res.p2.down[a]; res.hit[a] = res.p1.hit[a] || res.p2.hit[a]; });
    return res;
  }

  return { ACTIONS, LABEL, SLOTS, pads, snapshot, snapshots, nice, detectChange, isActive, same, describe,
           load, saveSlot, clearSlot, clearAll, slotMap, defaultFor, needsCalibration, update, virtual };
})();
if (typeof module !== "undefined") module.exports = BMOInput;
