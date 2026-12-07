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

  return api;
})();
if (typeof module !== "undefined") module.exports = BMOGames;
