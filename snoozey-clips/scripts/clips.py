#!/usr/bin/env python3
"""
clips.py - find the moments in a long recording that could stand on their own,
score them, and cut the ones you pick into vertical clips.

A call, a livestream or a podcast holds a few moments worth posting: someone
reacting ("wait, you built that in a weekend?"), praise ("this saved us"), a
laugh, a number, a short story with a turn. This listens for them in the words
and in the sound, scores each moment out of 100 and shows why.

    check  see which tools are installed, and how to get the rest
    find   transcribe (or take your transcript), score every 15-60s window,
           print the ranked list and save clips.json
    cut    cut the picked clips to 9:16 with one-word captions and a hook
           card, plus a clean copy and an .srt for your editor

The score is a reading of the words and the sound, not a view prediction.
It finds moments worth a look; you decide what's good.

Usage
  python3 clips.py check
  python3 clips.py find call.mp4
  python3 clips.py find call.mp4 --transcript call.vtt          # .srt, .vtt or whisper json
  python3 clips.py find call.mp4 --speaker You=you.m4a --speaker Guest=guest.m4a --me You
  python3 clips.py find call.mp4 --turns speakers.txt --me You
  python3 clips.py cut call-clips/clips.json --pick 1,3
  python3 clips.py cut call-clips/clips.json --at 3:02-4:22 --hook "He built it in a weekend"

Zoom: "Record a separate audio file for each participant" gives one track per
person. Pass them with --speaker so the list can say who talks in each clip,
and so everyone who isn't you is marked as needing to OK it.

MIT, copyright (c) 2026 snoozey.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hookscore  # noqa: E402
from common import (  # noqa: E402
    APPLE_SILICON, ASS_EVENTS, ASS_HEAD, CAP_S, INSTALL, ass_text, ass_time, bare, burn, clock, cli,
    colour, find_whisper, has_module, hidden, hide_set, keep_source, load_config, load_words, need,
    need_video, probe,
    read_cues, read_json, run, secs, srt_time, tool_table, word_end, yunet)

MIN_S, MAX_S = 15.0, 60.0
FRAME = 0.25        # seconds per loudness frame
PAUSE_S = 0.7       # a gap this long ends a sentence, for transcripts with no punctuation

REACTIONS = [
    r"\bwait,? what\b", r"\bno way\b", r"\bwhat\?!?", r"\bwow+\b", r"\bholy\b", r"\boh my god\b",
    r"\bomg\b", r"\bthat'?s (?:insane|crazy|wild|amazing|incredible|nuts|sick|huge|awesome)\b",
    r"\bare you serious\b", r"\bseriously\?", r"\byou'?re kidding\b", r"\bshut up\b",
    r"\bget out\b", r"\bi can'?t believe\b", r"\bmind ?blown\b", r"\bgoosebumps\b",
    r"\bthis is (?:insane|crazy|wild|amazing|incredible|so good)\b", r"\bdamn\b", r"\bwhoa\b",
    r"\b(?:this|that|it) (?:is|looks|'s) (?:so )?(?:mental|sick|nuts|stunning|unreal|fire|mad)\b",
    r"\babsolutely (?:stunning|beautiful|amazing|incredible)\b",
]
LAUGHS = [r"\(laugh\w*\)", r"\[laugh\w*\]", r"\bha(?:ha)+\b", r"\bhehe+\b", r"\blol\b", r"\blmao\b"]
PRAISE = [
    r"\bsaved (?:us|me|my)\b", r"\bgame ?changer\b", r"\bchanged (?:everything|my|our)\b",
    r"\bbest (?:thing|decision|money|investment)\b", r"\bworth (?:every|it)\b", r"\bi love (?:it|this|that)\b",
    r"\bwe love\b", r"\bso (?:happy|glad|grateful)\b", r"\blove what you(?:'ve)? done\b",
    r"\bdidn'?t (?:know|think) (?:that was|it was|this was) possible\b", r"\bexactly what (?:we|i) needed\b",
    r"\bblown away\b", r"\bexceeded\b", r"\bbetter than (?:i|we) (?:expected|imagined|thought)\b",
    r"\b(?:it|this) (?:just )?works\b", r"\bbeautiful\b", r"\bstunning\b",
    r"\bhighly recommend\b", r"\bshould have done this\b", r"\bready to go\b",
    r"\bi'?m (?:on board|really excited|so excited)\b", r"\bi like your work\b",
    r"\b(?:this|it) looks (?:so )?(?:good|great|amazing|clean|sick|nuts|insane)\b",
]
# Polite words ("thank you so much", "perfect") are on every call; they are not praise.

# Prices, rates and budgets: keep them private. Sales calls are full of them.
MONEY = [r"[$£€]\s?\d", r"\b\d[\d,.]*\s?(?:k\s)?(?:usd|dollars|bucks|pounds|gbp|euros?|eur|cad|aud)\b",
         r"\bper (?:month|hour|hr|week|project|page)\b", r"\ban hour\b", r"\ba month\b",
         r"\b(?:price|pricing|rates?|budget|retainer|invoice|quote|discount|deposit|fee|charge[sd]?|"
         r"down ?payment|installments?)\b"]
PROOF = [
    r"\bwent from\b", r"\bused to\b", r"\bbefore\b.*\bnow\b", r"\bsaved\b", r"\bdoubled\b",
    r"\btripled\b", r"\b\d+x\b", r"\btimes (?:more|faster)\b", r"\bin (?:a|one) (?:day|week|weekend)\b",
    r"\bfrom \d", r"\bincrease\w*\b", r"\bgrew\b", r"\bbooked\b", r"\bsigned\b", r"\bclosed\b",
]
PROBLEM = [r"\bproblem\b", r"\bstruggl\w+\b", r"\bstuck\b", r"\bmanual\w*\b", r"\bwast\w+\b",
           r"\blost\b", r"\bfrustrat\w+\b", r"\bhate\w*\b", r"\bcouldn'?t\b", r"\bdidn'?t work\b",
           r"\bbroke\w*\b", r"\bnightmare\b", r"\bmess\b", r"\bpain\b", r"\bhours\b"]
TURN = [r"\bso (?:we|i)\b", r"\bthen\b", r"\bnow\b", r"\bfinally\b", r"\bturns out\b", r"\bended up\b",
        r"\bthe result\b", r"\bbuilt\b", r"\bfixed\b", r"\bautomat\w+\b", r"\binstead\b"]
DANGLING = {"and", "but", "so", "because", "which", "that", "it", "this", "he", "she", "they",
            "yeah", "right", "exactly", "also", "then", "or", "like", "um", "uh", "okay", "those",
            "these", "him", "her", "there", "two", "three", "four", "five", "second", "third",
            "next", "another", "number", "again", "anyway", "plus"}


def compile_all(pats):
    return [re.compile(p, re.I) for p in pats]


R_REACT, R_LAUGH, R_PRAISE, R_PROOF = map(compile_all, (REACTIONS, LAUGHS, PRAISE, PROOF))
R_PROBLEM, R_TURN, R_MONEY = compile_all(PROBLEM), compile_all(TURN), compile_all(MONEY)


# ---------- numbers worth checking ----------

ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen").split()
SMALL = {w: i for i, w in enumerate(ONES)}
SMALL.update({w: (i + 2) * 10 for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split())})
SCALE = {"hundred": 100, "thousand": 1000, "k": 1000, "million": 10 ** 6, "m": 10 ** 6,
         "billion": 10 ** 9, "b": 10 ** 9}
WORDNUM = "(?:%s)" % "|".join(sorted(list(SMALL) + ["hundred", "thousand", "million", "billion"],
                                     key=len, reverse=True))
NUM_RE = re.compile(r"(?P<cur>[$£€])?\s?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
                    r"(?:\s?(?P<scale>k|m|b|million|thousand|billion)\b)?(?P<pct>\s?%|\s?percent\b)?", re.I)
WORDS_RE = re.compile(r"\b(?P<words>%s(?:[\s-]+(?:and\s+)?%s)*)\b(?P<pct>\s+percent\b)?" % (WORDNUM, WORDNUM), re.I)
MONTHS = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")


def words_value(phrase):
    """'twenty six thousand' to 26000."""
    total = cur = 0
    for w in re.split(r"[\s-]+", phrase.lower()):
        if w in SMALL:
            cur += SMALL[w]
        elif w == "hundred":
            cur = (cur or 1) * 100
        elif w in SCALE:
            total, cur = total + (cur or 1) * SCALE[w], 0
    return total + cur


def numbers_in(text):
    """The numbers that make a claim. Skips dates, years, "one" and list markers."""
    found, taken = [], []
    for m in NUM_RE.finditer(text):
        taken.append(m.span())
        if re.match(r"\s*" + MONTHS + r"\b", text[m.end():], re.I) or \
                re.search(r"\b" + MONTHS + r"\.?\s*$", text[:m.start("num")], re.I):
            continue
        v = float(m.group("num").replace(",", "")) * SCALE.get((m.group("scale") or "").lower(), 1)
        found.append((m.start(), m.end(), m.group(0).strip(), v, bool(m.group("cur") or m.group("pct"))))
    for m in WORDS_RE.finditer(text):
        if not any(s <= m.start() < e for s, e in taken):
            found.append((m.start(), m.end(), m.group(0).strip(), words_value(m.group("words")), bool(m.group("pct"))))
    out = []
    for s, e, raw, v, marked in sorted(found):
        before = text[max(0, s - 12):s].lower()
        if not marked and (v <= 1 or (1900 <= v <= 2100 and v == int(v))):
            continue
        if re.search(r"(number|step|point|part|#)\s*$", before):
            continue
        if not marked and v <= 10 and re.match(r"\s*[,.:)]", text[e:e + 2]) and (
                text[text.rfind("\n", 0, s) + 1:s].strip().lower() in ("", "but", "and", "so", "then")
                or re.search(r"[.!?]\s*(but|and)?\s*$", before)):
            continue
        out.append(raw)
    return out


# ---------- getting the words and the sound ----------

def download(url, workdir):
    if not shutil.which("yt-dlp"):
        sys.exit("Links need yt-dlp (pipx install yt-dlp). Or save the video and pass the file.")
    run(["yt-dlp", "-q", "--no-warnings", "-f", "bv*[height<=1080]+ba/b", "-o",
         os.path.join(workdir, "source.%(ext)s"), url])
    for name in sorted(os.listdir(workdir)):
        if name.startswith("source."):
            return os.path.join(workdir, name)
    sys.exit("The download produced no video.")


def same_recording(path, media):
    """Is this transcript.json one we made from this very file?"""
    try:
        with open(path, encoding="utf-8") as fh:
            made = json.load(fh).get("made_from")
    except (OSError, ValueError, AttributeError):
        return False
    return made == stamp(media)


def stamp(media):
    st = os.stat(media)
    return [os.path.basename(media), st.st_size, int(st.st_mtime)]


def no_whisper():
    sys.exit("No local transcriber found.\n"
             f"  Install one: {INSTALL['whisper']}\n"
             "  Or pass a transcript you already have: --transcript call.vtt (.srt, .vtt or whisper json)")


def transcribe(media, workdir, model=None, language=None):
    out = os.path.join(workdir, "transcript.json")
    if same_recording(out, media):
        print("using the transcript made last time", file=sys.stderr)
        return out
    tool = find_whisper() or no_whisper()
    if tool == "mlx_whisper":
        cmd = [tool, media, "--model", model or "mlx-community/whisper-large-v3-turbo", "--word-timestamps", "True",
               "--output-format", "json", "--output-dir", workdir, "--output-name", "transcript"]
    else:       # openai-whisper and whisper-ctranslate2 take the same flags
        cmd = [tool, media, "--model", model or "small", "--word_timestamps", "True",
               "--output_format", "json", "--output_dir", workdir]
    if language:
        cmd += ["--language", language]
    print(f"transcribing on this computer with {tool}. The first run downloads a model. "
          "A long call can take as long as the call...", file=sys.stderr)
    run(cmd)
    made = out if tool == "mlx_whisper" else os.path.join(
        workdir, os.path.splitext(os.path.basename(media))[0] + ".json")
    if not os.path.exists(made):
        sys.exit(f"{tool} ran but wrote no transcript. Try it by hand, or pass --transcript.")
    data = read_json(made)
    data["made_from"] = stamp(media)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    return out


def loudness(media):
    """dB per FRAME seconds, or None when numpy or ffmpeg is missing."""
    try:
        import numpy as np
    except ImportError:
        return None
    if not shutil.which("ffmpeg"):
        return None
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", media, "-ac", "1", "-ar", "16000",
                          "-f", "s16le", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    n = int(16000 * FRAME)
    if len(a) < n:
        return None
    a = a[: len(a) // n * n].reshape(-1, n)
    return 20 * np.log10(np.sqrt((a ** 2).mean(axis=1)) + 1e-6)


def events(db, words):
    """Loud moments: bursts with no words (laughs, gasps, claps) and peaks in speech."""
    if db is None:
        return []
    import numpy as np
    speech = np.zeros(len(db), dtype=bool)
    for w in words:
        speech[int(w["s"] / FRAME): int(w["e"] / FRAME) + 1] = True
    voiced = db[db > np.percentile(db, 20)]
    base = float(np.median(voiced)) if len(voiced) else float(np.median(db))
    out, i = [], 0
    while i < len(db):
        if db[i] > base + 6:
            j = i
            while j < len(db) and db[j] > base + 3:
                j += 1
            dur = (j - i) * FRAME
            wordless = not speech[i:j].any() or speech[i:j].mean() < 0.3
            if dur >= 0.5:
                out.append({"t": i * FRAME, "dur": dur, "kind": "burst" if wordless else "peak",
                            "db": float(db[i:j].max() - base)})
            i = j
        else:
            i += 1
    return out


def speaker_tracks(specs):
    tracks = {}
    for spec in specs:
        name, _, path = spec.partition("=")
        if not name.strip() or not os.path.exists(path):
            sys.exit(f"--speaker {spec}: use Name=file, with a file that exists.")
        db = loudness(path)
        if db is not None:
            tracks[name.strip()] = db
    return tracks


def who_speaks(tracks, start, end):
    """Share of the window each person is the loudest voice."""
    if not tracks:
        return {}
    import numpy as np
    a, b = int(start / FRAME), int(end / FRAME)
    names = list(tracks)
    seg = []
    for n in names:
        d = tracks[n][a:b]
        thr = float(np.median(tracks[n])) + 6     # a person's track is mostly silence
        seg.append(np.where(d > thr, d, -200.0))
    if not seg or not len(seg[0]):
        return {}
    m = min(len(s) for s in seg)
    stack = np.vstack([s[:m] for s in seg])
    top = stack.argmax(axis=0)
    active = stack.max(axis=0) > -200
    total = max(1, int(active.sum()))
    return {names[i]: round(float(((top == i) & active).sum()) / total, 2) for i in range(len(names))
            if ((top == i) & active).sum() / total >= 0.1}


def read_turns(src):
    """Who spoke when: [(seconds, name, text)] from an .srt or .vtt with names in it, or
    a text file of "mm:ss Name: words" lines."""
    if src.lower().endswith((".srt", ".vtt")):
        return [(a, name, text) for a, _, name, text in read_cues(src) if name]
    turns = []
    with open(src, encoding="utf-8-sig") as fh:
        for line in fh:
            m = re.match(r"\s*\[?((?:\d+:)?\d+:\d\d)\]?\s+([^:]+):\s*(.*)", line)
            if m:
                turns.append((float(secs(m.group(1))), m.group(2).strip(), m.group(3).strip()))
    return sorted(turns)


def who_from_turns(turns, start, end):
    """Share of the window each person holds the floor, from the speaker turns."""
    share = {}
    for k, (t, name, _) in enumerate(turns):
        t2 = turns[k + 1][0] if k + 1 < len(turns) else t + 30
        o = min(end, t2) - max(start, t)
        if o > 0:
            share[name] = share.get(name, 0) + o
    total = sum(share.values()) or 1
    return {n: round(v / total, 2) for n, v in sorted(share.items(), key=lambda x: -x[1]) if v / total >= 0.1}


# ---------- sentences and windows ----------

def sentences(words):
    out, cur = [], []
    for k, w in enumerate(words):
        cur.append(w)
        nxt = words[k + 1] if k + 1 < len(words) else None
        pause = nxt is not None and nxt["s"] - w["e"] >= PAUSE_S
        if re.search(r"[.!?]['\")\]]*$", w["w"]) or pause or (len(cur) > 40):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return [{"s": c[0]["s"], "e": c[-1]["e"], "text": "".join(x.get("raw", " " + x["w"]) for x in c).strip(),
             "words": c} for c in out]


def hits(regs, text):
    return sum(len(r.findall(text)) for r in regs)


def score_window(sents, i, j, evs, hook_cache):
    first = sents[i]["text"]
    text = " ".join(s["text"] for s in sents[i:j + 1])
    start, end = sents[i]["s"], sents[j]["e"]
    dur = end - start
    why = []

    # hook (25)
    if i not in hook_cache:
        line = " ".join(first.split()[:22])
        hook_cache[i] = hookscore.run(line)[1]
    hook = hook_cache[i] * 0.25
    if hook_cache[i] >= 65:
        why.append(f"strong first line ({hook_cache[i]:.0f})")

    # stands alone (15)
    alone = 15
    lead = re.sub(r"[^a-z']", "", first.split()[0].lower()) if first.split() else ""
    if lead in DANGLING:
        alone -= 8
    if len(first.split()) < 4:
        alone -= 4
    if sents[j]["text"].rstrip().endswith("?"):
        alone -= 4
    if alone >= 15:
        why.append("stands alone")

    # reaction and emotion (20)
    react = hits(R_REACT, text)
    laughs = hits(R_LAUGH, text)
    inside = [e for e in evs if start <= e["t"] <= end]
    bursts = [e for e in inside if e["kind"] == "burst"]
    peaks = [e for e in inside if e["kind"] == "peak"]
    reaction = min(20, react * 8 + laughs * 8 + len(bursts) * 6 + min(len(peaks), 3) * 2)
    if react:
        found = [m.group(0) for r in R_REACT for m in r.finditer(text)][:2]
        why.append("reaction: " + ", ".join(f'"{f}"' for f in found))
    if laughs or bursts:
        t = (bursts[0]["t"] if bursts else start)
        why.append(f"laugh or burst at {clock(t)}" if bursts else "laughter")

    # praise (15)
    praise_n = hits(R_PRAISE, text)
    praise = min(15, praise_n * 6)
    if praise_n:
        found = [m.group(0) for r in R_PRAISE for m in r.finditer(text)][:2]
        why.append("praise: " + ", ".join(f'"{f}"' for f in found))

    # proof (10)
    nums = numbers_in(text)
    money = hits(R_MONEY, text) + hits(R_MONEY[:2], text)   # a currency amount counts twice
    proof = 0 if money >= 2 else min(10, len(nums) * 4 + hits(R_PROOF, text) * 3)
    if nums:
        why.append("numbers: " + ", ".join(nums[:3]))

    # story shape (10)
    half = len(text) // 2
    story = (5 if hits(R_PROBLEM, text[:half]) else 0) + (5 if hits(R_TURN, text[half:]) else 0)
    if story == 10:
        why.append("problem then turn")

    # length (5)
    length = 5 if 20 <= dur <= 45 else (3 if MIN_S <= dur <= MAX_S else 0)

    # price talk (-15): rates and quotes stay off the feed
    penalty = 15 if money >= 2 else 0
    total = round(hook + alone + reaction + praise + proof + story + length - penalty)
    return {"start": round(start, 2), "end": round(end, 2), "seconds": round(dur, 1),
            "score": total, "first_line": first.strip(), "text": text.strip(), "why": why,
            "parts": {"hook": round(hook), "alone": alone, "reaction": reaction, "praise": praise,
                      "proof": proof, "story": story, "length": length, "price_talk": -penalty},
            "numbers": nums, "money": money}


def find_moments(words, evs, top=8, min_s=MIN_S, max_s=MAX_S):
    sents = sentences(words)
    cache, cands = {}, []
    for i in range(len(sents)):
        for j in range(i, len(sents)):
            dur = sents[j]["e"] - sents[i]["s"]
            if dur > max_s:
                break
            if dur >= min_s:
                cands.append(score_window(sents, i, j, evs, cache))
    cands.sort(key=lambda c: (-c["score"], c["seconds"]))
    picked = []
    for c in cands:
        overlap = any(min(c["end"], p["end"]) - max(c["start"], p["start"])
                      > 0.2 * min(c["seconds"], p["seconds"]) for p in picked)
        if not overlap:
            picked.append(c)
        if len(picked) >= top:
            break
    return picked, len(cands)


def is_me(name, me):
    """"First" matches "First Last", but "First Last" doesn't match "First Other"."""
    if not me or not name.strip() or not me.strip():
        return False
    a, b = name.lower().split(), me.lower().split()
    return a == b or (a[0] == b[0] and 1 in (len(a), len(b)))


