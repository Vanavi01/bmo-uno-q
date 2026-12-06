"""Smoke test for llama-server: schema-constrained skill JSON + timing.
Run on the Q (stdlib only):  python3 llm_smoke.py [port]
Prints server-side timings so you can compare models (prompt vs generation speed).
"""
import json
import sys
import time
import urllib.request

PORT = sys.argv[1] if len(sys.argv) > 1 else "8089"
URL = f"http://127.0.0.1:{PORT}/v1/chat/completions"

# Enums instead of free text where possible: the model can't invent quotes/arguments.
SCHEMA = {
    "type": "object",
    "properties": {
        "actions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "skill": {"enum": ["set_mood", "add_reminder", "play_music", "quote", "get_status"]},
                    "text": {"type": "string"},          # add_reminder only
                    "in_minutes": {"type": "integer"},   # add_reminder only
                    "mood": {"enum": ["happy", "sleepy", "surprised"]},   # set_mood only
                    "vibe": {"enum": ["chill", "energetic", "default"]},  # play_music only
                    "tag": {"enum": ["finn", "jake", "bmo", "ice_king", "any"]},  # quote only
                },
                "required": ["skill"],
            },
        },
        "say": {"type": "string"},
    },
    "required": ["actions", "say"],
}

SYSTEM = """You are BMO's command parser. Output JSON: {"actions":[...],"say":"..."}.
Only include actions the user explicitly asked for. 'say' is one short cheerful sentence.
Skills:
- set_mood{mood: happy|sleepy|surprised}
- add_reminder{text, in_minutes}
- play_music{vibe: chill|energetic|default}
- quote{tag: finn|jake|bmo|ice_king|any}  (user wants an Adventure Time quote)
- get_status{}  (user asks what you are doing / how you are)
Examples:
User: remind me in 5 minutes to call mom
{"actions":[{"skill":"add_reminder","text":"call mom","in_minutes":5}],"say":"Got it, I'll remind you!"}
User: what are you up to
{"actions":[{"skill":"get_status"}],"say":"Let me check!"}
User: say something like jake
{"actions":[{"skill":"quote","tag":"jake"}],"say":"Here's one!"}"""

TESTS = [
    "remind me in 30 minutes to submit the lab",
    "look sleepy then tell me what you're doing",
    "remind me in 10 minutes to stretch and play something chill",
    "give me a finn quote",
    "play something upbeat",
]

for prompt in TESTS:
    body = {
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
        "response_format": {"type": "json_object", "schema": SCHEMA},
        "temperature": 0,
        "max_tokens": 160,
        "cache_prompt": True,  # reuse the fixed system prompt between requests
    }
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=180) as r:
        out = json.load(r)
    dt = time.time() - t0
    text = out["choices"][0]["message"]["content"]
    try:
        json.loads(text)
        valid = "valid JSON"
    except Exception:
        valid = "INVALID JSON"
    tm = out.get("timings", {})
    print(f"\n> {prompt}\n{text}")
    print(f"[{dt:.1f}s total, {valid}, out_tokens={out.get('usage', {}).get('completion_tokens')}, "
          f"prompt {tm.get('prompt_per_second', 0):.1f} tok/s ({tm.get('prompt_n')} tok), "
          f"gen {tm.get('predicted_per_second', 0):.1f} tok/s]")
