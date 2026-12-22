#!/usr/bin/env python3
"""
duo.py - a two-person call clip with the other person blurred.

  layout   "single" (the default): one 4:3 card, full width, a little below the
           middle, with a title held above it. Each cut's "show" picks whose tile
           is on screen, "other" or "you".
           "stack": two cards, both 780 wide, with the same space above, between
           and below them. You on top, the other person below.
  blur     the other person's face, looked for on every frame, their name label,
           and any box you list (a window title, a chat, a shared screen).
           If the face is lost, the whole tile is blurred.
  sound    the cuts in play order. Names can be muted.
  text     a title, or a boxed hook for the first 4 seconds, and one-word
           captions. Names you list are never captioned.

  python3 duo.py --example > duo.json    a config to start from
  python3 duo.py duo.json                build it, plus a check sheet

LOOK at <out>-check.jpg, then watch the whole clip, before you call the blur done.
A blur hides a face. It does not change a voice.

Times are seconds in the recording (3:17 works too). Boxes are pixels in the
recording, [x, y, w, h]. Grab one frame and read them off it:
  ffmpeg -ss 200 -i call.mp4 -frames:v 1 frame.png

MIT, copyright (c) 2026 snoozey.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import (  # noqa: E402
    ASS_EVENTS, ASS_HEAD, CAP_S, ass_text, ass_time, bare, beside, burn, clock, cli, colour, hidden,
    hide_set, keep_source, load_words, need, need_video, read_json, secs, word_end, yunet)

W, H, FPS = 1080, 1920, 30
NEAR = 6        # a frame uses every box found within this many frames of it
LONGEST = 15    # a face lost for longer than this (half a second) blurs the whole tile

EXAMPLE = {
    "source": "call.mp4",
    "transcript": "call-clips/transcript.json",
    "out": "why-it-worked.mp4",
    "layout": "single",
    "title": "What one form\\Nchanged for them",
    "subtitle": "",
    "hook": "",
    "hook_secs": 4.0,
    "_cuts": "play order, the strongest line first: start, length in seconds, volume, whose tile",
    "cuts": [
        {"at": "13:36", "len": 9.0, "gain": 1.0, "show": "other"},
        {"at": "13:20", "len": 5.5, "gain": 1.0, "show": "you"},
    ],
    "_boxes": "pixels in the recording: [x, y, w, h]. A cut can have its own you, other and blur. "
              "In speaker view, other can be the thumbnail inside you: it is blurred in every cut",
    "you": [40, 287, 900, 506],
    "other": [980, 287, 900, 506],
    "name_label": True,
    "blur_whole_tile": False,
    "blur": [],
    "hide_words": ["Firstname", "Lastname"],
    "_mute": "silence a name said aloud: [start, length in seconds]",
    "mute": [],
    "background": "#0B0B0B",
    "font": "Arial",
    "fonts_dir": None,
}
KNOWN = set(EXAMPLE) | {
    "card_width", "card_cy", "aspect", "radius", "upscale", "caption_font", "caption_size", "title_font",
    "title_size", "subtitle_font", "subtitle_size", "hook_size", "hook_y", "caption_color", "outline_color",
    "hook_color", "hook_box"}
CUT_KEYS = {"at", "len", "gain", "show", "you", "other", "blur", "video_at"}


# ---------- layout ----------

def fit_aspect(box, aspect):
    """The biggest crop of this shape inside the tile, centred. It never reaches outside
    the tile: what's outside isn't checked for faces."""
    x, y, w, h = box
    if h / w < aspect:
        nw = int(h / aspect) // 2 * 2
        return [x + (w - nw) // 2, y, nw, h]
    return [x, y, w, int(w * aspect) // 2 * 2]


def slots(cfg, cut):
    """Where each card goes for one cut: [(box, y, h, is_other)], the caption line's y and
    the top card's y."""
    you, other = cut.get("you", cfg.get("you")), cut.get("other", cfg["other"])
    if cfg.get("layout", "single") == "single":
        cw = cfg.get("card_width", W)
        show_other = cut.get("show", "other") != "you"
        # every card the same shape, so the title never jumps
        box = fit_aspect(other if show_other else you, cfg.get("aspect", 0.75))
        h = round(cw * box[3] / box[2] / 2) * 2
        y = round(min(H - h, max(0, cfg.get("card_cy", 1104) - h / 2)))
        return [(box, y, h, show_other)], y + h - 45, y
    y1, y2, h1, h2, _, gap = layout(you, other, cfg.get("card_width", 780))
    return [(you, y1, h1, False), (other, y2, h2, True)], y1 + h1 + gap / 2 + 42, y1