def add_flags(clips, tracks, me, banned, turns=None):
    for c in clips:
        flags = []
        if turns:
            speakers = who_from_turns(turns, c["start"], c["end"])
        else:
            speakers = who_speaks(tracks, c["start"], c["end"]) if tracks else {}
        c["speakers"] = speakers
        others = [n for n in speakers if not is_me(n, me)]
        if others and (me or not turns):
            flags.append("needs OK from " + ", ".join(others))
        elif others:
            flags.append("needs OK from everyone here but you (pass --me to name yourself)")
        elif not tracks and not turns:
            flags.append("check who's on screen; anyone but you needs to OK it")
        for term in banned:
            if re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", c["text"], re.I):
                flags.append(f'names "{term}" (on your never_names list): it stays out of the captions, '
                             'but it is still heard. Cut around it, or drop the clip')
        if c.get("money", 0) >= 2:
            flags.append("PRIVATE, price talk: rates and quotes stay private. cut only flags it: "
                         "pick a stretch without it (--at) or drop the clip")
        elif c["numbers"]:
            flags.append("has numbers: check each one is true before posting")
        c["flags"] = flags
    return clips


def render(clips, media, total_s, n_cands, has_tracks, labels=False):
    print(f"\nCLIPS  {os.path.basename(media)}  ·  {clock(total_s)}  ·  "
          f"{n_cands} windows scored, top {len(clips)}")
    print("=" * 78)
    for k, c in enumerate(clips, 1):
        print(f" {k:>2}  {clock(c['start'])}-{clock(c['end'])}  {c['seconds']:>4.0f}s  "
              f"score {c['score']:>3}   \"{c['first_line'][:70]}\"")
        if c["why"]:
            print(f"       why: {' · '.join(c['why'])}")
        if c["speakers"]:
            print("       talking: " + ", ".join(f"{n} {int(v * 100)}%" for n, v in c["speakers"].items()))
        for f in c["flags"]:
            print(f"       ! {f}")
    print("-" * 78)
    if labels:
        print("  Who's talking comes from your speaker labels. Call apps sometimes swap two people.")
        print("  Listen before you trust a name.")
    elif not has_tracks:
        print("  Who's talking isn't known. Pass a transcript with names (--turns), or one")
        print("  audio file per person (--speaker Name=file).")
    print("  The score reads words and sound; it can't see faces or know what will travel.")
    print("  Watch the top ones, then: clips.py cut <clips.json> --pick 1,3")
    print("  (or any stretch you found yourself: --at 3:02-4:22)\n")


