#!/usr/bin/env python3
"""
Offline checks for snoozey-clips. Standard library only: no ffmpeg, no
transcriber, no network. The numpy and OpenCV checks run when they're installed.

    python3 tests/test_clips.py
"""

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "snoozey-clips", "scripts"))
import clips  # noqa: E402
import common  # noqa: E402
import duo  # noqa: E402
import reveal  # noqa: E402

failures = []


def check(name, ok):
    print(("ok    " if ok else "FAIL  ") + name)
    if not ok:
        failures.append(name)


def stops(fn, *a):
    """True when fn exits with a message instead of carrying on."""
    try:
        fn(*a)
    except SystemExit as e:
        return bool(e.code)
    return False


def fake_words(script):
    """[(start, text)] lines into whisper-like words at 3 words a second."""
    words = []
    for start, line in script:
        t = start
        for tok in line.split():
            words.append({"w": tok, "raw": " " + tok, "s": t, "e": t + 0.3})
            t += 0.33
    return words


# ---------- finding moments ----------

filler = "We talked about the timeline for the project and the next steps for the team."
script, t = [], 0.0
for _ in range(12):
    script.append((t, filler))
    t += 6
script += [
    (t, "Before this we were doing every follow up by hand and losing leads every week."),
    (t + 6, "Wait, what? You built that in a weekend? That's insane."),
    (t + 11, "Honestly this saved us twenty hours a week, it's a game changer."),
    (t + 17, "I didn't think that was possible."),
]
t += 22
for _ in range(12):
    script.append((t, filler))
    t += 6
best, n = clips.find_moments(fake_words(script), [], top=3)
top = best[0]
check("windows were scored", n > 10)
check("the reaction moment ranks first", "Wait, what?" in top["text"] or "saved us" in top["text"])
check("reaction and praise are named in why", any("reaction" in w for w in top["why"])
      and any("praise" in w for w in top["why"]))
check("clip length is in range", clips.MIN_S <= top["seconds"] <= clips.MAX_S)
check("picks don't overlap", all(
    min(a["end"], b["end"]) - max(a["start"], b["start"]) <= 0.2 * min(a["seconds"], b["seconds"])
    for i, a in enumerate(best) for b in best[i + 1:]))

dangling = clips.sentences(fake_words([(0, "And then he said it worked."), (3, "We closed the deal.")]))
plain = clips.sentences(fake_words([(0, "My client said it worked."), (3, "We closed the deal.")]))
check("starting on 'And' scores lower for standing alone",
      clips.score_window(dangling, 0, 1, [], {})["parts"]["alone"] < clips.score_window(plain, 0, 1, [], {})["parts"]["alone"])
polite = clips.sentences(fake_words([(0, "Okay thank you so much, perfect, perfect."), (4, "We can talk on Monday then.")]))
check("polite filler is not praise", clips.score_window(polite, 0, 1, [], {})["parts"]["praise"] == 0)
pricey = clips.sentences(fake_words([(0, "So the plan is 930 USD per month."), (4, "Or $500 if you pay the deposit now.")]))
pc = clips.score_window(pricey, 0, 1, [], {})
check("price talk loses points", pc["parts"]["price_talk"] < 0 and pc["parts"]["proof"] == 0)
clips.add_flags([pc], {}, None, [])
check("price talk is flagged private", any("PRIVATE" in f for f in pc["flags"]))
flat = [{"w": w, "raw": " " + w, "s": i * 0.3 + (1.0 if i >= 5 else 0), "e": i * 0.3 + 0.25 + (1.0 if i >= 5 else 0)}
        for i, w in enumerate("so we built it then we shipped the whole thing".split())]
check("a long pause ends a sentence without punctuation", len(clips.sentences(flat)) == 2)

