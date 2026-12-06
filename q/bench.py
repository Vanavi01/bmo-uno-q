"""Benchmark a running llama-server on the BMO test sets.

  python3 bench.py <label> [port] [set]
    set = dev (my 30) | victor (your 16) | all (dev+victor, default) | holdout (your final 21)
    ALWAYS use a new label per model/run. Run `holdout` rarely: only to report a score.
Writes results_<label>_<set>.json and prints a summary you can paste in the writeup.

Scoring: a case passes if the model's actions equal one of the accepted lists
(same skills, same order, listed args match). `reply` actions are ignored unless
the expected list contains `reply` (then at least one reply must be present).
Arg checks: equality, except text_has = case-insensitive substring. A delay
(after_minutes) the case doesn't expect is a failure.
"""
import json
import sys
import time

from llm_common import ask, normalize, validate, finalize


def A(skill, **kw):
    return dict(skill=skill, **kw)


# (category, prompt, [accepted action lists])
DEV = [
    # ---- easy: single skill ----
    ("easy", "remind me in 30 minutes to submit the lab", [[A("add_reminder", in_minutes=30, text_has="submit")]]),
    ("easy", "remind me in an hour to take my pills", [[A("add_reminder", in_minutes=60, text_has="pill")]]),
    ("easy", "set a reminder for 2 hours from now to call mom", [[A("add_reminder", in_minutes=120, text_has="mom")]]),
    ("easy", "look happy", [[A("set_mood", mood="happy")]]),
    ("easy", "act surprised", [[A("set_mood", mood="surprised")]]),
    ("easy", "you seem tired, go to sleep", [[A("set_mood", mood="sleepy")]]),
    ("easy", "play some music", [[A("play_music")]]),
    ("easy", "play something upbeat", [[A("play_music", vibe="energetic")]]),
    ("easy", "put on something relaxing", [[A("play_music", vibe="chill")]]),
    ("easy", "give me a finn quote", [[A("quote", tag="finn")]]),
    ("easy", "say something like jake", [[A("quote", tag="jake")]]),
    ("easy", "tell me a bmo quote", [[A("quote", tag="bmo")]]),
    ("easy", "give me an adventure time quote", [[A("quote")]]),
    ("easy", "what are you doing", [[A("get_status")]]),
    ("easy", "status", [[A("get_status")]]),
    # ---- compound: 2-3 skills in order ----
    ("compound", "remind me in 10 minutes to stretch and play something chill",
     [[A("add_reminder", in_minutes=10, text_has="stretch"), A("play_music", vibe="chill")],
      [A("add_reminder", in_minutes=10, text_has="stretch"), A("play_music", vibe="chill", after_minutes=10)]]),  # ambiguous
    ("compound", "look sleepy then tell me what you're doing",
     [[A("set_mood", mood="sleepy"), A("get_status")]]),
    ("compound", "be happy and give me a jake quote",
     [[A("set_mood", mood="happy"), A("quote", tag="jake")]]),
    ("compound", "remind me in 5 minutes to drink water, then look sleepy",
     [[A("add_reminder", in_minutes=5, text_has="water"), A("set_mood", mood="sleepy")],
      [A("add_reminder", in_minutes=5, text_has="water"), A("set_mood", mood="sleepy", after_minutes=5)]]),  # ambiguous
    ("compound", "play something energetic and tell me your status",
     [[A("play_music", vibe="energetic"), A("get_status")]]),
    ("compound", "remind me in 20 minutes to email my professor, play something chill, and look happy",
     [[A("add_reminder", in_minutes=20, text_has="email"), A("play_music", vibe="chill"), A("set_mood", mood="happy")]]),
    ("compound", "give me a finn quote then a bmo quote",
     [[A("quote", tag="finn"), A("quote", tag="bmo")]]),
    # ---- ambiguous / fuzzy: several answers are acceptable ----
    ("fuzzy", "switch up the vibe", [[A("play_music")]]),
    ("fuzzy", "i'm bored", [[A("play_music")], [A("quote")], [A("set_mood")]]),
    ("fuzzy", "how are you holding up", [[A("get_status")]]),
    ("fuzzy", "cheer me up", [[A("set_mood", mood="happy")], [A("set_mood", mood="excited")],
                              [A("quote")], [A("play_music", vibe="energetic")],
                              [A("set_mood", mood="excited"), A("play_music", vibe="energetic")]]),
    ("fuzzy", "wake up!", [[A("set_mood", mood="surprised")], [A("set_mood", mood="happy")]]),
    ("fuzzy", "don't forget to buy milk in half an hour", [[A("add_reminder", in_minutes=30, text_has="milk")]]),
    ("fuzzy", "BMO, i'm done studying, let's relax",
     [[A("play_music", vibe="chill")], [A("set_mood", mood="happy")]]),
    ("fuzzy", "what's up", [[A("get_status")], [A("reply")]]),
]

