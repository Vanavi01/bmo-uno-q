"""BMO brain (Linux side of the Uno Q).

Pipeline for every command on ME193/q/NAME/cmd:
  fast paths (/status, done, /reminders, matrix demo)  ->  LLM parse (llama-server)
  -> normalize -> validate -> finalize -> execute actions (now or scheduled)
  -> reply "I am done" on topic NAME.

Topics (NAME = first name, lowercase):
  ME193/q/NAME/cmd    in : commands from you / the phone
  ME193/q/NAME/state  out: retained JSON state (phone renders this)
  ME193/q/NAME/event  out/in: reflex events (reminder_due, picked_up, game_over...)
  NAME                out: replies ("I am done", status/quote text)

Needs llama-server running (see ~/llm) and llm_common.py + quotes.json next to this file.
Run over SSH:  BMO_NAME=victor ./venv/bin/python main.py
"""
import json
import os
import random
import re
import threading
import time

import paho.mqtt.client as mqtt

import llm_common as llm

try:  # only exists inside App Lab on the Q
    from arduino.app_utils import App, Bridge
except ImportError:
    App = Bridge = None

NAME = os.environ.get("BMO_NAME", "victor").lower()  # EDIT ME if your name differs
LLM_PORT = os.environ.get("BMO_LLM_PORT", "8089")
BROKER, PORT = "test.mosquitto.org", 8080  # websockets, per the assignment
BASE = f"ME193/q/{NAME}"
T_CMD, T_STATE, T_EVENT, T_REPLY = f"{BASE}/cmd", f"{BASE}/state", f"{BASE}/event", NAME

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("BMO_DATA", os.path.join(HERE, "bmo_data"))
os.makedirs(DATA, exist_ok=True)
SCHEDULE_FILE = os.path.join(DATA, "schedule.json")

state = {
    "online": True,
    "mode": "face",        # face | alert  (reminder alert interrupts everything)
    "face": "idle",        # idle | thinking | happy | sleepy | surprised | excited | neutral
    "music": None,         # vibe the phone should play (chill|energetic|default|next)
    "music_seq": 0,        # bumps on every play_music so the phone reacts even to repeats
    "say": "",             # latest line for the phone to show/speak
    "say_seq": 0,
    "doing": "idle",
    "last_event": None,
    "llm_ready": False,
    "pending": 0,          # scheduled reminders/actions
}
_lock = threading.RLock()
_llm_lock = threading.Lock()   # one LLM request at a time
client = None


# ---------------------------------------------------------------- publishing
def publish_state():
    with _lock:
        if client is not None:
            client.publish(T_STATE, json.dumps(state), qos=1, retain=True)


def set_state(**changes):
    with _lock:
        state.update(changes)
    publish_state()


def reply(text):
    print("reply:", text)
    if client is not None:
        client.publish(T_REPLY, text, qos=1)


def say(text):
    with _lock:
        state["say"], state["say_seq"] = text, state["say_seq"] + 1
    publish_state()


def event(kind, **kw):
    if client is not None:
        client.publish(T_EVENT, json.dumps(dict(type=kind, **kw)), qos=1)


# ---------------------------------------------------------------- MCU hooks
def mcu_call(fn, *args):
    if Bridge is None:
        print(f"[mcu-stub] {fn}{args}")
        return
    try:
        Bridge.call(fn, *args)
    except Exception as e:
        print(f"[mcu] {fn} failed: {e}")


def matrix_text(text):
    mcu_call("matrix_text", text)


def matrix_heartbeat(connected):
    mcu_call("matrix_heartbeat", 1 if connected else 0)


# ---------------------------------------------------------------- schedule
_schedule = []   # items: {"id","due","kind":"reminder"|"action","text","action"}


def _load_schedule():
    global _schedule
    try:
        with open(SCHEDULE_FILE) as f:
            _schedule = json.load(f)
    except Exception:
        _schedule = []


def _save_schedule():
    with _lock:
        tmp = SCHEDULE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(_schedule, f)
        os.replace(tmp, SCHEDULE_FILE)
        state["pending"] = len(_schedule)


def schedule_add(kind, minutes, **kw):
    with _lock:
        item = dict(id=int(time.time() * 1000) + random.randint(0, 999),
                    due=time.time() + minutes * 60, kind=kind, **kw)
        _schedule.append(item)
        _save_schedule()
    publish_state()
    return item