def layout(you_box, other_box, card_w=780):
    """Card sizes and places: both card_w wide, equal space above, between and below.
    Returns (your y, their y, your h, their h, x, gap)."""
    h1 = round(card_w * you_box[3] / you_box[2] / 2) * 2
    h2 = round(card_w * other_box[3] / other_box[2] / 2) * 2
    gap = (H - h1 - h2) / 3
    if gap < 40:
        sys.exit(f"The cards are too tall to fit ({h1} + {h2}). Use a smaller card_width or wider boxes.")
    return round(gap), round(2 * gap + h1), h1, h2, (W - card_w) // 2, gap


def video_start(cut):
    """Where a cut's picture comes from. "video_at" takes it from another moment of the same
    recording, for a stretch where the picture was lost. The sound always comes from "at"."""
    return secs(cut.get("video_at", cut["at"]))


# ---------- faces ----------

def grow(box):
    """A face box (brows to chin) grown to the whole head and hair. It may run past the tile."""
    x, y, bw, bh = box
    return x - 0.5 * bw, y - 0.75 * bh, x + 1.5 * bw, y + 1.4 * bh


def merge(boxes):
    """Boxes that overlap become one box around them all: one blur per face."""
    out = []
    for x, y, w, h in boxes:
        for k, (a, b, c, d) in enumerate(out):
            if x < a + c and a < x + w and y < b + d and b < y + h:
                nx, ny = min(x, a), min(y, b)
                out[k] = (nx, ny, max(x + w, a + c) - nx, max(y + h, b + d) - ny)
                break
        else:
            out.append((x, y, w, h))
    return out if len(out) == len(boxes) else merge(out)


def tracks(found):
    """Follow each face through the cut: [{frame: box}]. A face that comes back after a gap
    is taken as the same person when its size fits, wherever it comes back."""
    out = []

    def far(box, t):
        a = t[max(t)]
        return (((box[0] + box[2] / 2) - (a[0] + a[2] / 2)) ** 2
                + ((box[1] + box[3] / 2) - (a[1] + a[3] / 2)) ** 2) ** 0.5

    for i in sorted(found):
        spare = list(found[i])
        for reach in ("near", "back"):
            for t in out:
                if i in t or not spare:
                    continue
                gap = i - max(t)
                size = t[max(t)][3]
                box = min(spare, key=lambda b: far(b, t))
                if reach == "near":
                    ok = far(box, t) < size * (0.6 + 0.1 * min(gap, LONGEST))
                else:
                    ok = gap > NEAR and 0.6 < box[3] / size < 1.6
                if ok:
                    t[i] = box
                    spare.remove(box)
        out += [{i: b} for b in spare]
    return out


