/* BMO's Arcade: full-screen menu + game loop on top of the main app.
 * Needs input.js (BMOInput) and games.js (BMOGames). The main page sets the hooks:
 *   Arcade.hooks.say(text)    BMO speaks      Arcade.hooks.event(obj)   publish to MQTT      Arcade.hooks.sfx(freq)   beep
 * Controls: up/down + A in the menu, B or PAUSE goes back. In a game: PAUSE pauses (A resume, B quit to menu).
 * Touch: tap a menu row; on-screen arrows and A appear when no controller is connected.
 */
const Arcade = (() => {
  const G = BMOGames, W = G.W, H = G.H, INK = G.INK, BG = G.BG, HI = G.HI;
  const hooks = { say() {}, event() {}, sfx() {}, closed() {} };
  // players: which tab it lives on. sub: the short description shown on the row. mode: what the MQTT events report.
  const MENU = [
    { id: "pong1", players: 1, game: "pong", label: "Pong", sub: "vs BMO", mode: "1 player vs BMO", make: () => G.pong({ twoPlayers: false }) },
    { id: "tanks1", players: 1, game: "tanks", label: "Tanks", sub: "vs BMO, best of 3 or 5", mode: "1 player vs BMO", make: () => G.tanks({ twoPlayers: false }) },
    { id: "snake", players: 1, game: "snake", label: "Snake", sub: "eat apples", mode: "1 player", make: () => G.snake() },
    { id: "breakout", players: 1, game: "breakout", label: "Breakout", sub: "smash the bricks", mode: "1 player", make: () => G.breakout() },
    { id: "pong2", players: 2, game: "pong", label: "Pong", sub: "first to 5", mode: "2 players", make: () => G.pong({ twoPlayers: true }) },
    { id: "tanks2", players: 2, game: "tanks", label: "Tanks", sub: "best of 3 or 5", mode: "2 players", make: () => G.tanks({ twoPlayers: true }) },
  ];
  const ROW_Y = i => 176 + i * 46, TAB = { y: 118, h: 34, w: 210, gap: 10 };
  const list = () => MENU.filter(m => m.players === tab);
  const tabX = t => (t === 1 ? W / 2 - TAB.w - TAB.gap / 2 : W / 2 + TAB.gap / 2);
  let tab = 1;
  let root, cv, g, touch, raf = 0, mode = "menu", idx = 0, game = null, cur = null, last = 0, paused = false, dpr = 1, view = { s: 1, ox: 0, oy: 0 }, shown = false, result = null, greeted = false;

  function build() {
    root = document.createElement("div");
    root.style.cssText = "position:fixed;inset:0;z-index:30;background:" + BG + ";display:none;touch-action:none;user-select:none;-webkit-user-select:none";
    cv = document.createElement("canvas"); cv.style.cssText = "position:absolute;inset:0;width:100%;height:100%;display:block";
    const exit = document.createElement("button"); exit.textContent = "Exit";
    exit.style.cssText = "position:absolute;top:calc(8px + env(safe-area-inset-top));right:10px;z-index:2;font:700 14px system-ui;padding:6px 12px;border-radius:10px;border:1px solid rgba(14,61,56,.4);background:rgba(255,255,255,.35);color:" + INK;
    exit.onclick = close;
    touch = document.createElement("div");
    touch.style.cssText = "position:absolute;left:0;right:0;bottom:calc(10px + env(safe-area-inset-bottom));display:none;pointer-events:none;z-index:2";
    const btn = (label, act, css) => {
      const b = document.createElement("div"); b.textContent = label;
      b.style.cssText = "position:absolute;width:62px;height:62px;border-radius:14px;background:rgba(255,255,255,.3);border:1px solid rgba(14,61,56,.4);color:" + INK + ";font:800 22px system-ui;display:flex;align-items:center;justify-content:center;pointer-events:auto;" + css;
      const on = e => { e.preventDefault(); BMOInput.virtual[act] = true; }, off = e => { e.preventDefault(); BMOInput.virtual[act] = false; };
      b.addEventListener("pointerdown", on); b.addEventListener("pointerup", off); b.addEventListener("pointercancel", off); b.addEventListener("pointerleave", off);
      touch.append(b);
    };
    btn("▲", "up", "left:72px;bottom:68px"); btn("▼", "down", "left:72px;bottom:0"); btn("◀", "left", "left:6px;bottom:34px"); btn("▶", "right", "left:138px;bottom:34px");
    btn("A", "a", "right:12px;bottom:34px;border-radius:50%"); btn("B", "b", "right:84px;bottom:0;border-radius:50%");
    root.append(cv, touch, exit); document.body.append(root);
    g = cv.getContext("2d");
    cv.addEventListener("pointerdown", tap);
    addEventListener("resize", fit);
  }
  function fit() {
    if (!root) return;
    dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(root.clientWidth * dpr); cv.height = Math.round(root.clientHeight * dpr);
    const s = Math.min(cv.width / W, cv.height / H);
    view = { s, ox: (cv.width - W * s) / 2, oy: (cv.height - H * s) / 2 };
  }
  function tap(e) {
    const r = cv.getBoundingClientRect(), x = ((e.clientX - r.left) * dpr - view.ox) / view.s, y = ((e.clientY - r.top) * dpr - view.oy) / view.s;
    if (mode === "menu") {
      for (const t of [1, 2]) if (Math.abs(y - TAB.y) < TAB.h / 2 + 4 && x > tabX(t) && x < tabX(t) + TAB.w) { tab = t; idx = 0; return; }
      const items = list();
      for (let i = 0; i < items.length; i++) if (Math.abs(y - ROW_Y(i)) < 22 && Math.abs(x - W / 2) < 270) { idx = i; start(items[i]); return; }
    }
    else if (mode === "over") start(cur);
    else if (mode === "play" && paused) paused = false;
  }

  function open() {
    if (!root) build();
    root.style.display = "block"; shown = true; mode = "menu"; fit();
    if (!greeted) { greeted = true; hooks.say("BMO made some games! Want to play?"); }
    G.sfx = hooks.sfx; last = performance.now(); cancelAnimationFrame(raf); raf = requestAnimationFrame(frame);
  }
  function close() {
    if (game && mode === "play") hooks.event({ type: "game_quit", game: cur.game, mode: cur.mode });
    shown = false; cancelAnimationFrame(raf); root.style.display = "none"; game = null;
    ["up", "down", "left", "right", "a", "b", "pause"].forEach(a => { BMOInput.virtual[a] = false; });
    hooks.closed();
  }
  function start(item) {
    cur = item; game = item.make(); mode = "play"; paused = false; result = null;
    hooks.event({ type: "game_start", game: item.game, mode: item.mode });
  }
  function toMenu() { if (mode === "play") hooks.event({ type: "game_quit", game: cur.game, mode: cur.mode }); mode = "menu"; game = null; paused = false; }
  function finish(r) {
    mode = "over"; result = r;
    hooks.event({ type: "game_over", game: r.game, mode: cur.mode, score: r.score, winner: r.winner });
    if (r.say) hooks.say(r.say);
  }

  function frame(now) {
    if (!shown) return;
    raf = requestAnimationFrame(frame);
    const dt = Math.min(0.05, Math.max(0.001, (now - last) / 1000)); last = now;
    const s = BMOInput.update();
    touch.style.display = BMOInput.pads().length === 0 ? "block" : "none";     // on-screen buttons only without a controller
    if (mode === "menu") {
      const items = list();
      if (s.hit.left || s.hit.right) { tab = tab === 1 ? 2 : 1; idx = 0; hooks.sfx(500); }
      else if (s.hit.up) idx = (idx + items.length - 1) % items.length;
      else if (s.hit.down) idx = (idx + 1) % items.length;
      if (s.hit.a) start(items[Math.min(idx, items.length - 1)]);
      else if (s.hit.b || s.hit.pause) close();
    } else if (mode === "play") {
      if (paused) { if (s.hit.a) paused = false; else if (s.hit.b || s.hit.pause) toMenu(); }
      else if (s.hit.pause) paused = true;
      else { game.update(dt, s); const r = game.result(); if (r) finish(r); }
    } else if (mode === "over") {
      if (s.hit.a) start(cur); else if (s.hit.b || s.hit.pause) toMenu();
    }
    draw();
  }

  const label = (t, x, y, size, align = "center", color = INK) => { g.fillStyle = color; g.font = `bold ${size}px system-ui, sans-serif`; g.textAlign = align; g.textBaseline = "middle"; g.fillText(t, x, y); };
  const best = k => { try { return +localStorage.getItem("bmoHigh_" + k) || 0; } catch (e) { return 0; } };
  function draw() {
    g.setTransform(1, 0, 0, 1, 0, 0); g.fillStyle = BG; g.fillRect(0, 0, cv.width, cv.height);
    g.setTransform(view.s, 0, 0, view.s, view.ox, view.oy);
    g.save(); g.beginPath(); g.rect(0, 0, W, H); g.clip();
    if (mode === "menu") drawMenu(); else { game.draw(g); if (mode === "over") drawOver(); else if (paused) drawPaused(); else if (game.hint) label(game.hint, W / 2, H - 12, 15, "center", "rgba(14,61,56,.55)"); }
    g.restore();
  }
  function drawMenu() {
    g.fillStyle = BG; g.fillRect(0, 0, W, H);
    label("BMO's Arcade", W / 2, 42, 46); label("games BMO made for you!", W / 2, 80, 20, "center", "rgba(14,61,56,.75)");
    [1, 2].forEach(t => {                                           // the two tabs
      const x = tabX(t), on = t === tab, count = MENU.filter(m => m.players === t).length;
      g.fillStyle = on ? HI : "rgba(255,255,255,.35)"; g.fillRect(x, TAB.y - TAB.h / 2, TAB.w, TAB.h);
      g.strokeStyle = INK; g.lineWidth = on ? 4 : 2; g.strokeRect(x, TAB.y - TAB.h / 2, TAB.w, TAB.h);
      label(`${t} PLAYER${t > 1 ? "S" : ""}  (${count})`, x + TAB.w / 2, TAB.y, 18, "center", on ? INK : "rgba(14,61,56,.7)");
    });
    list().forEach((m, i) => {
      const y = ROW_Y(i), sel = i === idx;
      g.fillStyle = sel ? HI : "rgba(255,255,255,.4)"; g.fillRect(W / 2 - 270, y - 20, 540, 40);
      g.strokeStyle = INK; g.lineWidth = sel ? 4 : 2; g.strokeRect(W / 2 - 270, y - 20, 540, 40);
      label((sel ? "▶ " : "") + m.label, W / 2 - 250, y, 22, "left"); label(m.sub, W / 2 + 250, y, 16, "right", "rgba(14,61,56,.8)");
      const b = (m.game === "snake" || m.game === "breakout") ? best(m.game) : 0; if (b) label(`best ${b}`, W / 2 + 60, y, 15, "right", "rgba(14,61,56,.6)");
    });
    label("left / right: switch tab  ·  up / down: choose  ·  A: play  ·  B: back", W / 2, H - 36, 15, "center", "rgba(14,61,56,.75)");
    const n = BMOInput.pads().length;
    label(n ? `${n} controller${n > 1 ? "s" : ""} connected` : "no controller: use the on-screen buttons", W / 2, H - 14, 14, "center", "rgba(14,61,56,.6)");
    if (root.clientHeight > root.clientWidth) label("turn your phone sideways for a bigger screen", W / 2, H - 62, 15, "center", "#9b2c00");
  }
  function panel(lines) {
    g.fillStyle = "rgba(143,227,207,.88)"; g.fillRect(0, 0, W, H);
    g.fillStyle = "rgba(255,255,255,.5)"; g.fillRect(W / 2 - 280, H / 2 - 110, 560, 220); g.strokeStyle = INK; g.lineWidth = 4; g.strokeRect(W / 2 - 280, H / 2 - 110, 560, 220);
    lines.forEach(([t, size, y, color]) => label(t, W / 2, y, size, "center", color));
  }
  function drawOver() {
    const r = result, l = [[r.text, 40, H / 2 - 55]];
    if (r.best !== undefined) l.push([`best ${r.best}`, 22, H / 2 - 10, "rgba(14,61,56,.7)"]);
    else if (Array.isArray(r.score)) l.push([`${r.score[0]} - ${r.score[1]}`, 30, H / 2 - 10]);
    l.push(["A: play again   ·   B: menu", 20, H / 2 + 50]); panel(l);
  }
  function drawPaused() { panel([["Paused", 44, H / 2 - 40], ["A: resume   ·   B: quit to menu", 20, H / 2 + 30]]); }

  return { open, close, hooks, isOpen: () => shown, _debug: { get mode() { return mode; }, get idx() { return idx; }, get game() { return game; } } };
})();