clips.add_flags(best, {}, None, ["Example Co"])
check("with no speaker names, ask who's on screen", any("who's on screen" in f for f in best[0]["flags"]))
c = {"start": 0, "end": 5, "text": "Example Co loved it", "numbers": []}
clips.add_flags([c], {}, None, ["Example Co"])
check("a never_names name is flagged", any("never_names" in f for f in c["flags"]))
check("'Host' is 'Host Person', 'Host Other' isn't", clips.is_me("Host Person", "Host")
      and not clips.is_me("Host Other", "Host Person"))

check("numbers: money, words, and no dates or years",
      clips.numbers_in("We saved $26,000 and twenty hours on 5 March 2025.") == ["$26,000", "twenty"])
check("numbers: list markers and 'one' are skipped", clips.numbers_in("Number one, start.\nTwo, send it. Step 3 is done.") == [])

try:
    import numpy as np
    tracks = {"Host": np.r_[np.full(40, -20.0), np.full(40, -60.0)],
              "Guest": np.r_[np.full(40, -60.0), np.full(40, -20.0)]}
    check("speaker tracks say who talks", set(clips.who_speaks(tracks, 0, 20)) == {"Host", "Guest"})
    c = {"start": 0, "end": 20, "text": "x", "numbers": []}
    clips.add_flags([c], tracks, "Host", [])
    check("anyone but me needs an OK", any("needs OK from Guest" in f for f in c["flags"]))
except ImportError:
    print("skip  speaker tracks (numpy not installed)")

# ---------- transcripts in every shape ----------

with tempfile.TemporaryDirectory() as d:
    def write(name, body):
        path = os.path.join(d, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body if isinstance(body, str) else json.dumps(body))
        return path

    ws = common.load_words(write("w.json", {"segments": [{"start": 0, "end": 2, "text": " I closed $26,000.", "words": [
        {"word": " I", "start": 0.0, "end": 0.2}, {"word": " closed", "start": 0.2, "end": 0.6},
        {"word": " $26", "start": 0.6, "end": 1.0}, {"word": ",000.", "start": 1.0, "end": 1.4}]}]}))
    check("whisper json: a split number is one word", [w["w"] for w in ws] == ["I", "closed", "$26,000."])
    ws = common.load_words(write("api.json", {"text": "Hi there", "words": [
        {"word": "Hi", "start": 0, "end": 0.3}, {"word": "there", "start": 0.4, "end": 0.8}]}))
    check("words with no spaces in front stay apart", [w["w"] for w in ws] == ["Hi", "there"])
    ws = common.load_words(write("cpp.json", {"transcription": [
        {"offsets": {"from": 1000, "to": 2000}, "text": " Hello world"}]}))
    check("whisper.cpp json reads, times in ms", ws[0]["s"] == 1.0 and ws[-1]["e"] == 2.0)
    ws = common.load_words(write("plain.json", [{"start": 3, "end": 4, "text": "one two"}]))
    check("a plain list of segments reads", [w["w"] for w in ws] == ["one", "two"] and ws[0]["s"] == 3)
    srt = write("a.srt", "1\n00:00:01,000 --> 00:00:03,000\nGuest Person: Wait, what?\n\n"
                "2\n00:01:00,500 --> 00:01:02,000\nThat's insane.\n")
    ws = common.load_words(srt)
    check("srt reads, and the speaker name is not a caption word",
          [w["w"] for w in ws] == ["Wait,", "what?", "That's", "insane."] and ws[2]["s"] == 60.5)
    vtt = write("a.vtt", "WEBVTT\n\n00:00.000 --> 00:02.000\n<v Host Person>Hello there\n\n"
                "00:02.000 --> 00:04.000\nHello there\nhow are you\n\n1:00:00.000 --> 1:00:01.000\nBye\n")
    cues = common.read_cues(vtt)
    check("vtt: voice tags give the speaker, rolling lines aren't doubled, hours read",
          cues[0][2] == "Host Person" and cues[1][3] == "how are you" and cues[2][0] == 3600)
    turns = clips.read_turns(write("s.txt", "0:00 Host: Hi there.\n0:20 Guest: This is amazing.\n1:02:03 Host: Bye.\n"))
    check("speaker turns read, hours too", [x[0] for x in turns] == [0, 20, 3723])
    check("speaker turns name who talks", set(clips.who_from_turns(turns, 10, 40)) == {"Host", "Guest"})
    check("a JSON with no words stops with a message", stops(common.load_words, write("bad.json", {"x": 1})))
    check("a missing transcript stops with a message", stops(common.load_words, os.path.join(d, "none.json")))
    cfg = write("cfg.json", {"me": "Host", "colour": "red"})
    check("a config with a typo stops", stops(common.load_config, cfg))

    # captions
    ws = common.load_words(os.path.join(d, "w.json"))
    base = os.path.join(d, "clip")
    clips.caption_files(ws, 0, 2, "Hook {x}\nline two", dict(common.DEFAULTS), base)
    ass = open(base + ".ass", encoding="utf-8").read()
    srt = open(base + ".srt", encoding="utf-8").read()
    check("one caption per word", ass.count("Style: Word") == 1 and ass.count(",Word,,") == 3)
    check("captions drop end punctuation", ",Word,,0,0,0,,$26,000\n" in ass)
    check("hook card is written, braces and line breaks made safe", ",Hook,,0,0,0,,Hook (x)\\Nline two" in ass)
    check("srt for your editor is written", srt.startswith("1\n00:00:00,000 --> "))