def _fire(item):
    if item["kind"] == "reminder":
        text = item.get("text", "something")
        set_state(mode="alert", face="surprised", doing=f"reminder: {text}", last_event="reminder_due")
        say(f"Reminder: {text}!")
        event("reminder_due", text=text)
        reply(f"reminder due: {text}")
        matrix_text("!")
        t = threading.Timer(300, dismiss_alert)       # auto-clear after 5 min
        t.daemon = True                                # never block shutdown
        t.start()
    else:
        execute_action(item["action"], immediate=True)


def scheduler_loop():
    while True:
        time.sleep(1)
        due = []
        with _lock:
            now = time.time()
            for it in list(_schedule):
                if it["due"] <= now:
                    due.append(it)
                    _schedule.remove(it)
            if due:
                _save_schedule()
        for it in due:
            try:
                _fire(it)
            except Exception as e:
                print("fire failed:", e)
        if due:
            publish_state()


def dismiss_alert():
    if state["mode"] == "alert":
        set_state(mode="face", face="idle", doing=rest_label())


# ---------------------------------------------------------------- skills
def _quotes(tag):
    try:
        with open(os.path.join(HERE, "quotes.json")) as f:
            q = json.load(f)
    except Exception:
        return []
    pool = [x for k, v in q.items() if not k.startswith("_") and (tag == "any" or k == tag) for x in v]
    return pool


FALLBACK_LINES = {  # only used if the persona LLM call fails or times out
    "excited": "Wow! BMO is so excited too!",
    "happy": "BMO is happy!",
    "default": "BMO is listening!",
}
_persona_cfg = None


def _persona():
    global _persona_cfg
    if _persona_cfg is None:
        try:
            with open(os.path.join(HERE, "persona.json")) as f:
                _persona_cfg = json.load(f)
        except Exception as e:
            print("persona.json not loaded:", e)
            _persona_cfg = {"system": "You are BMO, a cheerful little robot. Reply in one short sentence.",
                            "examples": []}
    return _persona_cfg


def persona_say(text, mood):
    """Personality step: runs AFTER the actions, in its own thread, so it never delays them."""
    cfg = _persona()
    try:
        line, secs = llm.persona_ask(text, mood, cfg["system"], cfg.get("examples", []), LLM_PORT, timeout=60)
        print(f"[persona {secs:.1f}s] {line!r}")
        if not line:
            raise ValueError("empty line")
    except Exception as e:
        print("persona failed, using fallback:", e)
        line = FALLBACK_LINES.get(mood, FALLBACK_LINES["default"])
    say(line)
    reply(line)


def rest_label():
    n = state["pending"]
    return f"waiting on {n} scheduled thing(s)" if n else "idle"


def status_text():
    s = state
    return (f"BMO is {s['doing']}. Feeling {s['face']}. "
            f"{s['pending']} thing(s) scheduled.")


def execute_action(a, immediate=False):
    """Run one parsed action. If it carries after_minutes (and we're not already firing it), schedule it."""
    skill = a.get("skill")
    if a.get("after_minutes") and not immediate:
        schedule_add("action", a["after_minutes"], action=dict(a, after_minutes=0))
        reply(f"scheduled {skill} in {a['after_minutes']} min")
        return
    if skill == "set_mood":
        set_state(face=a["mood"], doing=f"feeling {a['mood']}")
    elif skill == "add_reminder":
        schedule_add("reminder", a["in_minutes"], text=a["text"])
        n = a["in_minutes"]
        say(f"Okay! I'll remind you to {a['text']} in {n} minute{'s' if n != 1 else ''}.")
        set_state(doing=f"waiting to remind you: {a['text']}")
    elif skill == "play_music":
        with _lock:
            state["music"], state["music_seq"] = a["vibe"], state["music_seq"] + 1
        set_state(doing=f"playing {a['vibe']} music")
    elif skill == "quote":
        pool = _quotes(a.get("tag", "any"))
        line = random.choice(pool) if pool else "I don't have a quote for that yet."
        say(line)
        reply(line)
    elif skill == "get_status":
        txt = status_text()
        say(txt)
        reply(txt)
    elif skill == "reply":
        pass  # handled by handle_command: persona_say runs after all actions
    else:
        print("unknown skill:", a)


# ---------------------------------------------------------------- commands
_MATRIX_RE = re.compile(r"(?:type|write|show|display)\s+\"?(.+?)\"?\s+on\s+(?:the\s+)?(?:led|matrix)", re.I)


