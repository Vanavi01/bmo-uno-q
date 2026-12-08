"""BMO live camera feed + person-detection "decision view". Runs on the Q (OpenCV 4.x, numpy, standard library only).

  python camera_feed.py --selftest        check the camera: devices, resolution, fps, brightness, a saved snapshot, detector speed
  python camera_feed.py                   live feed on  http://<q-ip>:8090/?k=<key>   (the key is printed; open that exact link once)
  python camera_feed.py --demo EMPTY.jpg PERSON.jpg    no camera: loops two photos so you can watch the decision view work

What you see (video + a panel next to it): green boxes where the network sees a person, grey boxes for weak guesses that were
IGNORED (below the confidence threshold), the last few "looks" as dots, the arrival/leave decision, the greeting cooldown, and a
timeline that explains every decision in plain words. Sliders change the threshold and cooldown live.

Privacy: frames stay on your network. The server needs the access key, nothing is saved unless you press Snapshot, and nothing
is sent through MQTT. Bind to this machine only with  --host 127.0.0.1.

Models (one-time download into q/models/ on the Q):
  deploy.prototxt                  https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/master/deploy.prototxt
  mobilenet_iter_73000.caffemodel  https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/master/mobilenet_iter_73000.caffemodel
OpenCV must be 4.x (5.x removed Caffe support):  pip install "opencv-python-headless<5"
"""
import argparse
import collections
import glob
import json
import os
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.environ.get("BMO_MODELS", os.path.join(HERE, "models"))
PROTO, WEIGHTS = os.path.join(MODEL_DIR, "deploy.prototxt"), os.path.join(MODEL_DIR, "mobilenet_iter_73000.caffemodel")
DATA_DIR = os.environ.get("BMO_DATA", os.path.join(HERE, "bmo_data"))
PERSON_CLASS, WEAK = 15, 0.20            # class 15 = person; guesses below WEAK are not even drawn
GREETINGS = ["Hey, what's up?", "Oh! Hi hi! What's up?", "Hello! BMO sees you!"]


# ------------------------------------------------------------------------------------------ the same arrival logic BMO uses
class Presence:
    """Debounced arrived/left. Present after `hits_needed` of the last `window` looks saw a person; gone after `absent_after`
    seconds with none; `arrived` only fires if `cooldown` seconds passed since the last greeting."""

    def __init__(self, hits_needed=2, window=3, absent_after=25.0, cooldown=300.0):
        self.hits_needed, self.window, self.absent_after, self.cooldown = hits_needed, window, absent_after, cooldown
        self.recent = collections.deque(maxlen=window)
        self.present, self.last_seen, self.last_greeted = False, None, None

    def update(self, now, seen):
        self.recent.append(bool(seen))
        if seen:
            self.last_seen = now
        if not self.present:
            if sum(self.recent) >= self.hits_needed:
                self.present = True
                if self.last_greeted is None or now - self.last_greeted >= self.cooldown:
                    self.last_greeted = now
                    return "arrived"
                return "arrived_quiet"
        elif self.last_seen is not None and now - self.last_seen >= self.absent_after:
            self.present = False
            self.recent.clear()
            return "left"
        return None


class Detector:
    def __init__(self):
        if not hasattr(cv2.dnn, "readNetFromCaffe"):
            raise RuntimeError(f"OpenCV {cv2.__version__} cannot read Caffe models (removed in OpenCV 5). Run: pip install 'opencv-python-headless<5'")
        if not (os.path.exists(PROTO) and os.path.exists(WEIGHTS)):
            raise FileNotFoundError(f"model files missing in {MODEL_DIR} (see the top of this file)")
        self.net = cv2.dnn.readNetFromCaffe(PROTO, WEIGHTS)

    def people(self, frame, conf=WEAK):
        h, w = frame.shape[:2]
        self.net.setInput(cv2.dnn.blobFromImage(cv2.resize(frame, (300, 300)), 0.007843, (300, 300), 127.5))
        out = self.net.forward()[0, 0]
        res = [(float(d[2]), (max(0, int(d[3] * w)), max(0, int(d[4] * h)), min(w - 1, int(d[5] * w)), min(h - 1, int(d[6] * h))))
               for d in out if int(d[1]) == PERSON_CLASS and d[2] >= conf]
        return sorted(res, reverse=True)