# ---------- small helpers ----------

check("times read as m:ss and h:mm:ss", common.secs("3:02.5") == 182.5 and common.secs("1:00:00") == 3600)
check("a bad time stops", stops(common.secs, "3:x") and stops(common.secs, "-5"))
check("colours become caption colours", common.colour("#FF8000") == "&H000080FF")
check("a bad colour stops", stops(common.colour, "orange"))
check("a word never sits on top of the next", common.word_end(1.0, 1.3, 1.01) == 1.12)
check("a word never hangs through a silence", common.word_end(1.0, 1.3, 9.0) == 2.1)
check("hidden names catch 's and commas", common.hidden("Guest's,", common.hide_set(["Guest Person"]))
      and common.hidden("Person.", common.hide_set(["Guest Person"])) and not common.hidden("guesthouse", {"guest"}))
with tempfile.TemporaryDirectory() as d:
    src = os.path.join(d, "call.mp4")
    open(src, "w").close()
    check("the recording is never the output", stops(common.keep_source, src, os.path.join(d, ".", "call.mp4")))

# ---------- reveal ----------

with tempfile.TemporaryDirectory() as d:
    cfg = {"hook": "First look", "cuts": [{"at": 100.0, "len": 1.0}, {"at": 50.0, "len": 2.0}], "hide_words": ["Guest"]}
    words = [{"w": "Oh", "s": 50.2, "e": 50.4}, {"w": "nuts.", "s": 100.3, "e": 100.6},
             {"w": "Guest", "s": 50.5, "e": 50.7}, {"w": "never", "s": 70.0, "e": 70.2}]
    path = os.path.join(d, "r.ass")
    reveal.captions(cfg, words, path, 960)
    lines = [ln for ln in open(path, encoding="utf-8").read().splitlines() if ln.startswith("Dialogue: 0")]
    check("reveal: words land where their cut plays, hidden names left out",
          [ln.rsplit(",", 1)[1] for ln in lines] == ["nuts", "Oh"]
          and lines[0].split(",")[1] == "0:00:00.30" and lines[1].split(",")[1] == "0:00:01.20")
    ex = reveal.EXAMPLE
    check("reveal: example config's top and cuts add up",
          abs(sum(c["len"] for c in ex["cuts"]) - sum(t["len"] for t in ex["top"])) < 0.02)

# ---------- duo: layout ----------

