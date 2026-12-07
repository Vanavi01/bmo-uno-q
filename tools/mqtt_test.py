r"""PC-side tester: sends one command to BMO, then prints replies, state and events.

  pip install paho-mqtt
  python tools\mqtt_test.py victor "/status"                       # listens 10 s
  python tools\mqtt_test.py victor "remind me in 1 minute to stretch" 90   # listens 90 s
  python tools\mqtt_test.py victor "-" 120                          # listen only, no command

Avoid double quotes INSIDE the command: PowerShell mangles them.
Prints: [reply topic = name], [state], [event].
"""
import json
import sys
import time

import paho.mqtt.client as mqtt

name, cmd = sys.argv[1].lower(), sys.argv[2]
secs = int(sys.argv[3]) if len(sys.argv) > 3 else 10
base = f"ME193/q/{name}"
last_state = {}


def on_connect(c, u, f, rc, p=None):
    c.subscribe([(name, 1), (f"{base}/state", 1), (f"{base}/event", 1)])
    if cmd != "-":
        c.publish(f"{base}/cmd", cmd, qos=1)
        print("sent:", cmd)
    else:
        print(f"listening {secs}s ...")


def on_message(c, u, m):
    global last_state
    payload = m.payload.decode("utf-8", "replace")
    if m.topic.endswith("/state"):  # show only what changed, state spams otherwise
        try:
            new = json.loads(payload)
            diff = {k: v for k, v in new.items() if last_state.get(k) != v}
            last_state = new
            print("[state] " + (json.dumps(diff) if diff else "(unchanged)"))
        except Exception:
            print("[state]", payload)
    elif m.topic.endswith("/event"):
        print("[event]", payload)
    else:
        print(f"[reply] {payload}")


c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, transport="websockets")
c.on_connect, c.on_message = on_connect, on_message
c.connect("test.mosquitto.org", 8080, 30)
c.loop_start()
time.sleep(secs)
c.loop_stop()
