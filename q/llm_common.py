"""Shared prompt/schema + llama-server client (v3). Stdlib only. Used by bench.py and
(later) the real skill parser, so the benchmark tests exactly what ships.

Design: the LLM only *parses* (skill + args). Code does unit math (normalize) and decides
when BMO also speaks (finalize -> `reply`, written by the Phase 3 personality step).
v3 added moods excited/neutral, vibe `next`, optional delay on mood/music.
v5: `reply` is no longer a parser skill; empty actions = chit-chat."""
import json
import math
import re
import time
import urllib.request

MOODS = ["happy", "sleepy", "surprised", "excited", "neutral"]
VIBES = ["chill", "energetic", "next", "default"]
TAGS = ["finn", "jake", "bmo", "ice_king", "any"]
UNITS = ["minutes", "hours"]

AFTER = {"after_amount": {"type": "integer"}, "after_unit": {"enum": UNITS}}  # optional delay


def _skill(name, optional=None, **props):
    p = {"skill": {"const": name}}
    p.update(props)
    required = list(p)
    if optional:
        p.update(optional)
    return {"type": "object", "properties": p, "required": required, "additionalProperties": False}


SCHEMA = {
    "type": "object",
    "properties": {
        "actions": {
            "type": "array",
            "maxItems": 4,
            "items": {"oneOf": [
                _skill("set_mood", optional=AFTER, mood={"enum": MOODS}),
                _skill("add_reminder", text={"type": "string"}, amount={"type": "integer"},
                       unit={"enum": UNITS}),
                _skill("play_music", optional=AFTER, vibe={"enum": VIBES}),
                _skill("quote", tag={"enum": TAGS}),
                _skill("get_status"),
            ]},
        },
    },
    "required": ["actions"],
    "additionalProperties": False,
}

SYSTEM = """You turn a user's request to the robot BMO into JSON: {"actions":[...]}.
Skills:
- set_mood{mood: happy|sleepy|surprised|excited|neutral}  optional delay: after_amount, after_unit
- add_reminder{text, amount, unit: minutes|hours}   (copy the user's number and unit)
- play_music{vibe: chill|energetic|next|default}  optional delay; next = a different song
- quote{tag: finn|jake|bmo|ice_king|any}
- get_status{}
Rules:
1. Any greeting or question about BMO himself (hi, how are you, what are you doing, what's up,
   why do you look X) -> get_status. Do NOT change the mood for these.
2. The user shares good news or praises BMO -> set_mood happy or excited.
3. Hype, pumped up, party -> set_mood excited then play_music energetic.
4. Advice, wisdom, or a quote -> quote (tag any unless a character is named).
5. A delay (after_amount/after_unit) only when the user says something should happen later
   ("when it's time", "at the end") or asks to be woken up with something. "then"/"and" just
   mean the next action, right now. Never use 0.
6. Only include actions the user asked for, in order. Chit-chat or requests BMO has no skill for -> [].
Examples:
User: remind me in 15 minutes to water the plants
{"actions":[{"skill":"add_reminder","text":"water the plants","amount":15,"unit":"minutes"}]}
User: ice king quote please
{"actions":[{"skill":"quote","tag":"ice_king"}]}
User: status report please
{"actions":[{"skill":"get_status"}]}
User: why are you so quiet
{"actions":[{"skill":"get_status"}]}
User: hello bmo how's it going
{"actions":[{"skill":"get_status"}]}
User: whats good bmo
{"actions":[{"skill":"get_status"}]}
User: remind me in 2 hours to nap, then play something calm
{"actions":[{"skill":"add_reminder","text":"nap","amount":2,"unit":"hours"},{"skill":"play_music","vibe":"chill"}]}
User: remind me in 45 minutes to stretch and look surprised when it's time
{"actions":[{"skill":"add_reminder","text":"stretch","amount":45,"unit":"minutes"},{"skill":"set_mood","mood":"surprised","after_amount":45,"after_unit":"minutes"}]}
User: wake me up with something chill in 20 minutes
{"actions":[{"skill":"add_reminder","text":"wake up","amount":20,"unit":"minutes"},{"skill":"play_music","vibe":"chill","after_amount":20,"after_unit":"minutes"}]}
User: we won the game!!
{"actions":[{"skill":"set_mood","mood":"excited"}]}
User: you're the best bmo
{"actions":[{"skill":"set_mood","mood":"happy"}]}
User: let's get pumped up
{"actions":[{"skill":"set_mood","mood":"excited"},{"skill":"play_music","vibe":"energetic"}]}
User: give me some wisdom
{"actions":[{"skill":"quote","tag":"any"}]}
User: do you like pizza
{"actions":[]}
User: what's the weather
{"actions":[]}
User: play something different
{"actions":[{"skill":"play_music","vibe":"next"}]}"""


def _minutes(amount, unit):
    return amount * (60 if unit == "hours" else 1)