# ------------------------------------------------------------------------------------------ cameras
def list_cameras():
    out = []
    for d in sorted(glob.glob("/sys/class/video4linux/video*")):
        try:
            out.append(("/dev/" + os.path.basename(d), open(os.path.join(d, "name")).read().strip()))
        except Exception:
            pass
    return out


def find_camera():
    env = os.environ.get("BMO_CAMERA")
    if env:
        return env
    for p in sorted(glob.glob("/dev/v4l/by-id/*index0")):
        return p
    for path, name in list_cameras():            # skip the Q's built-in codec nodes
        if "venus" not in name.lower():
            return path
    return "/dev/video0"


class CamSource:
    def __init__(self, path, size):
        self.path, self.size, self.cap, self.tried = path, size, None, 0
        self.name = path

    def read(self):
        if self.cap is None or not self.cap.isOpened():
            if time.time() - self.tried < 3:
                time.sleep(0.3)
                return None
            self.tried = time.time()
            self.cap = cv2.VideoCapture(self.path, cv2.CAP_V4L2)
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.size[0])
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.size[1])
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        ok, frame = self.cap.read()
        if not ok:
            self.cap.release()
            self.cap = None
            return None
        return frame


class DemoSource:
    """No camera: 6 s of the empty photo, 14 s of the person photo, 20 s of the empty photo, repeat. A little noise keeps it 'live'."""

    def __init__(self, empty, person, size):
        load = lambda p: cv2.resize(cv2.imread(p), size)
        self.empty, self.person, self.size, self.t0, self.name = load(empty), load(person), size, time.time(), "demo photos"

    def read(self):
        time.sleep(1 / 15)
        t = (time.time() - self.t0) % 40
        img = self.person if 6 <= t < 20 else self.empty
        noise = np.random.randint(-6, 7, img.shape, dtype=np.int16)
        return np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8)