# Victor's own wording, from Victor_smoke_test.txt (answer key translated to actions).
VICTOR = [
    ("victor", "dont forget to add a reminder in 10 minutes to check the oven",
     [[A("add_reminder", in_minutes=10, text_has="oven")]]),
    ("victor", "i have a cake in the oven and it needs to come out in exactly 18 minutes, can you remind me?",
     [[A("add_reminder", in_minutes=18)]]),
    ("victor", "hey bmo how you doing", [[A("get_status")]]),
    ("victor", "why do you look so sleepy", [[A("get_status")]]),
    ("victor", "can you offer me some advice", [[A("quote")]]),
    ("victor", "play something upbeat please", [[A("play_music", vibe="energetic")]]),
    ("victor", "can you switch up the vibe, im not really feeling this song", [[A("play_music", vibe="next")]]),
    ("victor", "what would finn say in this situation bmo", [[A("quote", tag="finn")]]),
    ("victor", "could you set a reminder to get ready for bed in like 30 min? make sure you are ready to sleep too.",
     [[A("add_reminder", in_minutes=30), A("set_mood", mood="sleepy", after_minutes=30)]]),
    ("victor", "bmo i got a 100 on my test!",
     [[A("set_mood", mood="happy"), A("reply")], [A("set_mood", mood="excited"), A("reply")]]),
    ("victor", "what are you up to right now", [[A("get_status")]]),
    ("victor", "sup bmo how it do", [[A("get_status")]]),
    ("victor", "yo get hype bmo!!",
     [[A("set_mood", mood="excited"), A("play_music", vibe="energetic")],
      [A("set_mood", mood="excited"), A("reply"), A("play_music", vibe="energetic")]]),
    ("victor", "say something wise", [[A("quote")], [A("set_mood", mood="neutral"), A("quote")]]),
    ("victor", "you the goat bmo", [[A("set_mood", mood="happy"), A("reply")],
                                    [A("set_mood", mood="excited"), A("reply")]]),
    ("victor", "wake me up to something energetic in 15 minutes",
     [[A("add_reminder", in_minutes=15), A("play_music", vibe="energetic", after_minutes=15)]]),
]