def normalize(actions):
    """Code does the math: amount+unit -> in_minutes; after_amount+after_unit -> after_minutes."""
    out = []
    for a in actions:
        a = dict(a)
        if a.get("skill") == "add_reminder":
            a["in_minutes"] = _minutes(a.pop("amount", 0), a.pop("unit", "minutes"))
        if "after_amount" in a:
            mins = _minutes(a.pop("after_amount"), a.pop("after_unit", "minutes"))
            if mins > 0:  # a zero delay is meaningless: treat as "do it now"
                a["after_minutes"] = mins
        a.pop("after_unit", None)
        out.append(a)
    return out


_NUMWORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
             "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90}
_N = r"(\d+(?:\.\d+)?|" + "|".join(sorted(_NUMWORDS, key=len, reverse=True)) + r")"
_UNIT = r"(hours?|hrs?|minutes?|mins?|seconds?|secs?)"


def extract_minutes(text):
    """Deterministic time parser (the LLM can't be trusted with unit math).
    Returns minutes (int >= 1) or None if the sentence contains no time."""
    t = text.lower()
    if re.search(r"hour and a half", t):
        return 90
    if re.search(r"\bhalf[ -](an? )?hour|\b1/2 hour", t):
        return 30
    if re.search(r"quarter (of an? )?hour", t):
        return 15
    total, found = 0.0, False
    for m in re.finditer(rf"\b{_N}\s*{_UNIT}\b", t):
        v = float(m.group(1)) if m.group(1)[0].isdigit() else _NUMWORDS[m.group(1)]
        u = m.group(2)
        total += v * (60 if u.startswith("h") else (1 / 60 if u.startswith("s") else 1))
        found = True
    if found:
        return max(1, math.ceil(total - 1e-9))
    m = re.search(r"\bin (\d+)\b", t)  # "remind me in 10 to ..." (no unit): assume minutes
    return int(m.group(1)) if m else None


_MUSIC_WORDS = re.compile(
    r"music|song|tune|playlist|\bplay|vibe|beat|\bjam\b|listen|hype|pump|party|dance|relax|chill|"
    r"upbeat|energetic|calm|mellow|lofi|switch (it )?up|wake me|msuic|musc")


def validate(text, actions):
    """Guardrails on side-effect actions, using the user's own words:
    - reminders: the time comes from extract_minutes; no time in the sentence -> drop
    - play_music: dropped unless the sentence has a music-related word"""
    out = list(actions)
    n_rem = sum(1 for a in out if a.get("skill") == "add_reminder")
    mins = extract_minutes(text)
    kept = []
    for a in out:
        if a.get("skill") == "add_reminder":
            if n_rem == 1 and mins:
                a = dict(a, in_minutes=mins)      # trust code over the model
            elif a.get("in_minutes", 0) <= 0 or mins is None:
                continue                           # no usable time -> not a real reminder
        elif a.get("skill") == "play_music" and not _MUSIC_WORDS.search(text.lower()):
            continue
        kept.append(a)
    return kept


def finalize(actions):
    """Code decides when BMO also speaks (the personality step, Phase 3):
    - no actions at all  -> chit-chat or unsupported request -> reply
    - a lone immediate set_mood (good news, praise) -> mood + reply"""
    if not actions:
        return [{"skill": "reply"}]
    if len(actions) == 1 and actions[0].get("skill") == "set_mood" and "after_minutes" not in actions[0]:
        return actions + [{"skill": "reply"}]
    return actions


def persona_ask(text, mood, system, examples, port="8089", timeout=90):
    """Free-text in-character line (no grammar). Pinned to server slot 1 so it never evicts the
    parser's cached prompt on slot 0 (server must run with -np 2). Returns (line, seconds)."""
    messages = [{"role": "system", "content": system}]
    for u, a in examples:
        messages += [{"role": "user", "content": u}, {"role": "assistant", "content": a}]
    messages.append({"role": "user", "content": f"[BMO feels {mood}] {text}"})
    body = {"messages": messages, "temperature": 0.7, "max_tokens": 40, "stop": ["\n"],
            "cache_prompt": True, "id_slot": 1}
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions",
                                 json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.load(r)
    line = out["choices"][0]["message"]["content"].strip().strip('"')
    return line, time.time() - t0


def ask(prompt, port="8089", max_tokens=140, timeout=300):
    """Returns (parsed_json_or_None, raw_text, seconds, timings_dict, out_tokens)."""
    body = {
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
        "response_format": {"type": "json_object", "schema": SCHEMA},
        "temperature": 0,
        "max_tokens": max_tokens,
        "cache_prompt": True,
        "id_slot": 0,   # parser lives on slot 0 (see persona_ask for slot 1)
    }
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions",
                                 json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.load(r)
    dt = time.time() - t0
    text = out["choices"][0]["message"]["content"]
    try:
        parsed = json.loads(text)
    except Exception:
        parsed = None
    return parsed, text, dt, out.get("timings", {}), out.get("usage", {}).get("completion_tokens", 0)
