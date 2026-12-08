"""Guided IMU calibration: teaches BMO what "sitting still", "being picked up" and "being shaken" feel like.

  python imu_calibrate.py --sim        # try it with a simulated sensor (no hardware needed)
  python imu_calibrate.py              # real sensor (needs a sample source, see get_source())
  python imu_calibrate.py --live       # after calibrating: just print what the detector sees (Ctrl+C to stop)

Steps: (1) set BMO down and leave it still, (2) lift it up and put it down 3 times, (3) shake it 3 times.
Afterwards the recordings are replayed through the detector as a check, and the thresholds are saved to bmo_data/imu_cal.json,
which q/main.py's motion reflex loads."""
import math
import random
import sys
import time

import motion

RATE = 50.0


# ---------------------------------------------------------------- sample sources
class SimSource:
    """A pretend sensor that behaves like a hand moving BMO, so the program and the detector can be tried anywhere."""

    def __init__(self):
        self.stage_name, self.t0 = "rest", 0.0

    def stage(self, name):
        self.stage_name, self.t0 = name, 0.0

    def read(self, dt=1 / RATE):
        self.t0 += dt
        t = self.t0
        n = lambda: random.gauss(0, 0.01)
        ax, ay, az = n(), n(), 1.0 + n()
        if self.stage_name == "lift":
            if 0.8 < t < 1.8:
                az += 0.25 * math.sin(2 * math.pi * (t - 0.8))                    # up, then down
            tilt = math.radians(25) * max(0.0, min(1.0, (t - 0.8) / 0.5, (3.2 - t) / 0.5))
            ay, az = az * math.sin(tilt) + ay, az * math.cos(tilt)
        elif self.stage_name == "shake" and 0.5 < t < 2.5:
            ax += 1.3 * math.sin(2 * math.pi * 4 * t)
        return (ax, ay, az)


def get_source(sim):
    if sim:
        return SimSource()
    raise SystemExit(
        "No real IMU source is wired in yet.\n"
        "BMO's IMU is on the microcontroller side of the Uno Q, so something must carry its samples to this program\n"
        "(see the notes in the chat / SETUP.md). Until then:  python imu_calibrate.py --sim")


# ---------------------------------------------------------------- recording
def record(src, seconds, label):
    if hasattr(src, "stage"):
        src.stage(label)
    out, t = [], 0.0
    t_start = time.monotonic()
    while t < seconds:
        a = src.read()
        out.append((t, a))
        t += 1 / RATE
        if not isinstance(src, SimSource):
            time.sleep(max(0, t_start + t - time.monotonic()))
    return out


def countdown(msg, secs=3, sim=False):
    print("\n" + msg)
    for i in range(secs, 0, -1):
        print(f"  starting in {i}...", flush=True)
        if not sim:
            time.sleep(1)
    print("  GO", flush=True)


def replay(cfg, recs, settle):
    """Feed recordings (after `settle` seconds of rest) through a fresh detector; return the events it reports."""
    found = []
    for rec in recs:
        det = motion.Detector(cfg)
        t = 0.0
        for _ in range(int(settle * RATE)):
            det.feed(t, cfg["rest"])
            t += 1 / RATE
        ev = []
        for _, a in rec:
            k = det.feed(t, a)
            t += 1 / RATE
            if k:
                ev.append(k)
        found.append(ev)
    return found


def main():
    sim = "--sim" in sys.argv
    src = get_source(sim)
    if "--live" in sys.argv:
        det = motion.Detector(motion.load())
        print("watching; pick BMO up or shake it. Ctrl+C to stop")
        t = 0.0
        while True:
            k = det.feed(t, src.read())
            t += 1 / RATE
            if k:
                print(f"{t:7.2f}s  {k}")
            time.sleep(1 / RATE)

    countdown("STEP 1/3  Set BMO down in its normal resting position and do not touch it (4 seconds).", sim=sim)
    rest = [a for _, a in record(src, 4, "rest")]
    lifts = []
    for i in range(3):
        countdown(f"STEP 2/3  Lift {i + 1} of 3: pick BMO up about 20 cm, hold it a moment, put it back down (4 seconds).", sim=sim)
        lifts.append(record(src, 4, "lift"))
    shakes = []
    for i in range(3):
        countdown(f"STEP 3/3  Shake {i + 1} of 3: shake BMO side to side, like you mean it (3 seconds).", sim=sim)
        shakes.append(record(src, 3, "shake"))

    cfg = motion.calibrate(rest, lifts, shakes)
    print("\nWhat BMO learned:")
    for k in ("rest", "g0", "noise_g", "tilt_deg", "lift_dev", "shake_amp", "shake_rev"):
        print(f"  {k:10s} {cfg[k]}")

    ok_lift = replay(cfg, lifts, 2)
    ok_shake = replay(cfg, shakes, 2)
    ok_rest = replay(cfg, [[(0, a) for a in rest[:150]]], 0)
    print("\nCheck (replaying what you just did):")
    print("  lifts  ->", ok_lift, " (want picked_up each time)")
    print("  shakes ->", ok_shake, " (want shaken each time)")
    print("  rest   ->", ok_rest, " (want nothing)")
    good = (all(e == ["picked_up"] for e in ok_lift) and all("shaken" in e and "picked_up" not in e for e in ok_shake)
            and ok_rest == [[]])
    if sim and "--save" not in sys.argv:
        print("\n(simulation: not saved. Add --save to write the file anyway.)")
        return
    motion.save(cfg)
    print(f"\nSaved to {motion.CAL_FILE}")
    print("All three checks passed." if good else "Some checks failed: redo the steps with clearer motions, or tell Claude what you saw.")


if __name__ == "__main__":
    main()