# Victor's FINAL HOLD-OUT (Victor_holdout.txt). Do NOT tune prompts/schema against failures here.
# Cases 6 and 19 test features that don't exist yet (help skill, angry mood): expected to fail for now.
# Judgment calls (Victor): #12 any of status / reply / both pass; #16 reply only;
# #21 = reminder(5) + surprised mood + upbeat music delayed 5 min (reminder/mood in either order).
HOLDOUT = [
    ("holdout", "hey bbmo how are you", [[A("get_status")]]),
    ("holdout", "what up bmo", [[A("get_status")]]),
    ("holdout", "Can you set a tmer for 30 minutes pls", [[A("add_reminder", in_minutes=30)]]),
    ("holdout", "I have smthn in the oven can you time 50 minutes", [[A("add_reminder", in_minutes=50)]]),
    ("holdout", "i fogot my laundry can you remind in 10 to get my stuff from the dryer",
     [[A("add_reminder", in_minutes=10)]]),
    ("holdout", "show me what you can do", [[A("help")]]),
    ("holdout", "play smthn for me", [[A("play_music")]]),
    ("holdout", "lets vibe out to something", [[A("play_music")]]),
    ("holdout", "im trynna listen to some music could u play some", [[A("play_music")]]),
    ("holdout", "im not really feelin it can you switch it up?", [[A("play_music", vibe="next")]]),
    ("holdout", "how u doin", [[A("get_status")]]),
    ("holdout", "speak to me bmo", [[A("get_status"), A("reply")], [A("get_status")], [A("reply")]]),
    ("holdout", "can you tel me a wuote", [[A("quote")]]),
    ("holdout", "play some msuic", [[A("play_music")]]),
    ("holdout", "ho are you doing today?", [[A("get_status")]]),
    ("holdout", "do you miss finn dn jake?", [[A("reply")]]),
    ("holdout", "dont look so sad bmo!", [[A("set_mood", mood="happy")]]),
    ("holdout", "are you as sleepy as i am right now", [[A("set_mood", mood="sleepy")]]),
    ("holdout", "get mad bmo!!!", [[A("set_mood", mood="angry")]]),
    ("holdout", "Wazz up!", [[A("get_status"), A("reply")]]),
    ("holdout", "BMO I NEED UR HELP SET A TIMER FOR 5 MINUTES RIGHT NOW TO PLAY UBBEAT MUSIC",
     [[A("add_reminder", in_minutes=5), A("set_mood", mood="surprised"),
       A("play_music", vibe="energetic", after_minutes=5)],
      [A("set_mood", mood="surprised"), A("add_reminder", in_minutes=5),
       A("play_music", vibe="energetic", after_minutes=5)]]),
]


def matches(got, want):
    if len(got) != len(want):
        return False
    for g, w in zip(got, want):
        if g.get("skill") != w["skill"]:
            return False
        if "after_minutes" in g and "after_minutes" not in w:
            return False  # unexpected delay
        for k, v in w.items():
            if k == "skill":
                continue
            if k == "text_has":
                if v.lower() not in str(g.get("text", "")).lower():
                    return False
            elif g.get(k) != v:
                return False
    return True


def match_case(got, want):
    got_nr = [g for g in got if g.get("skill") != "reply"]
    want_nr = [w for w in want if w["skill"] != "reply"]
    need_reply = len(want_nr) != len(want)
    replied = len(got_nr) != len(got)
    return (replied or not need_reply) and matches(got_nr, want_nr)


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else "model"
    port = sys.argv[2] if len(sys.argv) > 2 else "8089"
    which = sys.argv[3] if len(sys.argv) > 3 else "all"
    cases = {"dev": DEV, "victor": VICTOR, "holdout": HOLDOUT, "all": DEV + VICTOR}[which]

    print("Warm-up request (processes the system prompt once)...")
    t0 = time.time()
    ask("status", port)
    print(f"cold start: {time.time() - t0:.1f}s\n")

    rows, by_cat = [], {}
    for cat, prompt, accepted in cases:
        parsed, text, dt, tm, ntok = ask(prompt, port)
        valid = parsed is not None
        got = finalize(validate(prompt, normalize(parsed.get("actions", [])))) if valid else []
        ok = valid and any(match_case(got, w) for w in accepted)
        rows.append(dict(cat=cat, prompt=prompt, ok=ok, valid=valid, secs=dt, tokens=ntok,
                         gen_tps=tm.get("predicted_per_second"), output=text))
        c = by_cat.setdefault(cat, [0, 0])
        c[0] += ok
        c[1] += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {cat:8} {dt:5.1f}s  {prompt}")
        if not ok:
            print(f"         got: {text}")

    n = len(rows)
    print(f"\n=== {label} ({which}) ===")
    print(f"valid JSON : {sum(r['valid'] for r in rows)}/{n}")
    print(f"correct    : {sum(r['ok'] for r in rows)}/{n}  " +
          "  ".join(f"{k}={v[0]}/{v[1]}" for k, v in by_cat.items()))
    print(f"avg latency: {sum(r['secs'] for r in rows) / n:.1f}s   "
          f"avg out tokens: {sum(r['tokens'] for r in rows) / n:.0f}")
    fn = f"results_{label}_{which}.json"
    with open(fn, "w") as f:
        json.dump(rows, f, indent=1)
    print(f"saved {fn}")


if __name__ == "__main__":
    main()