def fill(found, n, near=NEAR, longest=LONGEST):
    """Which boxes to blur on each of n frames, from the frames where faces were found.

    A frame uses every box found within `near` frames of it, so a face that moves or
    flickers stays covered. A longer miss uses the area between the boxes on both sides,
    grown. A miss of more than `longest` frames blurs the whole tile ("all"), even when
    another face is still in view. So does a cut with no face at all."""
    out = [[b for k in range(i - near, i + near + 1) for b in found.get(k, [])] for i in range(n)]
    lost = set()
    for t in tracks(found):
        if len(t) < min(15, max(2, n * 0.1)):
            continue            # a passing blip: blurred where seen, not waited for
        keys = sorted(t)
        for a, b in zip([None, *keys], [*keys, None]):
            first, last = (0 if a is None else a + 1), (n if b is None else b)
            gap = range(first, last)
            if len(gap) <= near:
                continue
            if len(gap) > longest:
                # the frames right beside a sighting are covered by its box
                lost.update(i for i in gap if (a is None or i - a > near) and (b is None or b - i > near))
                continue
            ends = [t[k] for k in (a, b) if k is not None]
            x0, y0 = min(e[0] for e in ends), min(e[1] for e in ends)
            x1, y1 = max(e[0] + e[2] for e in ends), max(e[1] + e[3] for e in ends)
            bw, bh = x1 - x0, y1 - y0
            for i in gap:
                out[i].append((x0 - bw * 0.25, y0 - bh * 0.25, bw * 1.5, bh * 1.5))
    return ["all" if i in lost or not boxes else merge(boxes) for i, boxes in enumerate(out)]


def find_faces(src, cut, box, det_w=640):
    """Faces in the other person's tile on every frame of a cut, in tile pixels."""
    import cv2
    import numpy as np
    x, y, w, h = box
    dh = round(det_w * h / w / 2) * 2
    net = yunet(cv2, det_w, dh, 0.55)       # low on purpose: a false face only adds blur
    if net is None:
        sys.exit("Face tracking isn't available. It needs OpenCV 4 and one 230 KB download:\n"
                 "  python3 -m pip install 'opencv-python-headless<5'\n"
                 "  Or set \"blur_whole_tile\": true, which needs no face tracking.")
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{video_start(cut):.3f}", "-t", f"{cut['len']:.4f}",
                             "-i", src, "-vf", f"fps={FPS},crop={w}:{h}:{x}:{y},scale={det_w}:{dh}",
                             "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    found, i, size, k = {}, 0, det_w * dh * 3, w / det_w
    while True:
        raw = proc.stdout.read(size)
        if len(raw) < size:
            break
        _, faces = net.detect(np.frombuffer(raw, dtype=np.uint8).reshape(dh, det_w, 3))
        if faces is not None and len(faces):
            found[i] = [tuple(float(v) * k for v in f[:4]) for f in faces]
        i += 1
    proc.wait()
    return found, i


