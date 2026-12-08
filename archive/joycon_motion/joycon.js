/* Joy-Con motion over WebHID (accelerometer + gyroscope).
 *
 * The normal Gamepad API only gives buttons and sticks. WebHID talks to the controller directly, so we can switch it
 * into "full" report mode (0x30) and turn its motion sensor on (subcommand 0x40). Protocol notes:
 * https://github.com/dekuNukem/Nintendo_Switch_Reverse_Engineering  (bluetooth_hid_subcommands_notes.md, imu_sensor_notes.md)
 *
 * IMPORTANT: in full mode the controller stops sending the simple reports Android uses for its gamepad, so normal
 * gamepad input from that Joy-Con stops until stop() is called (or it is reconnected). That is by design.
 *
 *   JoyConHID.supported()                       -> is navigator.hid available (needs https + Chrome)
 *   const devs = await JoyConHID.pick()         -> user picks Joy-Con(s) in the browser dialog
 *   const jc = new JoyConHID.Controller(devs[0]); await jc.start(); jc.onReport = r => ...; await jc.stop();
 *   report: {t, battery, buttons:{A:true,...}, samples:[{ax,ay,az (g), gx,gy,gz (deg/s)} x3], at: performance.now()}
 *   JoyConHID.Flick(opts)                       -> a spike detector for quick-draw style gestures
 */
const JoyConHID = (() => {
  const VENDOR = 0x057e, NAMES = { 0x2006: "Joy-Con (L)", 0x2007: "Joy-Con (R)", 0x2009: "Pro Controller", 0x200e: "Charging Grip" };
  const ACC = 8 / 32768, GYRO = 2000 / 32768;                  // default ranges: +-8 g, +-2000 deg/s
  const supported = () => typeof navigator !== "undefined" && "hid" in navigator;
  const delay = ms => new Promise(r => setTimeout(r, ms));
  const i16 = (d, o) => d.getInt16(o, true);

  async function pick() {
    return navigator.hid.requestDevice({ filters: [{ vendorId: VENDOR }] });
  }
  async function granted() { return supported() ? (await navigator.hid.getDevices()).filter(d => d.vendorId === VENDOR) : []; }

  // 0x30 report, as WebHID delivers it (the report ID is NOT part of event.data):
  //   0 timer | 1 battery+connection | 2..4 buttons | 5..7 left stick | 8..10 right stick | 11 vibrator | 12..47 three IMU samples
  const BTN = [["Y", 2, 0], ["X", 2, 1], ["B", 2, 2], ["A", 2, 3], ["SR", 2, 4], ["SL", 2, 5], ["R", 2, 6], ["ZR", 2, 7],
               ["Minus", 3, 0], ["Plus", 3, 1], ["RStick", 3, 2], ["LStick", 3, 3], ["Home", 3, 4], ["Capture", 3, 5],
               ["Down", 4, 0], ["Up", 4, 1], ["Right", 4, 2], ["Left", 4, 3], ["LSR", 4, 4], ["LSL", 4, 5], ["L", 4, 6], ["ZL", 4, 7]];
  function parse(view, at = (typeof performance !== "undefined" ? performance.now() : 0)) {
    if (view.byteLength < 48) return null;
    const buttons = {}; BTN.forEach(([n, byte, bit]) => { if (view.getUint8(byte) & (1 << bit)) buttons[n] = true; });
    const samples = [];
    for (let k = 0; k < 3; k++) {
      const o = 12 + k * 12;
      samples.push({ ax: i16(view, o) * ACC, ay: i16(view, o + 2) * ACC, az: i16(view, o + 4) * ACC,
                     gx: i16(view, o + 6) * GYRO, gy: i16(view, o + 8) * GYRO, gz: i16(view, o + 10) * GYRO });
    }
    return { t: view.getUint8(0), battery: view.getUint8(1) >> 4, buttons, samples, at };
  }

  class Controller {
    constructor(device) { this.device = device; this.counter = 0; this.onReport = null; this.reports = 0; this.started = null; this.listener = null; }
    get name() { return NAMES[this.device.productId] || this.device.productName || "HID device"; }
    async send(sub, args = []) {                                 // output report 0x01: packet counter, 8 bytes neutral rumble, subcommand, args
      const data = Uint8Array.from([this.counter++ & 0x0f, 0x00, 0x01, 0x40, 0x40, 0x00, 0x01, 0x40, 0x40, sub, ...args]);
      return this.device.sendReport(0x01, data);
    }
    async start() {
      if (!this.device.opened) await this.device.open();
      this.listener = e => { if (e.reportId !== 0x30) return; const r = parse(new DataView(e.data.buffer, e.data.byteOffset, e.data.byteLength)); if (!r) return; this.reports++; if (this.onReport) this.onReport(r); };
      this.device.addEventListener("inputreport", this.listener);
      await this.send(0x03, [0x30]);                              // standard full report mode (60 reports/s, includes motion)
      await delay(60);
      await this.send(0x40, [0x01]);                              // enable the 6-axis sensor
      this.started = typeof performance !== "undefined" ? performance.now() : 0;
    }
    async stop() {                                                // hand the controller back to the normal gamepad mode
      try { await this.send(0x40, [0x00]); await delay(40); await this.send(0x03, [0x3f]); } catch (e) { /* already gone */ }
      if (this.listener) this.device.removeEventListener("inputreport", this.listener);
      this.listener = null;
    }
    get rate() { return this.started ? this.reports / Math.max(0.001, (performance.now() - this.started) / 1000) : 0; }
  }

  // Sudden-motion detector. "Draw" = the controller's acceleration leaves 1 g (gravity) by more than `thresh` g,
  // so it works however the Joy-Con is held. Returns {at, peak} on the first spike, then ignores motion for `holdoff` ms.
  function Flick({ thresh = 1.6, holdoff = 600 } = {}) {
    let last = -1e9, peak = 0;
    return {
      feed(r) {
        let best = 0;
        r.samples.forEach(s => { const dev = Math.abs(Math.hypot(s.ax, s.ay, s.az) - 1); if (dev > best) best = dev; });
        peak = Math.max(peak * 0.98, best);
        if (best > thresh && r.at - last > holdoff) { last = r.at; return { at: r.at, peak: best }; }
        return null;
      },
      get peak() { return peak; },
    };
  }

  return { VENDOR, NAMES, supported, pick, granted, parse, Controller, Flick };
})();
if (typeof module !== "undefined") module.exports = JoyConHID;