# ---------- cutting ----------

def face_x(media, start, end, w, h):
    """Centre of the biggest face, as a share of the width; None without OpenCV or a face."""
    boxes = face_boxes(media, start, end, w, h)
    return max(boxes, key=lambda b: b[2])[0] / w if boxes else None


def face_boxes(media, start, end, w, h, samples=7):
    """Faces that stay put across the clip, as [(centre x, centre y, face height)] in pixels,
    left to right. Two of them means a call grid: two people side by side."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return []
    net = yunet(cv2, w, h)
    if not net and not hasattr(cv2, "CascadeClassifier"):   # OpenCV 5 dropped Haar; 4.x has it
        return []
    casc = None if net else cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    seen = []
    for k in range(samples):
        t = start + (end - start) * (k + 0.5) / samples
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", media, "-frames:v", "1",
                              "-f", "rawvideo", "-pix_fmt", "bgr24" if net else "gray", "-"],
                             capture_output=True).stdout
        if len(raw) != w * h * (3 if net else 1):
            continue
        if net:
            _, faces = net.detect(np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3))
            faces = [] if faces is None else [f[:4] for f in faces if f[3] >= h / 14]
        else:
            img = np.frombuffer(raw, dtype=np.uint8).reshape(h, w)
            faces = casc.detectMultiScale(img, 1.1, 6, minSize=(h // 12, h // 12))
        seen.append([(fx + fw / 2, fy + fh / 2, fh) for fx, fy, fw, fh in faces])
    clusters = []                     # group the same face across frames
    for frame in seen:
        for cx, cy, fh in frame:
            for c in clusters:
                if abs(c["x"][0] - cx) < 0.12 * w and abs(c["y"][0] - cy) < 0.2 * h:
                    c["x"].append(cx); c["y"].append(cy); c["h"].append(fh)
                    break
            else:
                clusters.append({"x": [cx], "y": [cy], "h": [fh]})
    med = lambda v: sorted(v)[len(v) // 2]
    steady = [c for c in clusters if len(c["x"]) >= max(2, 0.4 * len(seen))]
    return sorted(((med(c["x"]), med(c["y"]), med(c["h"])) for c in steady), key=lambda b: b[0])


def panel_crop(box, w, h):
    """A 9:8 crop (half of a 9:16 frame) around one face: x, y, width, height."""
    cx, cy, fh = box
    ch = int(min(h, max(fh * 2.0, h * 0.25)))   # head and shoulders, inside one call tile
    cw = int(min(w, ch * 9 / 8))
    ch = int(cw * 8 / 9)
    x = int(min(max(cx - cw / 2, 0), w - cw))
    y = int(min(max(cy - ch * 0.45, 0), h - ch))
    return x, y, cw // 2 * 2, ch // 2 * 2


def stack_filter(panels):
    """Two crops stacked into one 1080x1920 frame, first on top."""
    parts = [f"[0:v]crop={cw}:{ch}:{x}:{y},scale=1080:960,setsar=1[p{k}]" for k, (x, y, cw, ch) in enumerate(panels)]
    return ";".join(parts) + ";[p0][p1]vstack=inputs=2[v]"


def caption_files(words, start, end, hook, look, base, word_v=620, hook_v=220, hide=()):
    """Write base.ass (one word at a time, plus the hook card) and base.srt. Words in
    `hide` (never_names) are left out of both."""
    clip_words = [w for w in words if w["s"] >= start - 0.05 and w["e"] <= end + 0.05
                  and not hidden(w["w"], hide)]
    font = look["font"]
    text, edge = colour(look["caption_color"]), colour(look["outline_color"])
    hook_text, box = colour(look["hook_color"]), colour(look["hook_box"])
    ass = ASS_HEAD + [
        f"Style: Word,{font},96,{text},{text},{edge},&H64000000,-1,0,0,0,100,100,0,0,1,5,2,2,60,60,{word_v + 33},1",
        # hook: on a solid box (BorderStyle 3), so it reads over a busy screen
        f"Style: Hook,{font},84,{hook_text},{hook_text},{box},{box},-1,0,0,0,100,100,0,0,3,24,0,8,90,90,{hook_v - 70},1",
    ] + ASS_EVENTS
    if hook:
        ass.append(f"Dialogue: 1,{ass_time(0)},{ass_time(min(4.5, end - start))},Hook,,0,0,0,,{ass_text(hook)}")
    srt = []
    for k, w in enumerate(clip_words):
        s = max(0.0, w["s"] - start)
        nxt = clip_words[k + 1]["s"] - start if k + 1 < len(clip_words) else None
        e = word_end(s, w["e"] - start, nxt)
        word = bare(w["w"])
        if not word:
            continue
        ass.append(f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Word,,0,0,0,,{word}")
        srt.append(f"{len(srt) + 1}\n{srt_time(s)} --> {srt_time(e)}\n{word}\n")
    with open(base + ".ass", "w", encoding="utf-8") as fh:
        fh.write("\n".join(ass) + "\n")
    with open(base + ".srt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(srt))


def panel_from(spec, w, h):
    """'x,y,w,h' as shares of the frame, widened or heightened to 9:8 around its centre."""
    try:
        fx, fy, fw, fh = (float(v) for v in spec.split(","))
    except ValueError:
        sys.exit(f"--panel {spec}: use four numbers, x,y,w,h, each 0 to 1.")
    if not (0 <= fx < 1 and 0 <= fy < 1 and 0 < fw <= 1 and 0 < fh <= 1):
        sys.exit(f"--panel {spec}: each number is a share of the frame, 0 to 1.")
    pw, ph = fw * w, fh * h
    if pw / ph > 9 / 8:
        ph = pw * 8 / 9
    else:
        pw = ph * 9 / 8
    pw, ph = min(pw, w), min(ph, h)
    cx, cy = (fx + fw / 2) * w, (fy + fh / 2) * h
    x0 = int(min(max(cx - pw / 2, 0), w - pw))
    y0 = int(min(max(cy - ph / 2, 0), h - ph))
    return x0, y0, int(pw) // 2 * 2, int(ph) // 2 * 2


def starts_sentence(words, t):
    """Does a stretch starting at t start on a new sentence? A fragment from the middle of
    one makes a bad hook card."""
    before = [w for w in words if w["s"] < t]
    if not before:
        return True
    after = next((w for w in words if w["s"] >= t), None)
    return bool(re.search(r"[.!?]['\")\]]*$", before[-1]["w"])) or (
        after is not None and after["s"] - before[-1]["e"] >= PAUSE_S)


def picked_jobs(args, data, words, cfg, folder, length):
    """The clips to cut, from --pick numbers and --at times. Every one is checked first."""
    jobs = []
    for x in filter(None, (v.strip() for v in (args.pick or "").split(","))):
        if not x.isdigit() or not 1 <= int(x) <= len(data["clips"]):
            sys.exit(f"--pick {x}: choose from 1 to {len(data['clips'])}.")
        jobs.append((int(x), data["clips"][int(x) - 1]))
    for n, span in enumerate(args.at, 1):
        a, dash, b = span.partition("-")
        if not dash or not b.strip():
            sys.exit(f"--at {span}: give a start and an end, like 3:02-4:22.")
        start, end = secs(a), secs(b)
        if end <= start:
            sys.exit(f"--at {span}: the end is not after the start.")
        if start >= length:
            sys.exit(f"--at {span}: the recording is only {clock(length)} long.")
        if end > length + 0.5:
            print(f"  --at {span}: the recording ends at {clock(length)}, so the clip does too.")
        end = min(end, length)
        inside = [w for w in words if start <= w["s"] < end]
        text = " ".join(w["w"] for w in inside)
        c = {"start": start, "end": end, "text": text, "numbers": numbers_in(text),
             "money": hits(R_MONEY, text) + hits(R_MONEY[:2], text),
             "first_line": next((s["text"] for s in sentences(inside)), "") if starts_sentence(words, start) else ""}
        saved = os.path.join(folder, "speakers.txt")
        turns = read_turns(saved) if os.path.exists(saved) else None
        add_flags([c], {}, cfg["me"] or data.get("me"), cfg["never_names"], turns)
        jobs.append((f"at{n}", c))
    if not jobs:
        sys.exit("Say which: --pick 1,3 or --at 3:02-4:22")
    return jobs


def frame_filter(args, media, start, end, w, h):
    """How to turn this stretch into 1080x1920: (ffmpeg arguments, is it stacked, how)."""
    panels = None
    if args.panel:
        if len(args.panel) != 2:
            sys.exit("--panel takes two regions, top then bottom.")
        panels, how = [panel_from(s, w, h) for s in args.panel], "your two panels, stacked"
    elif args.layout != "single" and args.x is None and w / h > 9 / 16:
        boxes = face_boxes(media, start, end, w, h)
        big = sorted(boxes, key=lambda b: -b[2])[:2]
        # a grid has two faces of about the same size; a small one is a corner
        # inset (yourself, while the other person talks), so it stays a single crop
        if len(big) == 2 and (big[1][2] >= 0.6 * big[0][2] or args.layout == "stack"):
            panels = [panel_crop(b, w, h) for b in sorted(big, key=lambda b: b[0])]
            how = "two faces, stacked (left on top; --layout single for one)"
        elif args.layout == "stack":
            print(f"  found {len(boxes)} face(s), not two; using one crop. Pass --panel twice to choose.")
    if panels:
        return ["-filter_complex", stack_filter(panels), "-map", "[v]", "-map", "0:a?"], True, how
    x, how = args.x, "your --x"
    if x is None:
        x = face_x(media, start, end, w, h)
        how = "face found" if x is not None else (
            "centre (no face found; set --x)" if has_module("cv2") else
            f"centre (to follow faces: {INSTALL['python']})")
        x = 0.5 if x is None else x
    if w / h > 9 / 16:
        cw = int(h * 9 / 16) // 2 * 2
        cx = int(min(max(x * w - cw / 2, 0), w - cw))
        vf = f"crop={cw}:{h}:{cx}:0,scale=1080:1920,setsar=1"
    else:
        how = "whole frame (already vertical)"
        vf = ("scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,"
              "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1")
    return ["-vf", vf], False, how


def cut(args):
    need(captions=not args.no_captions)
    cfg = load_config(args.config)
    if args.font:
        cfg["font"] = args.font
    if args.fonts_dir:
        cfg["fonts_dir"] = args.fonts_dir
    if args.x is not None and not 0 <= args.x <= 1:
        sys.exit("--x goes from 0 (left) to 1 (right).")
    data = read_json(args.clips)
    if not isinstance(data, dict) or not {"clips", "media", "transcript"} <= set(data):
        sys.exit(f"{args.clips} isn't a clips.json from find.")
    folder = os.path.dirname(os.path.abspath(args.clips))
    media = os.path.abspath(args.video or data["media"])
    info = need_video(media)
    w, h, length = info["w"], info["h"], info["seconds"]
    words = load_words(data["transcript"])
    cfg["never_names"] = sorted(set(cfg["never_names"]) | set(data.get("never_names") or []))
    hide = hide_set(cfg["never_names"])
    if args.hook and any(hidden(w, hide) for w in args.hook.split()):
        sys.exit("The --hook says a name on your never_names list.")
    jobs = picked_jobs(args, data, words, cfg, folder, length)
    outdir = os.path.abspath(args.out or folder)
    os.makedirs(outdir, exist_ok=True)
    if args.hook and len(jobs) > 1:
        print("  the same --hook goes on every clip here; cut them one at a time for different ones")
    for k, c in jobs:
        start, end = max(0.0, c["start"] - 0.25), min(length, c["end"] + 0.35)
        if end - start > CAP_S:
            print(f"  cut short at {CAP_S:.0f} seconds; pick a shorter stretch to choose the ending")
            end = start + CAP_S
        name = f"clip-{k:02d}" if isinstance(k, int) else f"clip-{k}-{clock(c['start']).replace(':', '')}"
        base = os.path.join(outdir, name)
        clean, final = base + "-clean.mp4", base + ".mp4"
        keep_source(media, clean, final)
        frame_args, stacked, how = frame_filter(args, media, start, end, w, h)
        # no metadata: a recording can carry its title, the date and where it was made
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.2f}", "-to", f"{end:.2f}", "-i", media,
             *frame_args, "-map_metadata", "-1", "-map_chapters", "-1",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", clean])
        # A hook card has to be short. Use the first line only when it is.
        first = c["first_line"]
        hook = args.hook if args.hook is not None else (first if len(first.split()) <= 10 else "")
        if any(hidden(w, hide) for w in hook.split()):
            hook = ""       # never a name from never_names on the card
        if args.no_hook:
            hook = ""
        elif not hook:
            print(f"  {name}: no hook card (the first line is long, starts mid-sentence or says a name). "
                  "Write one with --hook.")
        caption_files(words, start, end, hook, cfg, base, *((885, 220) if stacked else (620, 220)), hide=hide)
        if not args.no_captions:
            burn(clean, base + ".ass", final, [cfg["font"]], cfg["fonts_dir"])
        print(f"  {name}  {clock(c['start'])}-{clock(c['end'])}  {end - start:.0f}s  framing: {how}")
        print(f"        {final if not args.no_captions else clean}")
        print(f"        clean copy for your editor: {clean}  ·  captions: {base}.srt")
        for f in c.get("flags", []):
            print(f"        ! {f}")
    print("  Nobody is blurred in these. Anyone else seen or heard has to OK the clip before you post it.")


def find(args):
    is_url = bool(re.match(r"https?://", args.source))
    if not is_url and not os.path.exists(args.source):
        sys.exit(f"No recording at {args.source}.")
    if not 0 < args.min < args.max:
        sys.exit("--min has to be above 0 and below --max.")
    need()
    cfg = load_config(args.config)
    me = args.me or cfg["me"]
    R_REACT.extend(re.compile(r"(?<!\w)" + re.escape(p) + r"(?!\w)", re.I) for p in cfg["reactions"])
    R_PRAISE.extend(re.compile(r"(?<!\w)" + re.escape(p) + r"(?!\w)", re.I) for p in cfg["praise"])
    if args.transcript:
        load_words(args.transcript)     # a bad transcript stops here, before any download
    if is_url:
        outdir = os.path.abspath(args.out or "post-clips")
    else:
        src = os.path.abspath(args.source)
        outdir = os.path.abspath(args.out or os.path.splitext(src)[0] + "-clips")
    if not args.transcript and not find_whisper() and (
            is_url or not same_recording(os.path.join(outdir, "transcript.json"), src)):
        no_whisper()
    os.makedirs(outdir, exist_ok=True)
    media = download(args.source, outdir) if is_url else src
    info = probe(media)
    if not info["audio"] and not args.transcript:
        sys.exit("This recording has no sound, so there is nothing to transcribe.")
    tpath = os.path.abspath(args.transcript) if args.transcript else transcribe(
        media, outdir, args.model, args.language)
    words = load_words(tpath)
    if info["seconds"] and words[-1]["e"] > info["seconds"] + 5:
        print(f"  ! the transcript runs to {clock(words[-1]['e'])} but the recording ends at "
              f"{clock(info['seconds'])}. Is it the right one?")
    if not has_module("numpy"):
        print("  numpy isn't installed, so laughs and loud moments aren't heard. Words only.")
    evs = events(loudness(media), words)
    tracks = speaker_tracks(args.speaker)
    turns = read_turns(args.turns) if args.turns else None
    if args.turns and not turns:
        sys.exit(f"No speaker names found in {args.turns}. Lines should read: 3:02 Name: words")
    if not turns and tpath.lower().endswith((".srt", ".vtt")):
        turns = read_turns(tpath) or None
    saved = os.path.join(outdir, "speakers.txt")
    if turns and not (os.path.exists(saved) and args.turns and os.path.samefile(saved, args.turns)):
        with open(saved, "w", encoding="utf-8") as fh:
            fh.writelines(f"{clock(t)} {n}: {x}\n" for t, n, x in turns)
    clips, n = find_moments(words, evs, args.top, args.min, min(args.max, CAP_S))
    add_flags(clips, tracks, me, cfg["never_names"], turns)
    total = info["seconds"] or words[-1]["e"]
    out = {"media": media, "transcript": tpath, "seconds": round(total, 1),
           "speakers": list(tracks) or sorted({t[1] for t in turns or []}), "me": me,
           "never_names": cfg["never_names"], "clips": clips}
    path = os.path.join(outdir, "clips.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2, ensure_ascii=False)
    if args.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return
    render(clips, media, total, n, bool(tracks), bool(turns))
    if not clips:
        print(f"  Nothing between {args.min:g} and {args.max:g} seconds. Try a smaller --min.")
    print(f"  saved {path}\n")


def check(_args):
    rows = tool_table()
    for name, found, use, how in rows:
        print(f"  {'ok     ' if found else 'MISSING'}  {name:<28} for {use}")
        if not found:
            print(f"           {how}")
    if APPLE_SILICON is False and shutil.which("mlx_whisper"):
        print("  mlx_whisper only runs on Apple Silicon, so it's skipped here.")
    if not all(found for _, found, use, _ in rows[:2]):
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description="Find and cut the strongest moments in a long recording.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("check", help="see which tools are installed")
    k.set_defaults(fn=check)
    f = sub.add_parser("find", help="score the recording and list the best moments")
    f.add_argument("source", help="video or audio file, or a link")
    f.add_argument("--transcript", help="a transcript you already have: .srt, .vtt or whisper json")
    f.add_argument("--model", help="whisper model to use")
    f.add_argument("--language", help="language spoken, e.g. en")
    f.add_argument("--speaker", action="append", default=[], metavar="NAME=FILE",
                   help="one audio track per person (Zoom's separate audio files)")
    f.add_argument("--turns", metavar="FILE", help='who spoke when: a .vtt with names, or "3:02 Name: words" lines')
    f.add_argument("--me", help="your name among the speakers; everyone else needs to OK a clip")
    f.add_argument("--top", type=int, default=8)
    f.add_argument("--min", type=float, default=MIN_S)
    f.add_argument("--max", type=float, default=MAX_S)
    f.add_argument("--out", help="folder for the transcript, clips.json and clips")
    f.add_argument("--config", help="your settings file (see references/config.md)")
    f.add_argument("--json", action="store_true")
    f.set_defaults(fn=find)
    c = sub.add_parser("cut", help="cut picked moments to 9:16 with captions")
    c.add_argument("clips", help="the clips.json from find")
    c.add_argument("--pick", help="numbers from the list, e.g. 1,3")
    c.add_argument("--at", action="append", default=[], metavar="START-END",
                   help="cut a stretch you chose yourself, e.g. 3:02-4:22 (repeatable)")
    c.add_argument("--video", help="the video, if it moved since find")
    c.add_argument("--x", type=float, help="where to centre the crop, 0 (left) to 1 (right)")
    c.add_argument("--layout", choices=["auto", "single", "stack"], default="auto",
                   help="auto stacks two people side by side (a call grid) one above the other")
    c.add_argument("--panel", action="append", metavar="X,Y,W,H",
                   help="choose the stacked regions yourself, as shares of the frame (twice: top, bottom)")
    c.add_argument("--hook", help="hook card text for the first 4.5s (default: the first line, if 10 words or fewer)")
    c.add_argument("--no-hook", action="store_true")
    c.add_argument("--no-captions", action="store_true")
    c.add_argument("--font", help="caption font (default: Arial)")
    c.add_argument("--fonts-dir", help="a folder with your font files")
    c.add_argument("--out", help="folder for the clips (default: next to clips.json)")
    c.add_argument("--config", help="your settings file (see references/config.md)")
    c.set_defaults(fn=cut)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    cli(main)