y1, y2, h1, h2, x, gap = duo.layout([0, 0, 288, 166], [0, 0, 288, 166], 780)
check("duo: both cards 780 wide, centred", x == 150 and h1 == h2 == 450)
check("duo: equal space above, between and below", abs(y1 - gap) < 1 and abs(y2 - y1 - h1 - gap) < 1
      and abs(1920 - y2 - h2 - gap) < 1.5)
cfg = {"layout": "single", "you": [0, 0, 400, 300], "other": [500, 0, 400, 300]}
places, _, _ = duo.slots(cfg, {"at": 0, "len": 1, "show": "you"})
check("duo single: one full-width card, the one the cut shows", len(places) == 1 and places[0][0] == cfg["you"]
      and places[0][2] == 810 and not places[0][3])
places, _, _ = duo.slots(cfg, {"at": 0, "len": 1})
check("duo single: the other person by default, blurred", places[0][0] == cfg["other"] and places[0][3])
wide = [100, 50, 800, 450]
crop = duo.fit_aspect(wide, 0.75)
check("duo single: a wide tile is cropped inside itself, never past it",
      crop[0] >= 100 and crop[0] + crop[2] <= 900 and crop[1] == 50 and crop[3] == 450)
check("duo: a box that cuts into the other box is caught",
      duo.overlap_part([0, 0, 500, 300], [400, 0, 500, 300]) and not duo.overlap_part([450, 10, 100, 80], [400, 0, 500, 300]))
check("duo: video_at takes the picture from elsewhere",
      duo.video_start({"at": 10, "video_at": "6:00"}) == 360 and duo.video_start({"at": 10}) == 10)

# ---------- duo: the blur fails closed ----------

plan = duo.fill({0: [(10, 10, 20, 20)], 5: [(12, 10, 20, 20)]}, 12, near=2)
check("a short miss keeps the face covered", all(p != "all" and p for p in plan[:8]))
check("overlapping boxes blur once", duo.merge([(0, 0, 10, 10), (5, 5, 10, 10)]) == [(0, 0, 15, 15)])
check("a long miss blurs the whole tile", duo.fill({0: [(1, 1, 5, 5)]}, 100, near=2)[60] == "all")
check("no face at all blurs the whole tile", duo.fill({}, 5) == ["all"] * 5)
face = (100, 100, 40, 40)
poster = (400, 50, 30, 30)
found = {i: [face, poster] for i in range(60)}
found.update({i: [poster] for i in range(60, 120)})
plan = duo.fill(found, 120)
check("a face lost while another face stays in view still blurs the whole tile",
      plan[100] == "all" and plan[30] != "all")
found = {i: [face] for i in range(0, 30)}
found.update({i: [(300, 100, 40, 40)] for i in range(50, 120)})
plan = duo.fill(found, 120)
check("a face that comes back elsewhere is covered again once seen", plan[40] == "all" and plan[100] != "all")
found = {i: [face] for i in range(0, 50)}
found.update({i: [face] for i in range(58, 100)})
plan = duo.fill(found, 100)
gap_boxes = plan[54]
check("a short gap is covered by the area around both sides",
      gap_boxes != "all" and any(x <= 100 and y <= 100 and x + w >= 140 and y + h >= 140 for x, y, w, h in gap_boxes))
check("a face missing at the start blurs the start", duo.fill({i: [face] for i in range(40, 100)}, 100)[10] == "all")
gx0, gy0, gx1, gy1 = duo.grow((0, 0, 40, 40))
check("a head at the tile's edge keeps its full oval (box runs past the edge)", gx0 < 0 and gy0 < 0)

try:
    import numpy as np
    img = np.zeros((200, 200, 3), np.uint8)
    img[::2, ::2] = 255
    before = img.copy()
    duo.blur_region(img, -40, -40, 80, 80)
    check("blur covers the corner of a head that runs off the tile", not np.array_equal(img[:8, :8], before[:8, :8]))
    check("blur leaves the rest alone", np.array_equal(img[150:, 150:], before[150:, 150:]))
