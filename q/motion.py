"""Pick-up and shake detection from accelerometer samples (units: g). No hardware code here, so it can be tested anywhere.

  det = Detector(load())            # load() reads the thresholds that imu_calibrate.py saved (or sensible defaults)
  kind = det.feed(t_seconds, (ax, ay, az))      # call for every sample (~50 Hz); returns None, "picked_up" or "shaken"

How it decides
  shaken     : the acceleration with gravity removed reverses direction several times within one second, hard enough.
  picked_up  : BMO is tilted away from its resting orientation for a moment, OR it gets an up-then-down (or down-then-up)
               bump in total force (a lift and set-down) -- and it is not being shaken.
  A pick-up is reported once; BMO must come back to rest before it can report another.
Thresholds come from calibration (imu_calibrate.py), because every sensor mounting and every pair of hands is different."""
import json
import math
import os
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
CAL_FILE = os.path.join(os.environ.get("BMO_DATA", os.path.join(HERE, "bmo_data")), "imu_cal.json")

DEFAULTS = dict(
    rest=[0.0, 0.0, 1.0],   # gravity vector when BMO sits still (g)
    g0=1.0,                 # its length (sensors are never exactly 1.000)
    tilt_deg=18.0,          # tilt away from rest that counts as "picked up"
    lift_dev=0.12,          # total-force bump (g) that counts as a lift or set-down
    shake_amp=0.6,          # how hard each shake stroke must be (g)
    shake_rev=4,            # direction reversals within shake_window
    shake_window=1.0,       # seconds
    hold_s=0.3,             # how long a tilt must last
)


def load(path=CAL_FILE):
    try:
        with open(path) as f:
            return dict(DEFAULTS, **json.load(f))
    except Exception:
        return dict(DEFAULTS)


def save(cfg, path=CAL_FILE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(cfg, f, indent=2)


def norm(v):
    return math.sqrt(sum(x * x for x in v))


def angle_deg(a, b):
    na, nb = norm(a), norm(b)
    if na < 1e-6 or nb < 1e-6:
        return 0.0
    c = sum(x * y for x, y in zip(a, b)) / (na * nb)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


class Detector:
    SETTLE = 0.6            # wait this long after a possible pick-up, in case it turns out to be the start of a shake
    TAU = 0.5               # gravity estimate smoothing (seconds)

    def __init__(self, cfg=None):
        self.c = dict(DEFAULTS, **(cfg or {}))
        self.lp = None                       # slow average of the samples = gravity direction
        self.hist = deque()                  # (t, (hx, hy, hz)): samples with gravity removed
        self.t_prev = None
        self.tilt_since = None
        self.armed = True
        self.home_since = None
        self.t_pos = self.t_neg = None
        self.pending = None                  # time at which a pick-up is reported (unless a shake shows up first)
        self.quiet_until = 0.0

    def _reversals(self, t):
        """Largest number of direction reversals on any axis in the last shake_window seconds."""
        c, best = self.c, 0
        thr = c["shake_amp"] * 0.5
        for ax in range(3):
            last, n, peak = 0, 0, 0.0
            for _, h in self.hist:
                v = h[ax]
                peak = max(peak, abs(v))
                if abs(v) > thr:
                    s = 1 if v > 0 else -1
                    if last and s != last:
                        n += 1
                    last = s
            if peak >= c["shake_amp"]:
                best = max(best, n)
        return best

    def feed(self, t, a):
        c = self.c
        dt = 0.02 if self.t_prev is None else max(1e-3, t - self.t_prev)
        self.t_prev = t
        if self.lp is None:
            self.lp = list(a)
        k = dt / (self.TAU + dt)
        self.lp = [l + k * (x - l) for l, x in zip(self.lp, a)]
        h = tuple(x - l for x, l in zip(a, self.lp))
        self.hist.append((t, h))
        while self.hist and t - self.hist[0][0] > c["shake_window"]:
            self.hist.popleft()

        # ---- shake first: it must win over a pick-up that starts the same way
        revs = self._reversals(t)
        if revs >= c["shake_rev"] and t >= self.quiet_until:
            self.quiet_until = t + 1.5
            self.pending = None
            self.t_pos = self.t_neg = None
            self.armed = False
            return "shaken"
        if t < self.quiet_until:
            return None

        # ---- evidence of a pick-up
        tilt = angle_deg(self.lp, c["rest"])
        dev = norm(a) - c["g0"]
        if tilt > c["tilt_deg"]:
            if self.tilt_since is None:
                self.tilt_since = t
        else:
            self.tilt_since = None
        if dev > c["lift_dev"]:
            self.t_pos = t
        if dev < -c["lift_dev"]:
            self.t_neg = t
        tilted = self.tilt_since is not None and t - self.tilt_since >= c["hold_s"]
        bumped = self.t_pos is not None and self.t_neg is not None and abs(self.t_pos - self.t_neg) < 1.5
        if self.armed and self.pending is None and (tilted or bumped):
            self.pending = t + self.SETTLE

        # ---- re-arm once BMO is back at rest
        if tilt < c["tilt_deg"] * 0.6 and not bumped:
            self.home_since = self.home_since or t
            if t - self.home_since > 1.0:
                self.armed = True
        else:
            self.home_since = None

        if self.pending is not None and t >= self.pending:
            self.pending = None
            self.t_pos = self.t_neg = None
            if revs < 2:                                   # not part of a shake
                self.armed = False
                return "picked_up"
        return None


def calibrate(rest, lifts, shakes):
    """rest: list of (ax,ay,az); lifts / shakes: lists of recordings, each a list of (t,(ax,ay,az)). Returns a config dict."""
    n = len(rest)
    r = [sum(s[i] for s in rest) / n for i in range(3)]
    g0 = norm(r)
    noise = (sum((norm(s) - g0) ** 2 for s in rest) / n) ** 0.5

    def median(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2]
    lift_peaks, tilts = [], []
    for rec in lifts:
        lift_peaks.append(max(abs(norm(a) - g0) for _, a in rec))
        tilts.append(max(angle_deg(a, r) for _, a in rec))
    shake_peaks = []
    for rec in shakes:
        mean = [sum(a[i] for _, a in rec) / len(rec) for i in range(3)]
        shake_peaks.append(max(abs(a[i] - mean[i]) for _, a in rec for i in range(3)))
    cfg = dict(DEFAULTS, rest=[round(x, 4) for x in r], g0=round(g0, 4))
    floor = max(0.05, noise * 8)                          # never trigger on sensor noise
    if lift_peaks:
        cfg["lift_dev"] = round(min(0.3, max(floor, 0.5 * median(lift_peaks))), 3)
    if tilts:
        cfg["tilt_deg"] = round(min(25.0, max(8.0, 0.5 * median(tilts))), 1)
    if shake_peaks:
        cfg["shake_amp"] = round(min(1.0, max(floor * 2, 0.4 * median(shake_peaks))), 3)
    cfg["noise_g"] = round(noise, 4)
    return cfg
