/* BMO's games: Pong (1-2 players), Snake, Breakout.
 * Pure logic + canvas drawing, no DOM. Each factory returns {name, update(dt, input), draw(g), result()}.
 * `input` is BMOInput.update(): input.p1/p2 {down, hit}, plus input.down / input.hit (either player).
 * The logical field is 800 x 450; arcade.js scales it to the screen.
 * result() is null while playing, then {game, score, winner, text, say}.
 */
const BMOGames = (() => {
  const W = 800, H = 450, INK = "#0e3d38", BG = "#8fe3cf", MID = "#2a9d8f", HI = "#ffd166";
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const api = { W, H, INK, BG, MID, HI, sfx: () => {} };               // arcade.js replaces sfx
  const label = (g, t, x, y, size, align = "center", color = INK) => {
    g.fillStyle = color; g.font = `bold ${size}px system-ui, sans-serif`; g.textAlign = align; g.textBaseline = "middle"; g.fillText(t, x, y);
  };
  const high = (key, score) => {                                       // best score per game, kept on the phone
    try { const k = "bmoHigh_" + key, best = Math.max(+localStorage.getItem(k) || 0, score); localStorage.setItem(k, best); return best; } catch (e) { return score; }
  };

  // ------------------------------------------------------------------ PONG
  api.pong = (opts = {}) => {
    const twoP = !!opts.twoPlayers, PW = 12, PH = 84, BR = 8, LIM = 5, EDGE = 30;
    const p = [H / 2, H / 2], score = [0, 0], ball = { x: W / 2, y: H / 2, vx: 0, vy: 0 };
    let speed = 330, serveIn = 1.2, serveDir = Math.random() < 0.5 ? 1 : -1, done = null, rally = 0;
    const serve = dir => { const a = (Math.random() - 0.5) * 0.6; ball.x = W / 2; ball.y = H / 2; ball.vx = Math.cos(a) * speed * dir; ball.vy = Math.sin(a) * speed; rally = 0; };

    function update(dt, s) {
      if (done) return;
      const v = 400 * dt;
      const up1 = twoP ? s.p1.down.up : s.down.up, dn1 = twoP ? s.p1.down.down : s.down.down;
      p[0] = clamp(p[0] + (dn1 ? v : 0) - (up1 ? v : 0), PH / 2, H - PH / 2);
      if (twoP) p[1] = clamp(p[1] + (s.p2.down.down ? v : 0) - (s.p2.down.up ? v : 0), PH / 2, H - PH / 2);
      else {                                                           // BMO plays the right side: follows the ball, a bit slowly
        const target = ball.vx > 0 && ball.x > W * 0.35 ? ball.y : H / 2;
        p[1] = clamp(p[1] + clamp(target - p[1], -235 * dt, 235 * dt), PH / 2, H - PH / 2);
      }
      if (serveIn > 0) { serveIn -= dt; if (serveIn <= 0) serve(serveDir); return; }
      ball.x += ball.vx * dt; ball.y += ball.vy * dt;
      if (ball.y < BR) { ball.y = BR; ball.vy = Math.abs(ball.vy); api.sfx(520); }
      if (ball.y > H - BR) { ball.y = H - BR; ball.vy = -Math.abs(ball.vy); api.sfx(520); }
      // paddles
      const hitLeft = ball.vx < 0 && ball.x - BR <= EDGE + PW && ball.x - BR >= EDGE - PW && Math.abs(ball.y - p[0]) <= PH / 2 + BR;
      const hitRight = ball.vx > 0 && ball.x + BR >= W - EDGE - PW && ball.x + BR <= W - EDGE + PW && Math.abs(ball.y - p[1]) <= PH / 2 + BR;
      if (hitLeft || hitRight) {
        const i = hitLeft ? 0 : 1, off = clamp((ball.y - p[i]) / (PH / 2), -1, 1);
        speed = Math.min(780, speed * 1.06); rally++;
        const ang = off * 0.85;
        ball.vx = Math.cos(ang) * speed * (hitLeft ? 1 : -1); ball.vy = Math.sin(ang) * speed;
        ball.x = hitLeft ? EDGE + PW + BR : W - EDGE - PW - BR; api.sfx(hitLeft ? 660 : 600);
      }
      // points
      const scorer = ball.x < -BR ? 1 : ball.x > W + BR ? 0 : -1;
      if (scorer >= 0) {
        score[scorer]++; api.sfx(220); speed = 330; serveIn = 1.2; serveDir = scorer === 0 ? 1 : -1;
        ball.x = W / 2; ball.y = H / 2; ball.vx = ball.vy = 0;
        if (score[scorer] >= LIM) {
          const name = scorer === 0 ? "Player 1" : (twoP ? "Player 2" : "BMO");
          done = { game: "pong", score: score.slice(), winner: name, mode: twoP ? "2 players" : "vs BMO", text: `${name} wins!`,
                   say: scorer === 1 && !twoP ? "BMO wins! Good game!" : `${name} wins! Good game!` };
        }
      }
    }
    function draw(g) {
      g.fillStyle = BG; g.fillRect(0, 0, W, H);
      g.fillStyle = MID; for (let y = 10; y < H - 40; y += 34) g.fillRect(W / 2 - 3, y, 6, 18);
      g.fillStyle = INK; g.fillRect(EDGE, p[0] - PH / 2, PW, PH); g.fillRect(W - EDGE - PW, p[1] - PH / 2, PW, PH);
      if (!serveIn || serveIn <= 0 || done) { g.beginPath(); g.arc(ball.x, ball.y, BR, 0, 7); g.fill(); }
      label(g, String(score[0]), W / 2 - 70, 46, 64); label(g, String(score[1]), W / 2 + 70, 46, 64);
      label(g, "P1", 70, 20, 18); label(g, twoP ? "P2" : "BMO", W - 70, 20, 18);
      if (serveIn > 0 && !done) label(g, score[0] + score[1] === 0 ? "Get ready!" : "Next point...", W / 2, H - 30, 26);
      if (rally >= 8 && !done) label(g, `rally ${rally}!`, W / 2, H - 30, 22);
    }
    return { name: "Pong", hint: twoP ? "P1 and P2: up / down" : "up / down", update, draw, result: () => done, _state: { p, ball, score } };
  };

  // ------------------------------------------------------------------ SNAKE
  api.snake = () => {
    const C = 25, COLS = W / C, ROWS = H / C;
    let body = [{ x: 6, y: 9 }, { x: 5, y: 9 }, { x: 4, y: 9 }], dir = { x: 1, y: 0 }, next = { x: 1, y: 0 }, acc = 0, step = 0.15, score = 0, done = null, apple = null;
    const placeApple = () => {
      do { apple = { x: Math.floor(Math.random() * COLS), y: Math.floor(Math.random() * ROWS) }; } while (body.some(b => b.x === apple.x && b.y === apple.y));
    };
    placeApple();
    function update(dt, s) {
      if (done) return;
      const d = s.down;
      if (d.up && dir.y === 0) next = { x: 0, y: -1 };
      else if (d.down && dir.y === 0) next = { x: 0, y: 1 };
      else if (d.left && dir.x === 0) next = { x: -1, y: 0 };
      else if (d.right && dir.x === 0) next = { x: 1, y: 0 };
      acc += dt;
      while (acc >= step && !done) {
        acc -= step; dir = next;
        const h = { x: body[0].x + dir.x, y: body[0].y + dir.y };
        const eating = h.x === apple.x && h.y === apple.y;
        const solid = eating ? body : body.slice(0, -1);                  // the tail moves out of the way unless we grow
        if (h.x < 0 || h.y < 0 || h.x >= COLS || h.y >= ROWS || solid.some(b => b.x === h.x && b.y === h.y)) {
          const best = high("snake", score);
          done = { game: "snake", score, winner: null, best, text: `Score ${score}`, say: score >= best && score > 0 ? `${score} apples! A new best!` : `${score} apples! Good game!` };
          api.sfx(180); return;
        }
        body.unshift(h);
        if (eating) { score++; step = Math.max(0.065, step * 0.965); placeApple(); api.sfx(880); } else body.pop();
      }
    }
    function draw(g) {
      g.fillStyle = BG; g.fillRect(0, 0, W, H);
      g.fillStyle = "rgba(14,61,56,.07)"; for (let x = 0; x < COLS; x++) for (let y = 0; y < ROWS; y++) if ((x + y) % 2) g.fillRect(x * C, y * C, C, C);
      g.fillStyle = HI; g.beginPath(); g.arc(apple.x * C + C / 2, apple.y * C + C / 2, C * 0.4, 0, 7); g.fill();
      g.strokeStyle = INK; g.lineWidth = 3; g.stroke();
      body.forEach((b, i) => { g.fillStyle = i === 0 ? INK : MID; g.fillRect(b.x * C + 1, b.y * C + 1, C - 2, C - 2); });
      label(g, String(score), W - 40, 26, 34, "center", "rgba(14,61,56,.6)");
    }
    return { name: "Snake", hint: "up / down / left / right", update, draw, result: () => done, _state: { body, get apple() { return apple; } } };
  };

  // ------------------------------------------------------------------ BREAKOUT
  api.breakout = () => {
    const PWID = 104, PH = 12, PY = H - 34, R = 7, COLS = 11, ROWS = 5, BW = (W - 40) / COLS, BH = 22, TOP = 70;
    let px = W / 2, speed = 300, lives = 3, score = 0, done = null, stuck = true;
    const ball = { x: W / 2, y: PY - R - 1, vx: 0, vy: 0 };
    const bricks = []; for (let r = 0; r < ROWS; r++) for (let c = 0; c < COLS; c++) bricks.push({ x: 20 + c * BW, y: TOP + r * (BH + 4), row: r, alive: true });
    let left = bricks.length;
    const finish = won => { const best = high("breakout", score);
      done = { game: "breakout", score, winner: won ? "cleared" : null, best, text: won ? `You cleared it! ${score}` : `Score ${score}`,
               say: won ? "You cleared all the bricks! Wow!" : `${score} points! Good game!` }; };
    function update(dt, s) {
      if (done) return;
      const d = s.down, v = 520 * dt;
      px = clamp(px + (d.right ? v : 0) - (d.left ? v : 0), PWID / 2, W - PWID / 2);
      if (stuck) {
        ball.x = px; ball.y = PY - R - 1;
        if (s.hit.a || s.hit.up) { stuck = false; const sign = Math.random() < 0.5 ? -1 : 1; ball.vx = speed * 0.45 * sign; ball.vy = -speed * 0.89; api.sfx(700); }
        return;
      }
      ball.x += ball.vx * dt; ball.y += ball.vy * dt;
      if (ball.x < R) { ball.x = R; ball.vx = Math.abs(ball.vx); api.sfx(500); }
      if (ball.x > W - R) { ball.x = W - R; ball.vx = -Math.abs(ball.vx); api.sfx(500); }
      if (ball.y < R) { ball.y = R; ball.vy = Math.abs(ball.vy); api.sfx(500); }
      if (ball.y > H + R) {
        lives--; api.sfx(180);
        if (lives <= 0) { finish(false); return; }
        stuck = true; speed = 300; return;
      }
      if (ball.vy > 0 && ball.y + R >= PY && ball.y + R <= PY + PH + 8 && Math.abs(ball.x - px) <= PWID / 2 + R) {
        const off = clamp((ball.x - px) / (PWID / 2), -1, 1), ang = off * 1.0;
        speed = Math.min(560, speed + 6);
        ball.vx = Math.sin(ang) * speed; ball.vy = -Math.cos(ang) * speed; ball.y = PY - R; api.sfx(600);
      }
      for (const b of bricks) {
        if (!b.alive) continue;
        if (ball.x + R > b.x && ball.x - R < b.x + BW - 2 && ball.y + R > b.y && ball.y - R < b.y + BH) {
          const ox = Math.min(ball.x + R - b.x, b.x + BW - 2 - (ball.x - R)), oy = Math.min(ball.y + R - b.y, b.y + BH - (ball.y - R));
          if (ox < oy) ball.vx = -ball.vx; else ball.vy = -ball.vy;
          b.alive = false; left--; score += (ROWS - b.row) * 10; api.sfx(780 - b.row * 60);
          if (left === 0) { finish(true); return; }
          break;
        }
      }
    }
    function draw(g) {
      g.fillStyle = BG; g.fillRect(0, 0, W, H);
      const cols = [INK, "#1d6b63", MID, "#58c4b2", HI];
      bricks.forEach(b => { if (b.alive) { g.fillStyle = cols[b.row % cols.length]; g.fillRect(b.x, b.y, BW - 2, BH); } });
      g.fillStyle = INK; g.fillRect(px - PWID / 2, PY, PWID, PH);
      g.beginPath(); g.arc(ball.x, ball.y, R, 0, 7); g.fill();
      label(g, `score ${score}`, 90, 30, 26, "left"); label(g, "♥".repeat(Math.max(0, lives)), W - 24, 30, 28, "right");
      if (stuck && !done) label(g, "press A to launch", W / 2, H - 70, 24);
    }
    return { name: "Breakout", hint: "left / right, A launches", update, draw, result: () => done, _state: { bricks, ball, get lives() { return lives; }, get score() { return score; } } };
  };

  // ------------------------------------------------------------------ TANKS (Wii Play style: walls, ricochets, powerups)
  api.tanks = (opts = {}) => {
    const twoP = !!opts.twoPlayers, rnd = opts.rng || Math.random;
    const CELL = 50, COLS = 16, ROWS = 9, TR = 14, BR = 7, SPEED = 125, TURN = 11, MAX_BOUNCES = 3, MAX_BULLETS = 5;
    const MAPS = [
      ["################", "#..............#", "#..##......##..#", "#..#........#..#", "#......##......#", "#..#........#..#", "#..##......##..#", "#..............#", "################"],
      ["################", "#..............#", "#....#....#....#", "#..............#", "#..##......##..#", "#..............#", "#....#....#....#", "#..............#", "################"],
      ["################", "#......##......#", "#..............#", "#.##........##.#", "#..............#", "#.##........##.#", "#..............#", "#......##......#", "################"],
    ];
    const COLORS = ["#1d4e89", "#ffd166"], NAMES = ["Player 1", twoP ? "Player 2" : "BMO"];
    let phase = "setup", bestOf = 3, need = 2, round = 0, wins = [0, 0], timer = 0, banner = "", matchOver = false, done = null, spawnT = 6, fightFlash = 0;
    let walls = [], tanks = [], bullets = [], powers = [], parts = [];

    const isWall = (x, y) => { const c = Math.floor(x / CELL), r = Math.floor(y / CELL); return c < 0 || r < 0 || c >= COLS || r >= ROWS || walls[r][c]; };
    const boxHits = (x, y, h) => isWall(x - h, y - h) || isWall(x + h, y - h) || isWall(x - h, y + h) || isWall(x + h, y + h);
    const angDiff = (a, b) => { let d = (b - a) % (Math.PI * 2); if (d > Math.PI) d -= Math.PI * 2; if (d < -Math.PI) d += Math.PI * 2; return d; };
    const nameOf = w => (w[0] > w[1] ? NAMES[0] : NAMES[1]);

    function newRound() {
      walls = MAPS[round % MAPS.length].map(r => [...r].map(ch => ch === "#"));
      const mk = (i, x, y, ang) => ({ i, x, y, ang, alive: true, type: null, ammo: 0, cd: 0, ai: { dir: [0, 0], retarget: 0, react: 0.6, dodge: 0, dodgeDir: [0, 0] }, blocked: false });
      tanks = [mk(0, 75, 225, 0), mk(1, 725, 225, Math.PI)];
      bullets = []; powers = []; parts = []; spawnT = 5 + rnd() * 4; phase = "ready"; timer = 2; banner = `Round ${round + 1}`; matchOver = false;
    }
    function begin(n) { bestOf = n; need = (n + 1) / 2; round = 0; wins = [0, 0]; done = null; newRound(); }

    function moveTank(tk, mx, my, dt) {
      const len = Math.hypot(mx, my); tk.blocked = false;
      if (!len) return;
      const dx = mx / len * SPEED * dt, dy = my / len * SPEED * dt, other = tanks[1 - tk.i];
      const tryMove = (nx, ny) => {
        if (boxHits(nx, ny, TR - 1)) return false;
        if (other.alive && Math.hypot(nx - other.x, ny - other.y) < TR * 2) return false;
        tk.x = nx; tk.y = ny; return true;
      };
      const a = tryMove(tk.x + dx, tk.y), b = tryMove(tk.x, tk.y + dy);
      tk.blocked = !a && !b;
    }
    function turn(tk, desired, rate, dt) { const d = angDiff(tk.ang, desired), m = rate * dt; tk.ang += Math.abs(d) <= m ? d : Math.sign(d) * m; }

    function fire(tk) {
      if (!tk.alive || tk.cd > 0 || bullets.filter(b => b.owner === tk.i).length >= MAX_BULLETS) return false;
      const mx = tk.x + Math.cos(tk.ang) * (TR + BR + 3), my = tk.y + Math.sin(tk.ang) * (TR + BR + 3);
      if (boxHits(mx, my, BR)) return false;                        // muzzle against a wall: the shot fizzles, nothing is spent
      let type = "normal";
      if (tk.ammo > 0) { type = tk.type; if (--tk.ammo === 0) tk.type = null; }
      const spawn = (ang, kind) => { const sp = kind === "rocket" ? 360 : 170; bullets.push({ x: mx, y: my, vx: Math.cos(ang) * sp, vy: Math.sin(ang) * sp, owner: tk.i, type: kind, bounces: 0, age: 0 }); };
      if (type === "grape") { spawn(tk.ang - 0.24, "normal"); spawn(tk.ang, "normal"); spawn(tk.ang + 0.24, "normal"); }
      else spawn(tk.ang, type);
      tk.cd = 0.3; api.sfx(type === "rocket" ? 300 : type === "grape" ? 420 : 360); return true;
    }
    const boom = (x, y, color) => { for (let i = 0; i < 18; i++) { const a = rnd() * 6.28, v = 40 + rnd() * 160; parts.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 0.5 + rnd() * 0.5, color }); } };

    function stepBullet(b, dt) {
      const dist = Math.hypot(b.vx, b.vy) * dt, n = Math.max(1, Math.ceil(dist / 3));
      for (let k = 0; k < n && b.alive !== false; k++) {
        const sx = b.vx * dt / n, sy = b.vy * dt / n;
        for (const axis of ["x", "y"]) {
          const nx = axis === "x" ? b.x + sx : b.x, ny = axis === "y" ? b.y + sy : b.y;
          if (!boxHits(nx, ny, BR)) { b.x = nx; b.y = ny; continue; }
          if (b.type === "rocket" || b.bounces >= MAX_BOUNCES) { b.alive = false; boom(b.x, b.y, "#444"); break; }
          if (axis === "x") b.vx = -b.vx; else b.vy = -b.vy;
          b.bounces++; api.sfx(540);
        }
        if (b.alive === false) break;
        for (const tk of tanks) {
          if (tk.alive && Math.hypot(b.x - tk.x, b.y - tk.y) < TR + BR) { tk.alive = false; b.alive = false; boom(tk.x, tk.y, COLORS[tk.i]); api.sfx(150); break; }
        }
      }
    }

    function ai(tk, foe, dt) {
      const A = tk.ai, ex = foe.x - tk.x, ey = foe.y - tk.y, dist = Math.hypot(ex, ey), want = Math.atan2(ey, ex);
      turn(tk, want, 7, dt);
      let los = true; for (let d = 0; d < dist; d += 8) if (isWall(tk.x + ex / dist * d, tk.y + ey / dist * d)) { los = false; break; }
      A.react -= dt;
      if (los && Math.abs(angDiff(tk.ang, want)) < 0.1 && A.react <= 0 && tk.cd <= 0) { if (fire(tk)) A.react = 0.45 + rnd() * 0.5; }
      else if (!los && A.react <= 0 && rnd() < 0.5 * dt && bullets.filter(b => b.owner === tk.i).length < 2) { if (fire(tk)) A.react = 1.0; }   // an occasional bank shot
      for (const b of bullets) {                                    // dodge incoming bullets
        if (b.owner === tk.i) continue;
        const rx = tk.x - b.x, ry = tk.y - b.y, d = Math.hypot(rx, ry);
        if (d < 130 && (rx * b.vx + ry * b.vy) / (d * Math.hypot(b.vx, b.vy) + 1e-6) > 0.8) { A.dodge = 0.35; const sgn = rnd() < 0.5 ? 1 : -1; A.dodgeDir = [-b.vy * sgn, b.vx * sgn]; }
      }
      A.retarget -= dt;
      if (A.retarget <= 0 || tk.blocked) {
        A.retarget = 0.5 + rnd() * 0.9;
        const near = powers.filter(p => Math.hypot(p.x - tk.x, p.y - tk.y) < 260).sort((a, b) => Math.hypot(a.x - tk.x, a.y - tk.y) - Math.hypot(b.x - tk.x, b.y - tk.y))[0];
        let dx, dy;
        if (near) { dx = near.x - tk.x; dy = near.y - tk.y; }
        else if (los && dist < 150) { dx = -ex; dy = -ey; }
        else if ((los && dist > 260) || !los) { dx = ex + (rnd() - 0.5) * 300; dy = ey + (rnd() - 0.5) * 300; }
        else { const sg = rnd() < 0.5 ? 1 : -1; dx = -ey * sg; dy = ex * sg; }
        const l = Math.hypot(dx, dy) || 1; A.dir = [dx / l, dy / l];
        if (tk.blocked) { const a = rnd() * 6.28; A.dir = [Math.cos(a), Math.sin(a)]; }
      }
      A.dodge -= dt;
      return A.dodge > 0 ? A.dodgeDir : A.dir;
    }

    function update(dt, s) {
      if (done) return;
      tanks.forEach(t => { t.cd = Math.max(0, t.cd - dt); });
      parts.forEach(p => { p.x += p.vx * dt; p.y += p.vy * dt; p.life -= dt; }); parts = parts.filter(p => p.life > 0);
      if (phase === "setup") {
        if (s.hit.left || s.hit.right || s.hit.up || s.hit.down) { bestOf = bestOf === 3 ? 5 : 3; api.sfx(500); }
        if (s.hit.a) { begin(bestOf); api.sfx(700); }
        return;
      }
      if (phase === "ready") { timer -= dt; if (timer <= 0) { phase = "fight"; fightFlash = 0.8; } return; }
      if (phase === "roundEnd") {
        timer -= dt; bullets.forEach(b => stepBullet(b, dt)); bullets = bullets.filter(b => b.alive !== false);
        if (timer <= 0) {
          if (matchOver) {
            const w = nameOf(wins);
            done = { game: "tanks", score: wins.slice(), winner: w, mode: twoP ? "2 players" : "vs BMO", text: `${w} wins the match!`, say: `${w} wins the match! Good game!` };
          } else { round++; newRound(); }
        }
        return;
      }
      // ---- fight
      fightFlash = Math.max(0, fightFlash - dt);
      const human = i => (twoP ? (i === 0 ? s.p1 : s.p2) : s);       // 1 player: either Joy-Con drives player 1
      for (const tk of tanks) {
        if (!tk.alive) continue;
        let mx = 0, my = 0;
        if (tk.i === 1 && !twoP) {
          const v = ai(tk, tanks[0], dt); mx = v[0]; my = v[1];
        } else {
          const inp = human(tk.i), d = inp.down;
          mx = (d.right ? 1 : 0) - (d.left ? 1 : 0); my = (d.down ? 1 : 0) - (d.up ? 1 : 0);
          if ((mx || my) && !d.b) turn(tk, Math.atan2(my, mx), TURN, dt);          // hold B to keep your aim while moving
          if (inp.hit.a) fire(tk);
        }
        moveTank(tk, mx, my, dt);
      }
      // powerups
      spawnT -= dt;
      if (spawnT <= 0 && powers.length < 2) {
        spawnT = 7 + rnd() * 5;
        for (let tries = 0; tries < 30; tries++) {
          const c = 1 + Math.floor(rnd() * (COLS - 2)), r = 1 + Math.floor(rnd() * (ROWS - 2)), x = c * CELL + CELL / 2, y = r * CELL + CELL / 2;
          if (walls[r][c] || tanks.some(t => Math.hypot(t.x - x, t.y - y) < 110)) continue;
          powers.push({ x, y, type: rnd() < 0.5 ? "rocket" : "grape", ttl: 14 }); break;
        }
      }
      powers.forEach(p => { p.ttl -= dt; });
      powers = powers.filter(p => {
        if (p.ttl <= 0) return false;
        const tk = tanks.find(t => t.alive && Math.hypot(t.x - p.x, t.y - p.y) < TR + 12);
        if (tk) { tk.type = p.type; tk.ammo = 3; api.sfx(900); return false; }
        return true;
      });
      // bullets
      bullets.forEach(b => { b.age += dt; stepBullet(b, dt); if (b.age > 20) b.alive = false; });
      for (let i = 0; i < bullets.length; i++) for (let j = i + 1; j < bullets.length; j++) {     // bullets of different tanks cancel out
        const a = bullets[i], b = bullets[j];
        if (a.alive !== false && b.alive !== false && a.owner !== b.owner && Math.hypot(a.x - b.x, a.y - b.y) < BR * 2) { a.alive = b.alive = false; boom(a.x, a.y, "#444"); }
      }
      bullets = bullets.filter(b => b.alive !== false);
      // round end: last tank standing scores; both gone = draw
      const alive = tanks.filter(t => t.alive);
      if (alive.length <= 1) {
        phase = "roundEnd"; timer = 1.9;
        if (alive.length === 0) banner = "Both tanks are out: draw!";
        else { wins[alive[0].i]++; banner = `${NAMES[alive[0].i]} scores!`; if (wins[alive[0].i] >= need) matchOver = true; }
      }
    }

    function drawTank(g, tk, color) {
      g.save(); g.translate(tk.x, tk.y); g.rotate(tk.ang);
      g.fillStyle = color; g.strokeStyle = INK; g.lineWidth = 2.5;
      g.fillRect(-14, -11, 28, 22); g.strokeRect(-14, -11, 28, 22);
      g.fillStyle = INK; g.fillRect(-14, -13, 28, 3); g.fillRect(-14, 10, 28, 3);          // tracks
      g.fillStyle = tk.ammo > 0 ? (tk.type === "rocket" ? "#d62828" : "#7b2cbf") : color; g.fillRect(2, -3, 20, 6); g.strokeRect(2, -3, 20, 6);
      g.beginPath(); g.arc(0, 0, 8, 0, 7); g.fillStyle = color; g.fill(); g.stroke(); g.restore();
    }
    function draw(g) {
      g.fillStyle = BG; g.fillRect(0, 0, W, H);
      g.fillStyle = "rgba(14,61,56,.06)"; for (let r = 0; r < ROWS; r++) for (let c = 0; c < COLS; c++) if ((r + c) % 2) g.fillRect(c * CELL, r * CELL, CELL, CELL);
      if (phase === "setup") {
        label(g, "Tanks!", W / 2, 90, 64);
        label(g, twoP ? "Player 1 (blue) vs Player 2 (yellow)" : "You (blue) vs BMO (yellow)", W / 2, 150, 24);
        label(g, `◀  Best of ${bestOf}  ▶`, W / 2, 232, 46);
        label(g, "left / right to change  ·  A to start", W / 2, 290, 22);
        label(g, "stick: drive   A: fire   hold B: keep aim while you move", W / 2, 350, 18, "center", "rgba(14,61,56,.75)");
        label(g, "one hit kills (even your own ricochet!)  ·  grab powerups for 3 special shots", W / 2, 380, 16, "center", "rgba(14,61,56,.65)");
        return;
      }
      g.fillStyle = INK; for (let r = 0; r < ROWS; r++) for (let c = 0; c < COLS; c++) if (walls[r][c]) g.fillRect(c * CELL, r * CELL, CELL, CELL);
      g.fillStyle = "rgba(255,255,255,.14)"; for (let r = 0; r < ROWS; r++) for (let c = 0; c < COLS; c++) if (walls[r][c]) g.fillRect(c * CELL + 3, r * CELL + 3, CELL - 6, 6);
      powers.forEach(p => {
        const pulse = 1 + Math.sin(performance.now() / 160) * 0.12, col = p.type === "rocket" ? "#d62828" : "#7b2cbf";
        g.save(); g.translate(p.x, p.y); g.scale(pulse, pulse); g.fillStyle = "#fff"; g.strokeStyle = col; g.lineWidth = 3;
        g.beginPath(); g.arc(0, 0, 13, 0, 7); g.fill(); g.stroke(); g.fillStyle = col;
        if (p.type === "rocket") { g.beginPath(); g.moveTo(9, 0); g.lineTo(-5, -5); g.lineTo(-5, 5); g.closePath(); g.fill(); }
        else { [[-4, -3], [4, -3], [0, 4]].forEach(([x, y]) => { g.beginPath(); g.arc(x, y, 3.4, 0, 7); g.fill(); }); }
        g.restore();
      });
      tanks.forEach((tk, i) => { if (tk.alive) drawTank(g, tk, COLORS[i]); });
      bullets.forEach(b => {
        if (b.type === "rocket") { g.save(); g.translate(b.x, b.y); g.rotate(Math.atan2(b.vy, b.vx)); g.scale(BR / 4, BR / 4); g.fillStyle = "#d62828"; g.fillRect(-7, -3, 12, 6); g.fillStyle = HI; g.fillRect(-11, -2, 4, 4); g.restore(); }
        else { g.fillStyle = INK; g.beginPath(); g.arc(b.x, b.y, BR, 0, 7); g.fill(); g.strokeStyle = "#fff"; g.lineWidth = 1; g.stroke(); }
      });
      parts.forEach(p => { g.globalAlpha = Math.max(0, Math.min(1, p.life * 2)); g.fillStyle = p.color; g.fillRect(p.x - 3, p.y - 3, 6, 6); }); g.globalAlpha = 1;
      // HUD, drawn on the top wall
      const pips = (x, i, dir) => {
        for (let k = 0; k < need; k++) { g.beginPath(); g.arc(x + dir * k * 22, 16, 8, 0, 7); g.fillStyle = k < wins[i] ? COLORS[i] : "rgba(255,255,255,.25)"; g.fill(); g.strokeStyle = "#fff"; g.lineWidth = 2; g.stroke(); }
      };
      pips(60, 0, 1); pips(W - 60, 1, -1);
      label(g, NAMES[0], 60, 38, 11, "left", "#fff"); label(g, NAMES[1], W - 60, 38, 11, "right", "#fff");
      label(g, `best of ${bestOf}`, W / 2, 16, 16, "center", "#fff");
      tanks.forEach((tk, i) => { if (tk.alive && tk.ammo > 0) label(g, `${tk.type === "rocket" ? "ROCKET" : "GRAPE"} x${tk.ammo}`, i === 0 ? 160 : W - 160, 16, 14, i === 0 ? "left" : "right", tk.type === "rocket" ? "#ffb4a2" : "#d8b4fe"); });
      if (phase === "ready") label(g, banner + " - get ready!", W / 2, H / 2 - 5, 34, "center", "#fff");
      else if (phase === "fight" && fightFlash > 0) label(g, "FIGHT!", W / 2, H / 2, 54, "center", "#fff");
      else if (phase === "roundEnd") { g.fillStyle = "rgba(14,61,56,.55)"; g.fillRect(0, H / 2 - 36, W, 72); label(g, banner, W / 2, H / 2, 38, "center", "#fff"); }
    }
    return { name: "Tanks", hint: "", update, draw, result: () => done,
             _state: { get tanks() { return tanks; }, get bullets() { return bullets; }, get powers() { return powers; }, get phase() { return phase; }, get wins() { return wins; }, get walls() { return walls; }, get need() { return need; } },
             _test: { begin, fire, newRound, stepBullet, setWins: (a, b) => { wins = [a, b]; } } };
  };

  return api;
})();
if (typeof module !== "undefined") module.exports = BMOGames;
