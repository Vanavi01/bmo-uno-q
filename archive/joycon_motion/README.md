# Archived: Joy-Con motion (gyro / accelerometer) over WebHID

**Status: dropped (2026-12-07). Not part of the app. Not published** (GitHub Pages only serves `docs/`).

## What this was for
A "1-2 Switch" style quick-draw game: two players hold a Joy-Con like a pistol, wait for a "DRAW!" cue and flick the controller;
the fastest flick wins and flicking early loses. That needs the Joy-Con's motion sensor, which the normal Gamepad API never exposes.

## What is here
- `joycon.js` - talks to a Joy-Con through WebHID: switches it to full report mode (0x30), turns the motion sensor on (subcommand 0x40),
  parses the 6-axis samples (accelerometer in g, gyro in deg/s), the buttons and the battery, restores normal mode with `stop()`,
  and has a `Flick` detector (acceleration leaving 1 g, so it works however the controller is held).
- `imu_test.html` - a test page for it: connect button, live motion values, report rate, and a reaction-time test.
  To try it, serve this folder over https (or localhost) and open the page; it loads `joycon.js` from the same folder.

## How far it got
- The protocol code passed 21 checks against a SIMULATED Joy-Con, and the page ran correctly against a fake HID device.
- It was NEVER run against a real Joy-Con. Whether Chrome on Android exposes Bluetooth Joy-Cons through WebHID was never confirmed
  (Android Chrome supports WebHID, but the sources found only showed desktop examples).
- In motion mode the Joy-Con stops sending the simple gamepad reports, so its normal buttons stop working until `stop()` or a reconnect.

## If you ever pick it up again
1. Pair a Joy-Con in Android Bluetooth settings, open `imu_test.html` over https in Chrome, tap Connect and see whether it appears in the picker.
2. If it does not, the fallback idea was to pair the Joy-Cons to the Uno Q instead (Linux `hid_nintendo` driver exposes the motion sensor)
   and let the Q timestamp the flicks. Untested: Bluetooth on the Q was never checked.

Protocol notes used: https://github.com/dekuNukem/Nintendo_Switch_Reverse_Engineering (bluetooth_hid_subcommands_notes.md, imu_sensor_notes.md)
