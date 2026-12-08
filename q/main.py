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

Reflex (no LLM): the webcam watches for people (camera_feed.py). When someone arrives BMO greets them, publishes the
event `person_arrived`, and a live "decision view" of the camera is served at the link printed on start-up.

Needs llama-server running (see ~/llm) and llm_common.py + quotes.json next to this file; camera_feed.py + q/models for the camera.
Run over SSH:  BMO_NAME=victor ./venv/bin/python main.py        (BMO_PERSON=0 to run without the camera)
Only one program can use the camera: do not run camera_feed.py by itself at the same time.
"""
import json
import os
import random
import re
import threading
import time

import paho.mqtt.client as mqtt

import llm_common as llm

try:  # optional: needs opencv (<5) and the model files in q/models, see camera_feed.py
    import camera_feed
except Exception as _e:
    camera_feed = None
    print("camera / person detection unavailable:", _e)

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
    "person": False,       # the camera sees someone in front of BMO (images never leave the Q; only this flag does)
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


_MOOD_WORD = {"idle": "calm", "thinking": "thoughtful"}


def status_text():
    """A sentence BMO can say out loud (the old one read like a debug print)."""
    s = state
    doing = s["doing"] or "idle"
    if doing == "idle" or doing.startswith("waiting on"):
        now = "I'm just hanging out"
    elif doing.startswith("thinking about"):
        now = "I'm thinking"
    else:
        now = f"I'm {doing}"                     # "playing chill music", "feeling happy", ...
    mood = _MOOD_WORD.get(s["face"], s["face"])
    n = s["pending"]
    sched = f"I have {n} thing{'s' if n != 1 else ''} scheduled" if n else "nothing is scheduled"
    return f"{now}, feeling {mood}, and {sched}." + (" I can see someone!" if s["person"] else "")


def reminders_text():
    with _lock:
        items = [i for i in _schedule if i["kind"] == "reminder"]
    parts = [f"{i['text']} in {max(0, round((i['due'] - time.time()) / 60))} min" for i in items]
    if not parts:
        return "You don't have any reminders.", "no reminders"
    spoken = f"You have {len(parts)} reminder{'s' if len(parts) != 1 else ''}: " + ", and ".join(parts) + "."
    return spoken, "; ".join(parts)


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
        say({"next": "Okay, next song!", "default": "Okay! Here's some music!"}.get(
            a["vibe"], f"Okay! Here's some {a['vibe']} music!"))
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


# ---------------------------------------------------------------- reflexes (camera, no LLM: they never wait for it)
_feed = None


def _calm_down():
    if state["face"] == "happy" and not _llm_lock.locked() and state["mode"] == "face":
        set_state(face="idle")


def greet(line=None):
    """Someone walked up to BMO. An instant canned line (the feed picks it, so the live view shows the same words)."""
    if state["mode"] == "alert":                 # a reminder alert is more important than saying hi
        return
    line = line or random.choice(camera_feed.GREETINGS)
    set_state(person=True, face="happy", last_event="person_arrived")
    say(line)
    event("person_arrived")
    t = threading.Timer(8, _calm_down)
    t.daemon = True
    t.start()


def lost_person():
    set_state(person=False)
    event("person_left")


# ---------------------------------------------------------------- reflexes (IMU: picked up / shaken)
SHAKE_LINE = "Please don't shake me, my batteries will fall out!"
LIFT_LINE = "Whoa, where are you taking me?"
_motion_say_at = {}            # when each kind last spoke, so a long shake does not repeat the sentence
_motion_timer = None
MOTION_QUIET = {"shaken": 10, "picked_up": 8}   # seconds before the same line may be spoken again


def on_motion(kind, force=False):
    """kind = 'shaken' (dizzy, X eyes) or 'picked_up' (surprised). From the IMU detector, a phone event, or /shake /lift."""
    global _motion_timer
    if kind not in MOTION_QUIET or state["mode"] == "alert":
        return
    if kind == "picked_up" and state["face"] == "dizzy" and not force:     # still dizzy: lifting does not override it
        return
    now = time.time()
    face = "dizzy" if kind == "shaken" else "surprised"
    set_state(face=face, last_event=kind)
    if force or now - _motion_say_at.get(kind, 0) > MOTION_QUIET[kind]:
        _motion_say_at[kind] = now
        say(SHAKE_LINE if kind == "shaken" else LIFT_LINE)
        event(kind)
    if _motion_timer:
        _motion_timer.cancel()                               # shaking again keeps BMO dizzy a bit longer
    def recover():
        if state["face"] == face and not _llm_lock.locked() and state["mode"] == "face":
            set_state(face="idle")
    _motion_timer = threading.Timer(6 if kind == "shaken" else 5, recover)
    _motion_timer.daemon = True
    _motion_timer.start()


def _serve_feed(feed, port):
    try:
        camera_feed.serve(feed, "0.0.0.0", port, camera_feed.access_key())      # prints the link (with its access key)
    except Exception as e:
        print("live camera view not started:", e)


def start_person():
    """Camera + person detection + the live decision view. Optional: BMO works fine if this cannot start.
    Env: BMO_PERSON=0 off | BMO_FEED=0 no web view | BMO_FEED_PORT | BMO_PERSON_CONF | BMO_PERSON_COOLDOWN | BMO_PERSON_INTERVAL | BMO_PERSON_ABSENT"""
    global _feed
    if camera_feed is None or os.environ.get("BMO_PERSON", "1") != "1":
        return None
    env = os.environ.get
    try:
        size = (640, 480)
        _feed = camera_feed.Feed(
            camera_feed.CamSource(camera_feed.find_camera(), size), size,
            conf=float(env("BMO_PERSON_CONF", "0.5")), cooldown=float(env("BMO_PERSON_COOLDOWN", "300")),
            interval=float(env("BMO_PERSON_INTERVAL", "1.5")), absent_after=float(env("BMO_PERSON_ABSENT", "25")),
            busy=_llm_lock.locked, on_arrive=greet, on_leave=lost_person).start()   # looks pause while the LLM is thinking
    except Exception as e:                                                        # missing model/camera must never break BMO
        print("person detection disabled:", e)
        _feed = None
        return None
    if env("BMO_FEED", "1") == "1":
        threading.Thread(target=_serve_feed, args=(_feed, int(env("BMO_FEED_PORT", "8090"))), daemon=True).start()
    return _feed


# ---------------------------------------------------------------- commands
_MATRIX_RE = re.compile(r"(?:type|write|show|display)\s+\"?(.+?)\"?\s+on\s+(?:the\s+)?(?:led|matrix)", re.I)


def handle_command(text):
    t = text.strip()
    low = t.lower()
    if low in ("/status", "status"):
        txt = status_text()
        say(txt)
        reply(txt)
        return
    if low in ("done", "dismiss", "ok done"):
        dismiss_alert()
        reply("I am done")
        return
    if low in ("/shake", "/lift"):                 # test the IMU reactions without the IMU
        on_motion("shaken" if low == "/shake" else "picked_up", force=True)
        reply("I am done")
        return
    if low == "/reminders":
        spoken, written = reminders_text()
        say(spoken)
        reply(written)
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
        try:                                           # {"type":"motion","kind":"shaken"|"picked_up"} from any sensor source
            e = json.loads(payload)
            if e.get("type") == "motion":
                threading.Thread(target=on_motion, args=(e.get("kind"),), daemon=True).start()
        except Exception:
            pass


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
    start_person()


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