def handle_command(text):
    t = text.strip()
    low = t.lower()
    if low in ("/status", "status"):
        reply(status_text())
        return
    if low in ("done", "dismiss", "ok done"):
        dismiss_alert()
        reply("I am done")
        return
    if low == "/reminders":
        with _lock:
            items = [i for i in _schedule if i["kind"] == "reminder"]
        reply("; ".join(f"{i['text']} in {max(0, round((i['due'] - time.time()) / 60))} min"
                        for i in items) or "no reminders")
        return
    m = _MATRIX_RE.search(t)           # spec demo: not an LLM skill yet (see README to-do)
    if m:
        set_state(doing=f'showing "{m.group(1)}" on matrix')
        matrix_text(m.group(1))
        time.sleep(1)
        set_state(doing=rest_label())
        reply("I am done")
        return

    with _llm_lock:
        prev_face = state["face"]
        set_state(face="thinking", doing=f"thinking about: {t[:40]}")
        try:
            parsed, raw, secs, _tm, _n = llm.ask(t, LLM_PORT)
        except Exception as e:
            set_state(face=prev_face, doing=rest_label())
            reply(f"LLM error: {e}")
            return
        set_state(face=prev_face)
    if parsed is None:
        set_state(doing=rest_label())
        reply("I couldn't understand that.")
        return
    actions = llm.finalize(llm.validate(t, llm.normalize(parsed.get("actions", []))))
    print(f"[{secs:.1f}s] {t!r} -> {actions}")
    for a in actions:
        try:
            execute_action(a)
        except Exception as e:
            print("action failed:", a, e)
    if not any(a.get("skill") in ("add_reminder", "play_music", "set_mood") for a in actions):
        set_state(doing=rest_label())
    reply("I am done")
    if any(a.get("skill") == "reply" for a in actions):   # in-character line, after "I am done"
        threading.Thread(target=persona_say, args=(t, state["face"]), daemon=True).start()


# ---------------------------------------------------------------- mqtt
def on_connect(c, userdata, flags, reason_code, properties=None):
    print("connected:", reason_code)
    c.subscribe([(T_CMD, 1), (T_EVENT, 1)])
    set_state(online=True)
    matrix_heartbeat(True)


def on_disconnect(c, userdata, flags, reason_code, properties=None):
    print("disconnected:", reason_code)
    matrix_heartbeat(False)


def on_message(c, userdata, msg):
    payload = msg.payload.decode("utf-8", "replace")
    if msg.topic == T_CMD:
        threading.Thread(target=handle_command, args=(payload,), daemon=True).start()
    elif msg.topic == T_EVENT:
        print("event:", payload)


def warm_up():
    try:
        t0 = time.time()
        llm.ask("status", LLM_PORT)
        set_state(llm_ready=True)
        print(f"LLM parser warm after {time.time() - t0:.0f}s")
    except Exception as e:
        print("LLM parser not reachable yet (is llama-server running on port", LLM_PORT, "?):", e)
        return
    try:
        cfg = _persona()                      # warm slot 1 too, so the first in-character line is fast
        t1 = time.time()
        # long timeout: a cold persona prompt can take 2+ min at ~5 tok/s, and giving up aborts the cache fill
        llm.persona_ask("hi", "happy", cfg["system"], cfg.get("examples", []), LLM_PORT, timeout=420)
        print(f"LLM persona warm after {time.time() - t1:.0f}s")
    except Exception as e:
        print("LLM persona warm-up failed (parser is fine; persona lines may be slow or use fallbacks):", e)


def start():
    global client
    _load_schedule()
    state["pending"] = len(_schedule)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"bmo-q-{NAME}", transport="websockets")
    client.will_set(T_STATE, json.dumps(dict(state, online=False, doing="offline")), qos=1, retain=True)
    client.on_connect, client.on_disconnect, client.on_message = on_connect, on_disconnect, on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect_async(BROKER, PORT, keepalive=30)
    client.loop_start()
    threading.Thread(target=scheduler_loop, daemon=True).start()
    threading.Thread(target=warm_up, daemon=True).start()


_last_refresh = 0.0


def loop():
    global _last_refresh
    if time.time() - _last_refresh > 30:
        publish_state()
        _last_refresh = time.time()
    time.sleep(0.5)


if __name__ == "__main__" or App is not None:
    start()
    if App is not None:
        App.run(user_loop=loop)
    else:
        try:
            while True:
                loop()
        except KeyboardInterrupt:
            set_state(online=False, doing="offline")
            client.loop_stop()