def blur_region(img, x0, y0, x1, y1, oval=True):
    """Mosaic, then blur. Oval for faces, square for text and whole tiles. The blocks grow
    with the area, so a face is never more than about seven blocks wide."""
    import cv2
    import numpy as np
    ih, iw = img.shape[:2]
    a, b, c, d = max(0, int(x0)), max(0, int(y0)), min(iw, int(x1)), min(ih, int(y1))
    rw, rh = c - a, d - b
    if rw < 2 or rh < 2:
        return
    cell = max(18, int(min(x1 - x0, y1 - y0) / 14))
    roi = img[b:d, a:c]
    small = cv2.resize(roi, (max(2, rw // cell), max(2, rh // cell)), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), 1.2)
    mos = cv2.resize(small, (rw, rh), interpolation=cv2.INTER_CUBIC)
    if not oval:
        roi[:] = mos
        return
    # the oval keeps its full size when the head runs past the edge of the tile
    mask = np.zeros((rh, rw), np.uint8)
    cv2.ellipse(mask, (int((x0 + x1) / 2 - a), int((y0 + y1) / 2 - b)),
                (int((x1 - x0) / 2), int((y1 - y0) / 2)), 0, 0, 360, 255, -1)
    m = cv2.resize(mask, (max(2, rw // 8), max(2, rh // 8)), interpolation=cv2.INTER_AREA)
    mask = cv2.resize(cv2.GaussianBlur(m, (0, 0), 1.5), (rw, rh)).astype(np.float32)[..., None] / 255
    mask = np.clip(mask * 1.6, 0, 1)     # solid in the middle, soft only at the edge
    roi[:] = (mos * mask + roi * (1 - mask)).astype(np.uint8)


# ---------- frames ----------

def rounded(w, h, r):
    import cv2
    import numpy as np
    m = np.zeros((h, w), np.uint8)
    cv2.rectangle(m, (r, 0), (w - r, h), 255, -1)
    cv2.rectangle(m, (0, r), (w, h - r), 255, -1)
    for cx, cy in ((r, r), (w - r - 1, r), (r, h - r - 1), (w - r - 1, h - r - 1)):
        cv2.circle(m, (cx, cy), r, 255, -1)
    return m.astype(bool)


def upscale_dir(folder, scale):
    """Real-ESRGAN's fast video model (realesr-animevideov3) on a folder of frames."""
    import reveal
    out = folder + "-big"
    os.makedirs(out)
    subprocess.run([reveal.esrgan(), "-i", folder, "-o", out, "-n", "realesr-animevideov3", "-s", str(scale),
                    "-m", os.path.join(reveal.ESRGAN_DIR, "models"), "-j", "2:2:2"],
                   check=True, capture_output=True)
    if len(os.listdir(out)) != len(os.listdir(folder)):
        sys.exit("Sharpening stopped early. Run it again, or set \"upscale\": false.")
    return out


def blur_frame(frame, boxes, tile_box, plan, label):
    """Everything that has to be hidden in one frame, before anything else touches it."""
    for x, y, w, h in boxes:
        blur_region(frame, x, y, x + w, y + h, oval=False)
    if plan is None:
        return
    x, y, w, h = tile_box
    tile = frame[y:y + h, x:x + w]
    if plan == "all":
        blur_region(tile, 0, 0, w, h, oval=False)
    else:
        for b in plan:
            blur_region(tile, *grow(b))
    if label:       # call apps print the name at the tile's bottom left
        blur_region(tile, 0, int(h * 0.84), int(w * 0.5), h, oval=False)


def sheet_frames(n, plan):
    """Which frames of a cut go on the check sheet: the ends, one every two seconds, and
    the first frames where the face was lost."""
    at = {min(n - 1, 6), max(0, n - 7)} | set(range(FPS, n, max(2 * FPS, n // 8)))
    if plan:
        at |= {i for i in range(1, n) if plan[i] == "all" != plan[i - 1]}
        at |= {max(0, i - 1) for i in list(at) if plan[i] == "all"}
    return sorted(at)[:20]


def render_cut(src, size, cut, cfg, proc, work):
    """Write one cut's frames to the encoder. Returns [(seconds, image)] for the check sheet."""
    import cv2
    import numpy as np
    sw, sh = size
    places, _, _ = slots(cfg, cut)
    other = cut.get("other", cfg["other"])
    want = round(cut["len"] * FPS)
    plan = None
    if shows_them(places, other):
        if cfg.get("blur_whole_tile"):
            plan = ["all"] * want
            print(f"  cut at {clock(cut['at'])}: whole tile blurred, as you set")
        else:
            found, n = find_faces(src, cut, other)
            # a frame nobody looked at is blurred whole
            plan = (fill(found, n) + ["all"] * want)[:want]
            print(f"  cut at {clock(cut['at'])}: face found on {len(found)} of {n} frames, "
                  f"whole tile blurred on {plan.count('all')}")
    cw = cfg.get("card_width", W if cfg.get("layout", "single") == "single" else 780)
    r = cfg.get("radius", 22)
    masks = [rounded(cw, h, r) if cw < W else np.ones((h, cw), bool) for _, _, h, _ in places]
    rgb = colour(cfg.get("background", "#0B0B0B"))[4:]
    canvas0 = np.zeros((H, W, 3), np.uint8)
    canvas0[:] = [int(rgb[i:i + 2], 16) for i in (0, 2, 4)]
    x = (W - cw) // 2
    marks, shots = set(sheet_frames(want, plan)), []

    def put(i, crops):
        canvas = canvas0.copy()
        for (_, y, h, _), mask, img in zip(places, masks, crops):
            inter = cv2.INTER_AREA if img.shape[1] > cw else cv2.INTER_LANCZOS4
            np.copyto(canvas[y:y + h, x:x + cw], cv2.resize(img, (cw, h), interpolation=inter), where=mask[..., None])
        proc.stdin.write(canvas.tobytes())
        if i in marks:
            shots.append((cut["at"] + i / FPS, cv2.resize(canvas, (270, 480), interpolation=cv2.INTER_AREA)))
        return canvas

    # small tiles shown big can go through the sharpener; that needs the frames on disk
    ratios = [cw / box[2] for box, *_ in places]
    big = cfg.get("upscale", False) and max(ratios) > 1.5
    dirs = [os.path.join(work, f"tile{k}") for k in range(len(places))]
    if big:
        for d in dirs:
            shutil.rmtree(d, ignore_errors=True)
            shutil.rmtree(d + "-big", ignore_errors=True)
            os.makedirs(d)
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{video_start(cut):.3f}", "-t", f"{cut['len']:.4f}",
                            "-i", src, "-vf", f"fps={FPS}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    got, last = 0, None
    for i in range(want):
        raw = dec.stdout.read(sw * sh * 3)
        if len(raw) < sw * sh * 3:
            break
        frame = np.frombuffer(raw, dtype=np.uint8).reshape(sh, sw, 3).copy()
        blur_frame(frame, cut.get("blur", []) + cfg.get("blur", []), other, plan[i] if plan else None,
                   cfg.get("name_label", True))
        crops = [frame[by:by + bh, bx:bx + bw] for (bx, by, bw, bh), *_ in places]
        if big:
            for d, c in zip(dirs, crops):
                cv2.imwrite(os.path.join(d, f"{i:05d}.png"), c, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        else:
            last = put(i, crops)
        got += 1
    dec.stdout.close()
    dec.wait()
    if not got:
        sys.exit(f"No picture at {clock(cut['at'])}. Is the time inside the recording?")
    if big:
        srcs = [upscale_dir(d, 2 if q <= 2 else 3 if q <= 3 else 4) if q > 1.5 else d
                for d, q in zip(dirs, ratios)]
        for i in range(got):
            last = put(i, [cv2.imread(os.path.join(s, f"{i:05d}.png")) for s in srcs])
    for _ in range(want - got):         # the recording can end a frame or two early
        proc.stdin.write(last.tobytes())
    return shots


# ---------- text ----------

def play_order(cfg, words):
    """[(seconds in the clip, end, word)] for every word a cut plays."""
    lines, t0 = [], 0.0
    for c in cfg["cuts"]:
        for w in words:
            if c["at"] - 0.05 <= w["s"] < c["at"] + c["len"] - 0.05:
                lines.append((max(0.0, t0 + w["s"] - c["at"]), t0 + min(w["e"] - c["at"], c["len"]), w))
        t0 += c["len"]
    return sorted(lines, key=lambda x: x[0]), t0


def captions(cfg, words, path, base_y, card_top=600):
    """One word at a time, its bottom at base_y. Hidden and muted words never show. A "title"
    stays above the top card for the whole clip; a "hook" is a boxed card for the first seconds."""
    hide = hide_set(cfg.get("hide_words", []))
    mutes = [(secs(a), secs(a) + float(d)) for a, d in cfg.get("mute", [])]
    spoken, total = play_order(cfg, words)
    lines = [(t, e, bare(w["w"]).strip("?!")) for t, e, w in spoken
             if bare(w["w"]) and not hidden(w["w"], hide) and not any(a - 0.05 <= w["s"] < b for a, b in mutes)]
    font = cfg.get("font") or "Arial"
    text, edge = colour(cfg.get("caption_color", "#FFFFFF")), colour(cfg.get("outline_color", "#000000"))
    hook_text, box = colour(cfg.get("hook_color", "#FFFFFF")), colour(cfg.get("hook_box", "#141414"))
    single = cfg.get("layout", "single") == "single"
    used = [font]
    if single:      # quiet words in the tile, a heavy slanted title above it
        wf, tf = cfg.get("caption_font", "Georgia"), cfg.get("title_font", font)
        word = f"{wf},{cfg.get('caption_size', 120)},{text},{text},{edge},&H78000000,0,0,0,0,100,100,0,0,1,1.5,3"
        slant = 0 if tf.endswith("Italic") else -1
        title = f"{tf},{cfg.get('title_size', 100)},{text},{text},{edge},{edge},{slant},{slant},0,0,100,100,0,0,1,0,0"
        title_v = H - card_top + 40 + (cfg.get("subtitle_size", 60) + 12 if cfg.get("subtitle") else 0)
        used += [wf, tf]
    else:
        word = f"{font},96,{text},{text},{edge},&H64000000,-1,0,0,0,100,100,0,0,1,5,2"
        title = f"{font},{cfg.get('title_size', 76)},{text},{text},{edge},{edge},-1,0,0,0,100,100,0,0,1,0,0"
        title_v = H - card_top + 44
    sf = cfg.get("subtitle_font", font)
    used.append(sf)
    out = ASS_HEAD + [
        f"Style: Word,{word},2,60,60,{round(H - base_y)},1",
        f"Style: Hook,{font},{cfg.get('hook_size', 104)},{hook_text},{hook_text},{box},{box},-1,0,0,0,"
        f"100,100,0,0,3,28,0,8,60,60,{cfg.get('hook_y', 150)},1",
        f"Style: Title,{title},2,70,70,{round(title_v)},1",
        f"Style: Sub,{sf},{cfg.get('subtitle_size', 60)},{text},{text},{edge},{edge},0,0,0,0,"
        f"100,100,0,0,1,0,0,2,70,70,{round(H - card_top + 40)},1",
    ] + ASS_EVENTS
    for key, style, layer, until in (("title", "Title", 2, total), ("subtitle", "Sub", 2, total),
                                     ("hook", "Hook", 1, min(total, cfg.get("hook_secs", 4.0)))):
        if cfg.get(key):
            out.append(f"Dialogue: {layer},{ass_time(0)},{ass_time(until)},{style},,0,0,0,,{ass_text(cfg[key])}")
    for k, (t, e, w) in enumerate(lines):
        end = word_end(t, e, lines[k + 1][0] if k + 1 < len(lines) else None, total)
        if single and w != "I" and not w.startswith(("I'", "I’")):
            w = w.lower()
        out.append(f"Dialogue: 0,{ass_time(t)},{ass_time(end)},Word,,0,0,0,,{w}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
    return [w for _, _, w in lines], used


def said_aloud(cfg, words):
    """Hidden names that are still heard: [[start, length]] to put in "mute"."""
    hide = hide_set(cfg.get("hide_words", []))
    mutes = [(secs(a), secs(a) + float(d)) for a, d in cfg.get("mute", [])]
    return [[round(max(0, w["s"] - 0.08), 2), round(w["e"] - w["s"] + 0.16, 2)] for _, _, w in play_order(cfg, words)[0]
            if hidden(w["w"], hide) and not any(a <= w["s"] + 0.05 and w["e"] - 0.05 <= b for a, b in mutes)]


def audio_filter(cfg, first_input):
    """Each cut's sound at its volume, muted where a name is said, joined, levelled."""
    f, labels = [], []
    for k, c in enumerate(cfg["cuts"]):
        chain = (f"[{first_input + k}:a]atrim=duration={c['len']:.4f},asetpts=PTS-STARTPTS,"
                 f"aformat=sample_rates=48000:channel_layouts=stereo,volume={float(c.get('gain', 1.0))}")
        for a, d in cfg.get("mute", []):
            a = secs(a) - c["at"]
            if -float(d) < a < c["len"]:
                chain += f",volume=0:enable='between(t,{max(0, a):.3f},{a + float(d):.3f})'"
        f.append(chain + f"[a{k}]")
        labels.append(f"[a{k}]")
    f.append("".join(labels) + f"concat=n={len(labels)}:v=0:a=1,"
             "loudnorm=I=-15:TP=-1.5:LRA=11,aformat=sample_rates=48000:channel_layouts=stereo[aud]")
    return f


# ---------- build ----------

def whole_box(name, box, sw, sh):
    """A box has to be four whole numbers inside the picture."""
    if not isinstance(box, list) or len(box) != 4 or not all(isinstance(v, (int, float)) for v in box):
        sys.exit(f"\"{name}\" has to be [x, y, w, h] in pixels.")
    x, y, w, h = (int(v) for v in box)
    if x < 0 or y < 0 or w < 16 or h < 16 or x + w > sw or y + h > sh:
        sys.exit(f"\"{name}\" {box} doesn't fit in the picture, which is {sw} x {sh}.")
    return [x, y, w // 2 * 2, h // 2 * 2]


def inside(a, b):
    """Is box a wholly inside box b?"""
    return a[0] >= b[0] and a[1] >= b[1] and a[0] + a[2] <= b[0] + b[2] and a[1] + a[3] <= b[1] + b[3]


def shows_them(places, other):
    """Is any part of the other person's tile on screen in this cut? Their own card, or
    their thumbnail inside your tile (speaker view). Your inset inside their tile is you."""
    for box, _, _, is_other in places:
        if is_other:
            return True
        w = min(box[0] + box[2], other[0] + other[2]) - max(box[0], other[0])
        h = min(box[1] + box[3], other[1] + other[3]) - max(box[1], other[1])
        if w > 0 and h > 0 and not inside(box, other):
            return True
    return False


def overlap_part(a, b):
    """Do two boxes overlap without one sitting inside the other?"""
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return w > 0 and h > 0 and w * h < 0.98 * min(a[2] * a[3], b[2] * b[3])


def check_config(cfg, info):
    """Stop on anything that could put the wrong thing on screen."""
    unknown = sorted(k for k in cfg if k not in KNOWN and not k.startswith("_"))
    if unknown:
        sys.exit(f"Unknown setting {', '.join(unknown)}. Run duo.py --example for the names.")
    if cfg.get("layout", "single") not in ("single", "stack"):
        sys.exit("\"layout\" is \"single\" or \"stack\".")
    if not cfg.get("cuts"):
        sys.exit("\"cuts\" is empty. Give at least one: {\"at\": \"3:17\", \"len\": 9}.")
    sw, sh = info["w"], info["h"]
    stack = cfg.get("layout", "single") == "stack"
    for holder in (cfg, *cfg["cuts"]):
        for key in ("you", "other"):
            if key in holder:
                holder[key] = whole_box(key, holder[key], sw, sh)
        for b in holder.get("blur", []):
            if not isinstance(b, list) or len(b) != 4 or b[2] <= 0 or b[3] <= 0:
                sys.exit("Each \"blur\" box is [x, y, w, h] in pixels.")
    if "other" not in cfg:
        sys.exit("\"other\" is missing: the box of the person to blur.")
    for c in cfg["cuts"]:
        odd = sorted(k for k in c if k not in CUT_KEYS and not k.startswith("_"))
        if odd or "at" not in c or "len" not in c:
            sys.exit(f"Check this cut: {json.dumps(c)}. It needs at and len" + (f"; {odd[0]} isn't known." if odd else "."))
        c["at"], c["len"] = secs(c["at"]), float(c["len"])
        if c.get("show", "other") not in ("you", "other"):
            sys.exit("\"show\" is \"you\" or \"other\".")
        if c["len"] < 0.2:
            sys.exit(f"The cut at {clock(c['at'])} is too short.")
        for start in (c["at"], video_start(c)):
            if start + c["len"] > info["seconds"] + 0.1:
                sys.exit(f"The cut at {clock(start)} runs past the end of the recording ({clock(info['seconds'])}).")
        shows_you = stack or c.get("show", "other") == "you"
        you = c.get("you", cfg.get("you"))
        if shows_you and you is None:
            sys.exit("\"you\" is missing: the box of your own tile.")
        if shows_you and overlap_part(you, c.get("other", cfg["other"])):
            sys.exit("Your box cuts into the other person's box, so they could show unblurred. Read the boxes again.")
        if "video_at" in c and shows_you:
            sys.exit("\"video_at\" is only for a cut that shows the other person's blurred tile alone.")
    total = sum(c["len"] for c in cfg["cuts"])
    if total > CAP_S:
        sys.exit(f"{total:.0f} s is over the {CAP_S:.0f} s cap. Shorten the cuts.")
    hide = hide_set(cfg.get("hide_words", []))
    for key in ("title", "subtitle", "hook"):
        for word in (cfg.get(key) or "").replace("\\N", " ").split():
            if hidden(word, hide):
                sys.exit(f"The {key} says \"{word}\", which is on hide_words.")
    return total


def save_sheet(shots, path):
    import cv2
    import numpy as np
    tiles = []
    for t, img in shots:
        img = img.copy()
        for thick, col in ((4, (0, 0, 0)), (1, (255, 255, 255))):
            cv2.putText(img, clock(t), (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, col, thick, cv2.LINE_AA)
        tiles.append(img)
    while len(tiles) % 5:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + 5]) for i in range(0, len(tiles), 5)]
    cv2.imwrite(path, np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 85])


def build(cfg_path):
    cfg = read_json(cfg_path)
    for key in ("source", "transcript", "out"):
        if not cfg.get(key):
            sys.exit(f"\"{key}\" is missing from {cfg_path}.")
    need(captions=True, modules=("numpy", "cv2"))
    src, out = beside(cfg_path, cfg["source"]), beside(cfg_path, cfg["out"])
    if not out.lower().endswith(".mp4"):
        sys.exit("\"out\" has to end in .mp4.")
    info = need_video(src)
    if not info["audio"]:
        sys.exit("This recording has no sound.")
    total = check_config(cfg, info)
    words = load_words(beside(cfg_path, cfg["transcript"]))
    fonts_dir = beside(cfg_path, cfg["fonts_dir"]) if cfg.get("fonts_dir") else None
    stem = out[:-4]
    clean, sheet, ass = stem + "-clean.mp4", stem + "-check.jpg", stem + ".ass"
    keep_source(src, out, clean)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    # words first: a bad colour or setting stops here, not after the long part
    _, base_y, card_top = slots(cfg, cfg["cuts"][0])
    _, used = captions(cfg, words, ass, base_y, card_top)
    shots = []
    with tempfile.TemporaryDirectory() as work:
        video = os.path.join(work, "video.mp4")
        enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
                                "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium",
                                "-crf", "16", "-pix_fmt", "yuv420p", video], stdin=subprocess.PIPE)
        for c in cfg["cuts"]:
            shots += render_cut(src, (info["w"], info["h"]), c, cfg, enc, work)
        enc.stdin.close()
        if enc.wait():
            sys.exit("The video encode failed.")
        inputs = ["-i", video]
        for c in cfg["cuts"]:
            inputs += ["-ss", f"{c['at']:.3f}", "-t", f"{c['len']:.4f}", "-i", src]
        subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(audio_filter(cfg, 1)),
                        "-map", "0:v", "-map", "[aud]", "-map_metadata", "-1", "-map_chapters", "-1",
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                        "-t", f"{total:.3f}", "-movflags", "+faststart", clean], check=True, capture_output=True)
    burn(clean, ass, out, used, fonts_dir, crf=17, preset="medium")
    save_sheet(shots, sheet)
    print(f"{out}  ({total:.1f} s)")
    print(f"{clean}  (blurred, no text, for your editor)")
    print(f"{sheet}  (LOOK at this, then watch the whole clip, before you call the blur done)")
    left = said_aloud(cfg, words)
    if left:
        print(f"  ! a hidden name is still heard. To silence it, set \"mute\": {json.dumps(left + cfg.get('mute', []))}")
    print("  ! the voice is theirs. They still have to OK the clip before you post it.")


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
    elif a[0] == "--example":
        print(json.dumps(EXAMPLE, indent=2))
    elif len(a) == 1:
        build(a[0])
    else:
        sys.exit("One config at a time: duo.py duo.json")


if __name__ == "__main__":
    cli(main)