except ImportError:
    print("skip  blur pixels (numpy and OpenCV not installed)")

with tempfile.TemporaryDirectory() as d:
    cfg = {"hook": "Hook", "title": "My title", "hide_words": ["Guest"], "mute": [[52.0, 0.5]],
           "cuts": [{"at": 50.0, "len": 3.0}]}
    words = [{"w": "Guest,", "s": 50.2, "e": 50.4}, {"w": "Guest's", "s": 50.5, "e": 50.7},
             {"w": "secret", "s": 52.1, "e": 52.3}, {"w": "great", "s": 52.6, "e": 52.8}]
    path = os.path.join(d, "d.ass")
    shown, _ = duo.captions(cfg, words, path, 1200, 700)
    check("duo: hidden names and muted words never captioned", shown == ["great"])
    check("duo: the title stays the whole clip", "Dialogue: 2,0:00:00.00,0:00:03.00,Title" in open(path).read())
    check("duo: hidden names still heard are listed to mute", duo.said_aloud(cfg, words) == [[50.12, 0.36], [50.42, 0.36]])
    a = ";".join(duo.audio_filter(cfg, 1))
    check("duo: the mute lands inside the cut", "between(t,2.000,2.500)" in a)

# ---------- review fixes ----------

# speaker view: you fill the frame, their thumbnail sits inside your tile
you_box, thumb = [0, 0, 1920, 1080], [1400, 720, 480, 320]
cfg = {"layout": "single", "you": you_box, "other": thumb}
places, _, _ = duo.slots(cfg, {"at": 0, "len": 1, "show": "you"})
check("speaker view: a cut showing you still blurs their thumbnail inside your tile",
      duo.shows_them(places, thumb))
check("speaker view: the boxes are allowed (one wholly inside the other)", not duo.overlap_part(you_box, thumb))
inset = [1500, 800, 300, 200]
cfg = {"layout": "single", "you": inset, "other": [0, 0, 1920, 1080]}
places, _, _ = duo.slots(cfg, {"at": 0, "len": 1, "show": "you"})
check("your own inset inside their tile is just you", not duo.shows_them(places, cfg["other"]))
places, _, _ = duo.slots({"layout": "single", "you": [0, 0, 900, 500], "other": [1000, 0, 900, 500]},
                         {"at": 0, "len": 1, "show": "you"})
check("side by side, a cut showing you blurs nothing", not duo.shows_them(places, [1000, 0, 900, 500]))
try:
    import numpy as np
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[720:, 1400:][::2, ::2] = 255
    before = frame.copy()
    duo.blur_frame(frame, [], thumb, "all", True)
    check("speaker view: the thumbnail is blurred in the frame, the rest untouched",
          not np.array_equal(frame[720:, 1400:], before[720:, 1400:]) and np.array_equal(frame[:700], before[:700]))
except ImportError:
    print("skip  speaker view pixels (numpy and OpenCV not installed)")

with tempfile.TemporaryDirectory() as d:
    ws = fake_words([(0, "Guest Person said Example Co saved us hours.")])
    base = os.path.join(d, "n")
    clips.caption_files(ws, 0, 5, "", dict(common.DEFAULTS), base, hide=common.hide_set(["Guest Person", "Example Co"]))
    both = open(base + ".ass", encoding="utf-8").read() + open(base + ".srt", encoding="utf-8").read()
    check("cut: never_names stay out of the .ass and .srt", "Guest" not in both and "Example" not in both
          and "saved" in both)
words = fake_words([(0, "We built the form last week."), (4, "Then the client said it saved hours.")])
check("--at on a sentence start may use the first line", clips.starts_sentence(words, 4.0))
check("--at from mid-sentence gets no automatic hook", not clips.starts_sentence(words, 5.0))
check("--at at the very start is a sentence start", clips.starts_sentence(words, 0.0))

print()
if failures:
    print(f"{len(failures)} failed")
    sys.exit(1)
print("all passed")