# ------------------------------------------------------------------------------------------ the feed
class Feed:
    def __init__(self, source, size=(640, 480), conf=0.5, cooldown=300.0, interval=1.0, absent_after=25.0, fps=10,
                 busy=lambda: False, on_arrive=None, on_leave=None):
        self.src, self.size, self.conf, self.interval, self.fps, self.busy = source, size, conf, interval, fps, busy
        self.det = Detector()
        self.pres = Presence(cooldown=cooldown, absent_after=absent_after)
        self.on_arrive, self.on_leave = on_arrive, on_leave
        self.lock, self.render_lock = threading.Lock(), threading.Lock()
        self.frame, self.frame_t, self.cam_fps, self.frames = None, 0.0, 0.0, 0
        self.dets, self.dets_t, self.infer_ms, self.looks, self.paused = [], 0.0, 0.0, 0, False
        self.status, self.status_until, self.greeting = "empty", 0.0, ""
        self.events = collections.deque(maxlen=14)
        self.jpeg, self.jpeg_t, self.clients, self.last_kind = None, 0.0, 0, None
        self.started = time.time()
        self.log("started: the camera loop, the detector and the decision log are running", "info")

    # ---- logging / config
    def log(self, text, kind="info"):
        with self.lock:
            self.events.appendleft({"t": time.strftime("%H:%M:%S"), "text": text, "kind": kind})

    def set_config(self, conf=None, cooldown=None, interval=None, absent_after=None):
        if conf is not None:
            self.conf = min(0.95, max(0.2, float(conf)))
        if cooldown is not None:
            self.pres.cooldown = min(3600.0, max(0.0, float(cooldown)))
        if interval is not None:
            self.interval = min(10.0, max(0.3, float(interval)))
        if absent_after is not None:
            self.pres.absent_after = min(600.0, max(2.0, float(absent_after)))

    def reset(self):
        self.pres = Presence(cooldown=self.pres.cooldown, absent_after=self.pres.absent_after)
        self.log("presence reset: BMO forgets who was here and when it last said hello", "info")

    # ---- threads
    def start(self):
        for fn in (self._capture_loop, self._detect_loop):
            threading.Thread(target=fn, daemon=True).start()
        return self

    def _capture_loop(self):
        n, t0 = 0, time.time()
        while True:
            try:
                frame = self.src.read()
                if frame is None:
                    continue
                if (frame.shape[1], frame.shape[0]) != self.size:
                    frame = cv2.resize(frame, self.size)
                with self.lock:
                    self.frame, self.frame_t = frame, time.time()
                n += 1
                self.frames += 1
                if time.time() - t0 >= 2:
                    self.cam_fps, n, t0 = n / (time.time() - t0), 0, time.time()
            except Exception as e:
                self.log(f"camera error: {e}", "error")
                time.sleep(2)

    def _detect_loop(self):
        while True:
            time.sleep(self.interval)
            if self.paused or self.busy():
                continue
            try:
                self._look()
            except Exception as e:
                self.log(f"detector error: {e}", "error")
                time.sleep(2)

    def _look(self):
        with self.lock:
            frame = None if self.frame is None else self.frame.copy()
        if frame is None:
            return
        t0 = time.time()
        res = self.det.people(frame, WEAK)
        ms = (time.time() - t0) * 1000
        now = time.time()
        strong = [c for c, _ in res if c >= self.conf]
        seen = bool(strong)
        ev = self.pres.update(now, seen)
        with self.lock:
            self.dets, self.dets_t, self.infer_ms, self.looks = res, now, ms, self.looks + 1
        n = self.looks
        if seen:
            self.log(f"look {n}: person {strong[0]:.2f} (needs {self.conf:.2f}) → counts as a HIT ({sum(self.pres.recent)} of {self.pres.window} looks)", "hit")
            self.last_kind = "hit"
        elif res:
            self.log(f"look {n}: only a weak guess ({res[0][0]:.2f} < {self.conf:.2f}) → ignored", "weak")
            self.last_kind = "weak"
        elif self.last_kind != "none":
            self.log(f"look {n}: nobody in view", "none")
            self.last_kind = "none"
        if ev == "arrived":
            self.greeting = GREETINGS[self.looks % len(GREETINGS)]
            self.log(f"ARRIVED: {self.pres.hits_needed} hits → BMO says \"{self.greeting}\" (next greeting allowed in {self.pres.cooldown:.0f} s)", "greet")
            self._set_status("greeted", 5)
            if self.on_arrive:
                self.on_arrive(self.greeting)
        elif ev == "arrived_quiet":
            self.log(f"ARRIVED again, but BMO greeted {now - self.pres.last_greeted:.0f} s ago (cooldown {self.pres.cooldown:.0f} s) → stays quiet", "quiet")
            self._set_status("quiet", 5)
        elif ev == "left":
            self.log(f"LEFT: nobody seen for {self.pres.absent_after:.0f} s → BMO relaxes", "left")
            self._set_status("left", 5)
            if self.on_leave:
                self.on_leave()

    def _set_status(self, s, secs):
        self.status, self.status_until = s, time.time() + secs

    # ---- what the UI shows
    def snapshot(self):
        now = time.time()
        p = self.pres
        since = None if p.last_greeted is None else now - p.last_greeted
        left = 0.0 if since is None else max(0.0, p.cooldown - since)
        if now < self.status_until:
            status = self.status
        elif p.present:
            status = "present"
        elif sum(p.recent) > 0:
            status = "confirming"
        else:
            status = "empty"
        with self.lock:
            dets, dets_t = list(self.dets), self.dets_t
            events = list(self.events)
        return {
            "status": status, "greeting": self.greeting, "events": events,
            "cam": {"fps": round(self.cam_fps, 1), "w": self.size[0], "h": self.size[1], "source": getattr(self.src, "name", "?"), "age": round(now - self.frame_t, 1) if self.frame_t else None},
            "detect": {"conf": self.conf, "interval": self.interval, "infer_ms": round(self.infer_ms), "looks": self.looks, "paused": self.paused},
            "people": [{"conf": round(c, 2), "counts": c >= self.conf, "box": list(b)} for c, b in dets] if now - dets_t < 4 else [],
            "hits": list(p.recent), "need": p.hits_needed, "window": p.window,
            "presence": {"present": p.present, "last_seen_ago": None if p.last_seen is None else round(now - p.last_seen, 1), "absent_after": p.absent_after,
                         "cooldown": p.cooldown, "cooldown_left": round(left), "ready_to_greet": left <= 0},
        }

    STATUS = {"empty": ("NOBODY HERE", (150, 150, 150)), "confirming": ("SOMEONE? CONFIRMING...", (0, 200, 255)), "present": ("SOMEONE IS HERE", (70, 200, 70)),
              "greeted": ("ARRIVED: BMO GREETS!", (0, 215, 255)), "quiet": ("ARRIVED: STAYS QUIET", (255, 180, 80)), "left": ("THEY LEFT", (200, 120, 255))}

    def _draw(self, frame, st):
        h, w = frame.shape[:2]
        k = w / 640.0
        font = cv2.FONT_HERSHEY_SIMPLEX
        text, color = self.STATUS[st["status"]]
        for pr in st["people"]:                                              # boxes: green = counted, grey = ignored
            x1, y1, x2, y2 = pr["box"]
            col = (70, 220, 70) if pr["counts"] else (170, 170, 170)
            cv2.rectangle(frame, (x1, y1), (x2, y2), col, max(1, int((3 if pr["counts"] else 1) * k)))
            tag = f"person {pr['conf']:.2f}" if pr["counts"] else f"{pr['conf']:.2f} < {self.conf:.2f} ignored"
            (tw, th), _ = cv2.getTextSize(tag, font, 0.5 * k, 1)
            cv2.rectangle(frame, (x1, max(0, y1 - th - 8)), (x1 + tw + 8, y1), col, -1)
            cv2.putText(frame, tag, (x1 + 4, max(th + 2, y1 - 5)), font, 0.5 * k, (0, 0, 0), 1, cv2.LINE_AA)
        cv2.rectangle(frame, (0, 0), (w - 1, h - 1), color, max(2, int(5 * k)))
        ov = frame.copy()                                                    # translucent panels
        cv2.rectangle(ov, (0, 0), (w, int(26 * k)), (0, 0, 0), -1)
        cv2.rectangle(ov, (0, h - int(70 * k)), (w, h), (0, 0, 0), -1)
        cv2.addWeighted(ov, 0.55, frame, 0.45, 0, frame)
        top = f"BMO eyes  {time.strftime('%H:%M:%S')}   cam {st['cam']['fps']:.0f} fps   look every {self.interval:.1f}s ({st['detect']['infer_ms']} ms)   need conf >= {self.conf:.2f}"
        cv2.putText(frame, top, (8, int(18 * k)), font, 0.45 * k, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(frame, text, (10, h - int(40 * k)), font, 0.85 * k, color, max(1, int(2 * k)), cv2.LINE_AA)
        for i in range(st["window"]):                                        # the last looks as dots
            hit = i < len(st["hits"]) and st["hits"][i]
            cx = 14 + i * int(22 * k)
            cv2.circle(frame, (cx, h - int(16 * k)), int(7 * k), (70, 220, 70) if hit else (120, 120, 120), -1 if hit else 2)
        pres = st["presence"]
        cd = "ready to greet" if pres["ready_to_greet"] else f"greeting cooldown {pres['cooldown_left']} s"
        sub = f"last {st['window']} looks (need {st['need']}) | {cd}" + (f" | \"{st['greeting']}\"" if st["status"] == "greeted" else "")
        cv2.putText(frame, sub, (14 + st["window"] * int(22 * k) + 6, h - int(11 * k)), font, 0.45 * k, (230, 230, 230), 1, cv2.LINE_AA)

    def get_jpeg(self):
        """Latest frame with the decision overlay, JPEG-encoded. Cached for ~60 ms so many viewers cost one encode."""
        with self.render_lock:
            if self.jpeg is not None and time.time() - self.jpeg_t < 0.06:
                return self.jpeg
            with self.lock:
                frame = None if self.frame is None else self.frame.copy()
            if frame is None:
                frame = np.zeros((self.size[1], self.size[0], 3), np.uint8)
                cv2.putText(frame, "waiting for the camera...", (20, self.size[1] // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            self._draw(frame, self.snapshot())
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 72])
            self.jpeg, self.jpeg_t = buf.tobytes(), time.time()
            return self.jpeg


# ------------------------------------------------------------------------------------------ the web page
PAGE = r"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BMO eyes</title><style>
 body{margin:0;background:#0e3d38;color:#e8fff8;font-family:system-ui;padding:10px;max-width:980px;margin:auto}
 h2{margin:4px 0 8px}.wrap{display:flex;flex-wrap:wrap;gap:12px}.vid{flex:1 1 480px}.side{flex:1 1 300px}
 img{width:100%;border-radius:10px;background:#000;display:block}
 .card{background:rgba(255,255,255,.08);border-radius:10px;padding:10px;margin-bottom:10px}
 #status{font-size:22px;font-weight:800}.dots span{display:inline-block;width:16px;height:16px;border-radius:50%;margin-right:6px;border:2px solid #789;vertical-align:middle}
 .dots span.on{background:#46d246;border-color:#46d246}
 .ev{font-family:ui-monospace,monospace;font-size:12px;margin:3px 0;padding:3px 6px;border-radius:5px;background:rgba(255,255,255,.06)}
 .ev.hit{border-left:4px solid #46d246}.ev.weak{border-left:4px solid #aaa}.ev.greet{border-left:4px solid #ffd166;background:rgba(255,209,102,.18)}
 .ev.quiet{border-left:4px solid #ffb450}.ev.left{border-left:4px solid #c878ff}.ev.none{border-left:4px solid #556}.ev.error{border-left:4px solid #f55;background:rgba(255,80,80,.2)}
 label{display:block;font-size:13px;margin-top:8px}input[type=range]{width:100%}button{font-size:14px;padding:7px 10px;border-radius:8px;border:0;margin:4px 4px 0 0;font-weight:700}
 a{color:#8fe3cf}
</style></head><body>
<h2>BMO eyes <small style="font-weight:400;font-size:13px">(live, local network only)</small></h2>
<div class="wrap"><div class="vid"><img id="v" src="/video" alt="live video"></div>
<div class="side">
 <div class="card"><div id="status">...</div><div class="dots" id="dots" style="margin:8px 0"></div><div id="detail" style="font-size:13px;line-height:1.5"></div></div>
 <div class="card"><b>Tuning</b>
  <label>Confidence needed: <b id="cv"></b><input id="conf" type="range" min="0.2" max="0.95" step="0.05"></label>
  <label>Greeting cooldown (s): <b id="cdv"></b><input id="cd" type="range" min="0" max="600" step="5"></label>
  <label>Look every (s): <b id="iv"></b><input id="int" type="range" min="0.3" max="5" step="0.1"></label>
  <label>Gone after (s): <b id="av"></b><input id="abs" type="range" min="2" max="120" step="1"></label>
  <button id="reset">Reset presence</button><a href="/snapshot.jpg" download="bmo_snapshot.jpg"><button>Save snapshot</button></a></div>
 <div class="card"><b>Why BMO did what it did</b><div id="events" style="margin-top:6px"></div></div>
</div></div>
<script>
const $ = id => document.getElementById(id); let editing = 0;
const send = (cfg) => fetch("/api/config", { method: "POST", body: JSON.stringify(cfg) });
[["conf", "conf", "cv"], ["cd", "cooldown", "cdv"], ["int", "interval", "iv"], ["abs", "absent_after", "av"]].forEach(([id, key, out]) => {
  $(id).oninput = () => { editing = Date.now(); $(out).textContent = $(id).value; send({ [key]: +$(id).value }); }; });
$("reset").onclick = () => fetch("/api/reset", { method: "POST" });
const NAMES = { empty: "NOBODY HERE", confirming: "SOMEONE? CONFIRMING...", present: "SOMEONE IS HERE", greeted: "ARRIVED: BMO GREETS!", quiet: "ARRIVED: STAYS QUIET", left: "THEY LEFT" };
async function tick() {
  try {
    const s = await (await fetch("/api/state")).json();
    $("status").textContent = NAMES[s.status] + (s.status === "greeted" ? ` “${s.greeting}”` : "");
    $("dots").innerHTML = Array.from({ length: s.window }, (_, i) => `<span class="${s.hits[i] ? "on" : ""}"></span>`).join("") + ` <small>last ${s.window} looks, need ${s.need} to confirm</small>`;
    const p = s.presence, d = s.detect;
    $("detail").innerHTML = `camera: ${s.cam.fps} fps, ${s.cam.w}×${s.cam.h} (${s.cam.source})<br>detector: ${d.infer_ms} ms per look, ${d.looks} looks so far<br>` +
      `people in the last look: ${s.people.filter(x => x.counts).length} counted, ${s.people.filter(x => !x.counts).length} ignored<br>` +
      `last seen: ${p.last_seen_ago === null ? "never" : p.last_seen_ago + " s ago"} (gone after ${p.absent_after} s)<br>` +
      `greeting: ${p.ready_to_greet ? "ready" : "cooling down, " + p.cooldown_left + " s left"}`;
    if (Date.now() - editing > 2500) { $("conf").value = d.conf; $("cv").textContent = d.conf; $("cd").value = p.cooldown; $("cdv").textContent = p.cooldown; $("int").value = d.interval; $("iv").textContent = d.interval; $("abs").value = p.absent_after; $("av").textContent = p.absent_after; }
    $("events").innerHTML = s.events.map(e => `<div class="ev ${e.kind}">${e.t} &nbsp;${e.text}</div>`).join("");
  } catch (e) { $("status").textContent = "no connection to the Q..."; }
  setTimeout(tick, 500);
}
tick();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    feed, key = None, ""

    def log_message(self, *a):
        pass

    def _authed(self):
        q = parse_qs(urlparse(self.path).query).get("k", [""])[0]
        cookie = dict(c.strip().split("=", 1) for c in self.headers.get("Cookie", "").split(";") if "=" in c).get("bmo_k", "")
        if q == self.key:
            self._setcookie = True
            return True
        return cookie == self.key

    def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if getattr(self, "_setcookie", False):
            self.send_header("Set-Cookie", f"bmo_k={self.key}; Path=/; SameSite=Strict; HttpOnly")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._setcookie = False
        if not self._authed():
            return self._send(401, b"Open the link that was printed when camera_feed.py started (it ends in ?k=...).")
        path = urlparse(self.path).path
        if path == "/":
            return self._send(200, PAGE.encode())
        if path == "/api/state":
            return self._send(200, json.dumps(self.feed.snapshot()).encode(), "application/json")
        if path == "/snapshot.jpg":
            return self._send(200, self.feed.get_jpeg(), "image/jpeg")
        if path == "/video":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            if self._setcookie:
                self.send_header("Set-Cookie", f"bmo_k={self.key}; Path=/; SameSite=Strict; HttpOnly")
            self.end_headers()
            self.feed.clients += 1
            try:
                while True:
                    jpg = self.feed.get_jpeg()
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
                    time.sleep(1.0 / self.feed.fps)
            except Exception:
                pass
            finally:
                self.feed.clients -= 1
            return
        self._send(404, b"not found")

    def do_POST(self):
        self._setcookie = False
        if not self._authed():
            return self._send(401, b"no")
        path = urlparse(self.path).path
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        if path == "/api/config":
            self.feed.set_config(**{k: v for k, v in body.items() if k in ("conf", "cooldown", "interval", "absent_after")})
            return self._send(200, b"{}", "application/json")
        if path == "/api/reset":
            self.feed.reset()
            return self._send(200, b"{}", "application/json")
        self._send(404, b"not found")


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return socket.gethostname()


def access_key(forced=None):
    if forced:
        return forced
    path = os.path.join(DATA_DIR, "feed_key")          # kept in a file so the link stays the same between runs
    if os.path.exists(path):
        k = open(path).read().strip()
        if k:
            return k
    k = secrets.token_urlsafe(9)
    os.makedirs(DATA_DIR, exist_ok=True)
    open(path, "w").write(k)
    return k


def serve(feed, host, port, key):
    Handler.feed, Handler.key = feed, key
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    shown = host if host != "0.0.0.0" else lan_ip()
    print(f"\n  BMO eyes is live:  http://{shown}:{port}/?k={key}\n  (open that exact link; the key keeps strangers on the network out. Ctrl+C to stop)\n", flush=True)
    srv.serve_forever()


# ------------------------------------------------------------------------------------------ camera self-test
def selftest(a, size):
    rows = []
    add = lambda status, text: (rows.append((status, text)), print(f"[{status:4}] {text}", flush=True))
    print(f"OpenCV {cv2.__version__}, Python {sys.version.split()[0]}")
    cams = list_cameras()
    print("video devices:", cams or "none found")
    path = a.camera or find_camera()
    webcams = [p for p, n in cams if "venus" not in n.lower()]
    add("PASS" if webcams else "WARN", f"USB webcam node present: {webcams or 'only the Q codec nodes (is the hub in host mode and powered?)'}")
    cap = cv2.VideoCapture(path, cv2.CAP_V4L2)
    if not cap.isOpened():
        add("FAIL", f"could not open {path}")
        return finish(rows)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, size[0]); cap.set(cv2.CAP_PROP_FRAME_HEIGHT, size[1]); cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    add("PASS", f"opened {path}")
    frames, last, t0, lum, stds = 0, None, time.time(), [], []
    while time.time() - t0 < 5:
        ok, f = cap.read()
        if ok:
            frames += 1
            last = f
            g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
            lum.append(float(g.mean())); stds.append(float(g.std()))
    cap.release()
    if last is None:
        add("FAIL", "no frames arrived in 5 s")
        return finish(rows)
    fps = frames / 5.0
    add("PASS" if fps >= 8 else "WARN", f"frames: {fps:.1f} per second at {last.shape[1]}x{last.shape[0]}")
    m, sd = float(np.mean(lum)), float(np.mean(stds))
    add("FAIL" if m < 12 else "WARN" if m < 40 else "PASS", f"brightness {m:.0f}/255" + (" (nearly black: lens covered, or too dark)" if m < 40 else ""))
    add("WARN" if sd < 10 else "PASS", f"contrast {sd:.0f}" + (" (very flat: covered, blurry or blown out)" if sd < 10 else ""))
    os.makedirs(DATA_DIR, exist_ok=True)
    snap = os.path.join(DATA_DIR, "camera_test.jpg")
    t1 = time.time(); ok, buf = cv2.imencode(".jpg", last, [cv2.IMWRITE_JPEG_QUALITY, 72]); enc = (time.time() - t1) * 1000
    open(snap, "wb").write(buf.tobytes())
    add("PASS", f"saved a test frame to {snap} (JPEG encode {enc:.0f} ms): open it and check the picture looks right")
    try:
        det = Detector(); det.people(last); t2 = time.time(); res = det.people(last); ms = (time.time() - t2) * 1000
        add("PASS" if ms < 1500 else "WARN", f"person detector works: {ms:.0f} ms per look, {len(res)} person guess(es) in that frame" + (" (stand in front and run again to see one)" if not res else ""))
    except Exception as e:
        add("FAIL", f"person detector not ready: {e}")
    finish(rows)


def finish(rows):
    bad = [r for r in rows if r[0] == "FAIL"]
    print("\nRESULT:", "FAIL (" + str(len(bad)) + " problem(s) above)" if bad else "camera looks good" if not any(r[0] == "WARN" for r in rows) else "works, with warnings above")
    sys.exit(1 if bad else 0)


def main():
    ap = argparse.ArgumentParser(description="BMO live camera feed + person-detection decision view")
    ap.add_argument("--selftest", action="store_true", help="test the camera and detector, then exit")
    ap.add_argument("--demo", nargs=2, metavar=("EMPTY.jpg", "PERSON.jpg"), help="no camera: loop two photos")
    ap.add_argument("--camera", help="video device (default: auto-detect the USB webcam)")
    ap.add_argument("--size", default="640x480")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--key", help="access key (default: a random key kept in bmo_data/feed_key)")
    ap.add_argument("--conf", type=float, default=0.5)
    ap.add_argument("--cooldown", type=float, default=300.0)
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--absent-after", type=float, default=25.0)
    ap.add_argument("--fps", type=int, default=10)
    a = ap.parse_args()
    size = tuple(int(x) for x in a.size.lower().split("x"))
    if a.selftest:
        selftest(a, size)
    source = DemoSource(*a.demo, size) if a.demo else CamSource(a.camera or find_camera(), size)
    feed = Feed(source, size, a.conf, a.cooldown, a.interval, a.absent_after, a.fps,
                on_arrive=lambda g: print(f"  -> BMO would say: {g}", flush=True), on_leave=lambda: print("  -> they left", flush=True)).start()
    serve(feed, a.host, a.port, access_key(a.key))


if __name__ == "__main__":
    main()
