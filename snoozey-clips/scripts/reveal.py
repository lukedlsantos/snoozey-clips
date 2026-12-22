#!/usr/bin/env python3
"""
reveal.py - a reaction clip: someone's first look at the thing you made, cut
from the call where you showed it.

  top half     parts of the shared screen
  bottom half  the other person's call tile as a card, a little above the middle
  seam         one-word captions
  0-4 s        a big boxed hook, three short lines
  sound        only their reactions, in the order the cuts list them

  python3 reveal.py --example > reveal.json   a config to start from
  python3 reveal.py reveal.json               build it
  python3 reveal.py reveal.json --frame 6     also save a still at 6 s to check

NOBODY IS BLURRED HERE. The face is the point, so the person has to OK it first.
Use duo.py when they should not be recognised.

Times are seconds in the recording (3:17 works too). Boxes are pixels, [x, y, w, h].
Grab one frame of the shared screen and read them off it:
  ffmpeg -ss 200 -i call.mp4 -frames:v 1 frame.png

MIT, copyright (c) 2026 snoozey.
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import (  # noqa: E402
    ASS_EVENTS, ASS_HEAD, CACHE, CAP_S, MAC, ass_text, ass_time, bare, beside, burn, clock, cli, colour,
    hidden, hide_set, keep_source, load_words, need, need_video, read_json, run, secs, word_end)

HALF = 960      # each half of the 1080 x 1920 frame
ESRGAN_DIR = os.path.join(CACHE, "realesrgan")
ESRGAN_URL = ("https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
              "realesrgan-ncnn-vulkan-20220424-macos.zip")
ESRGAN_SHA = "e0ad05580abfeb25f8d8fb55aaf7bedf552c375b5b4d9bd3c8d59764d2cc333a"

EXAMPLE = {
    "source": "call.mp4",
    "transcript": "call-clips/transcript.json",
    "out": "first-look.mp4",
    "hook": "Her first look\\Nat her new\\Nwebsite",
    "hook_secs": 4.0,
    "hook_y": 150,
    "_cuts": "the sound and their tile, in play order: start, length in seconds, volume",
    "cuts": [
        {"at": "3:25", "len": 1.5, "gain": 1.4},
        {"at": "4:12", "len": 6.5, "gain": 2.0},
    ],
    "_top": "parts of the shared screen. Lengths add up to the cuts. x = left edge of the crop, or \"fit\"",
    "top": [
        {"at": "1:32", "len": 3.0, "x": 359},
        {"at": "6:20", "len": 5.0, "x": "fit"},
    ],
    "_boxes": "pixels in the recording. tile stops above the name label. screen is only used by \"fit\"",
    "screen": [140, 240, 1000, 472],
    "top_crop": {"y": 223, "w": 560, "h": 496},
    "tile": [351, 60, 288, 140],
    "tile_width": 780,
    "tile_lift": 80,
    "background": "#111111",
    "hide_words": [],
    "upscale": False,
    "font": "Arial",
    "fonts_dir": None,
}
KNOWN = set(EXAMPLE) | {"caption_color", "outline_color", "hook_color", "hook_box", "hook_size"}


def esrgan():
    """Real-ESRGAN (ncnn, runs on the Mac's graphics chip). Fetched once, about 45 MB,
    and only when a config sets "upscale": true."""
    exe = os.path.join(ESRGAN_DIR, "realesrgan-ncnn-vulkan")
    if os.path.exists(exe):
        return exe
    if not MAC:
        sys.exit("\"upscale\" only works on a Mac here. Set it to false.")
    print("  fetching Real-ESRGAN once (about 45 MB)")
    with urllib.request.urlopen(ESRGAN_URL, timeout=120) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != ESRGAN_SHA:
        sys.exit("The Real-ESRGAN download didn't match its checksum, so it isn't used.")
    os.makedirs(ESRGAN_DIR, exist_ok=True)
    with tempfile.TemporaryFile() as z:
        z.write(data)
        zipfile.ZipFile(z).extractall(ESRGAN_DIR)
    os.chmod(exe, 0o755)
    return exe


def upscale(src, cut, tile, work, k):
    """The tile's frames, 4x with realesrgan-x4plus. Slow: about 5 s a frame on an M1, so it
    runs in batches of 60, and finished cuts are kept in <out>-work for the next run."""
    x, y, w, h = tile
    raw, out = os.path.join(work, f"in{k}"), os.path.join(work, f"out{k}")
    key = os.path.join(work, f"key{k}.json")
    want = {"source": os.path.abspath(src), "at": cut["at"], "len": cut["len"], "tile": tile}
    if os.path.exists(key) and read_json(key) == want and os.listdir(out):
        return out
    for d in (raw, out):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    run(["ffmpeg", "-v", "error", "-y", "-ss", f"{cut['at']:.3f}", "-t", f"{cut['len']:.4f}",
         "-i", src, "-vf", f"fps=30,crop={w}:{h}:{x}:{y}", "-start_number", "0", os.path.join(raw, "%04d.png")])
    exe = esrgan()
    frames = sorted(os.listdir(raw))
    print(f"  cut {k + 1}: sharpening {len(frames)} frames (about {len(frames) * 5 // 60 + 1} min)")
    batch = os.path.join(work, "batch")
    for i in range(0, len(frames), 60):
        shutil.rmtree(batch, ignore_errors=True)
        os.makedirs(batch)
        for f in frames[i:i + 60]:
            shutil.copy(os.path.join(raw, f), batch)
        run([exe, "-i", batch, "-o", out, "-n", "realesrgan-x4plus",
             "-m", os.path.join(ESRGAN_DIR, "models"), "-j", "2:2:2"])
    shutil.rmtree(batch, ignore_errors=True)
    if len(os.listdir(out)) != len(frames):
        sys.exit(f"Sharpening cut {k + 1} stopped early. Run it again, or set \"upscale\": false.")
    with open(key, "w", encoding="utf-8") as fh:
        json.dump(want, fh)
    return out


def captions(cfg, words, path, seam):
    """One word at a time, timed to where each cut lands in the clip."""
    hide = hide_set(cfg.get("hide_words", []))
    lines, t0 = [], 0.0
    for c in cfg["cuts"]:
        for w in words:
            if c["at"] - 0.05 <= w["s"] < c["at"] + c["len"] - 0.05:
                word = bare(w["w"]).strip("?!")
                if word and not hidden(w["w"], hide):
                    lines.append((max(0.0, t0 + w["s"] - c["at"]), t0 + min(w["e"] - c["at"], c["len"]), word))
        t0 += c["len"]
    lines.sort()
    font = cfg.get("font") or "Arial"
    text, edge = colour(cfg.get("caption_color", "#FFFFFF")), colour(cfg.get("outline_color", "#000000"))
    hook_text, box = colour(cfg.get("hook_color", "#FFFFFF")), colour(cfg.get("hook_box", "#141414"))
    out = ASS_HEAD + [
        f"Style: Word,{font},96,{text},{text},{edge},&H64000000,-1,0,0,0,100,100,0,0,1,5,2,2,60,60,{1920 - seam - 42},1",
        # big hook: three short lines filling the top
        f"Style: Hook,{font},{cfg.get('hook_size', 150)},{hook_text},{hook_text},{box},{box},-1,0,0,0,"
        f"100,100,0,0,3,32,0,8,40,40,{cfg.get('hook_y', 150)},1",
    ] + ASS_EVENTS
    if cfg.get("hook"):
        out.append(f"Dialogue: 1,{ass_time(0)},{ass_time(min(t0, cfg.get('hook_secs', 4.0)))},Hook,,0,0,0,,"
                   + ass_text(cfg["hook"]))
    for k, (t, e, word) in enumerate(lines):
        end = word_end(t, e, lines[k + 1][0] if k + 1 < len(lines) else None, t0)
        out.append(f"Dialogue: 0,{ass_time(t)},{ass_time(end)},Word,,0,0,0,,{word}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")


def check_config(cfg, info):
    """Stop on a bad box or time before the slow part. Returns the clip's length."""
    unknown = sorted(k for k in cfg if k not in KNOWN and not k.startswith("_"))
    if unknown:
        sys.exit(f"Unknown setting {', '.join(unknown)}. Run reveal.py --example for the names.")
    gone = [k for k in ("cuts", "top", "tile", "top_crop") if not cfg.get(k)]
    if gone:
        sys.exit(f"Missing from the config: {', '.join(gone)}.")
    sw, sh = info["w"], info["h"]

    def inside(name, x, y, w, h):
        if min(x, y) < 0 or min(w, h) < 2 or x + w > sw or y + h > sh:
            sys.exit(f"\"{name}\" [{x}, {y}, {w}, {h}] doesn't fit in the picture, which is {sw} x {sh}.")

    inside("tile", *cfg["tile"])
    for c in cfg["cuts"] + cfg["top"]:
        c["at"], c["len"] = secs(c["at"]), float(c["len"])
        if c["len"] <= 0 or c["at"] + c["len"] > info["seconds"] + 0.1:
            sys.exit(f"The cut at {clock(c['at'])} runs past the end of the recording ({clock(info['seconds'])}).")
    for t in cfg["top"]:
        if t.get("x") == "fit":
            if not cfg.get("screen"):
                sys.exit("\"x\": \"fit\" needs \"screen\", the box of the shared screen.")
            inside("screen", *cfg["screen"])
        elif isinstance(t.get("x"), int):
            tc = cfg["top_crop"]
            inside("top_crop", t["x"], tc["y"], tc["w"], tc["h"])
        else:
            sys.exit("Each \"top\" part needs \"x\": a number of pixels, or \"fit\".")
    total, tops = sum(c["len"] for c in cfg["cuts"]), sum(t["len"] for t in cfg["top"])
    if abs(total - tops) > 0.02:
        sys.exit(f"The top parts add up to {tops:.2f} s but the cuts to {total:.2f} s. Make them the same.")
    if total > CAP_S:
        sys.exit(f"{total:.0f} s is over the {CAP_S:.0f} s cap. Shorten the cuts.")
    return total


def build(cfg_path, frame_at=None):
    cfg = read_json(cfg_path)
    for key in ("source", "transcript", "out"):
        if not cfg.get(key):
            sys.exit(f"\"{key}\" is missing from {cfg_path}.")
    need(captions=True)
    src, out = beside(cfg_path, cfg["source"]), beside(cfg_path, cfg["out"])
    if not out.lower().endswith(".mp4"):
        sys.exit("\"out\" has to end in .mp4.")
    info = need_video(src)
    if not info["audio"]:
        sys.exit("This recording has no sound.")
    total = check_config(cfg, info)
    hide = hide_set(cfg.get("hide_words", []))
    if any(hidden(w, hide) for w in (cfg.get("hook") or "").replace("\\N", " ").split()):
        sys.exit("The hook says a name on hide_words.")
    words = load_words(beside(cfg_path, cfg["transcript"]))
    stem = out[:-4]
    clean, ass, work = stem + "-clean.mp4", stem + ".ass", stem + "-work"
    keep_source(src, out, clean)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    captions(cfg, words, ass, HALF)
    cuts, top, tile = cfg["cuts"], cfg["top"], [int(v) for v in cfg["tile"]]
    tw = cfg.get("tile_width", 780)
    th = round(tw * tile[3] / tile[2] / 2) * 2
    if th > HALF:
        sys.exit("The tile is too tall for its half. Use a smaller tile_width.")
    lift = min(cfg.get("tile_lift", 80), (HALF - th) // 2)
    c6 = colour(cfg.get("background", "#111111"))[4:]
    bg = f"0x{c6[4:6]}{c6[2:4]}{c6[0:2]}"

    inputs, f, n, bots = [], [], 0, []
    for k, c in enumerate(cuts):
        d = c["len"]
        if cfg.get("upscale", False):
            os.makedirs(work, exist_ok=True)
            inputs += ["-framerate", "30", "-i", os.path.join(upscale(src, c, tile, work, k), "%04d.png")]
            tile_f = ""
        else:
            inputs += ["-ss", f"{c['at']:.3f}", "-t", f"{d:.4f}", "-i", src]
            tile_f = f"crop={tile[2]}:{tile[3]}:{tile[0]}:{tile[1]},"
        inputs += ["-ss", f"{c['at']:.3f}", "-t", f"{d:.4f}", "-i", src]
        vi, ai = n, n + 1
        n += 2
        f.append(f"color=c={bg}:s=1080x{HALF}:r=60:d={d:.4f}[bg{vi}]")
        f.append(f"[{vi}:v]{tile_f}scale={tw}:{th}:flags=lanczos,setsar=1,fps=60[t{vi}]")
        f.append(f"[bg{vi}][t{vi}]overlay=(W-w)/2:(H-h)/2-{lift},setsar=1,"
                 f"trim=duration={d:.4f},setpts=PTS-STARTPTS[bv{vi}]")
        f.append(f"[{ai}:a]atrim=duration={d:.4f},asetpts=PTS-STARTPTS,volume={float(c.get('gain', 1.0))}[ba{vi}]")
        bots.append(vi)
    tc, tops = cfg["top_crop"], []
    for t in top:
        d = t["len"]
        inputs += ["-ss", f"{t['at']:.3f}", "-t", f"{d:.4f}", "-i", src]
        i = n
        n += 1
        tail = f"fps=60,tpad=stop_mode=clone:stop_duration=0.2,trim=duration={d:.4f},setpts=PTS-STARTPTS"
        if t["x"] == "fit":   # the whole screen across the width, on a dark blurred fill
            sx, sy, sw, sh = cfg["screen"]
            f.append(f"[{i}:v]crop={sw}:{sh}:{sx}:{sy},split[fa{i}][fb{i}]")
            f.append(f"[fa{i}]scale=1080:{HALF}:force_original_aspect_ratio=increase,crop=1080:{HALF},"
                     f"gblur=sigma=30,eq=brightness=-0.25[bg{i}]")
            f.append(f"[fb{i}]scale=1080:{HALF}:force_original_aspect_ratio=decrease:flags=lanczos[fg{i}]")
            f.append(f"[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2,setsar=1,{tail}[tv{i}]")
        else:
            f.append(f"[{i}:v]crop={tc['w']}:{tc['h']}:{t['x']}:{tc['y']},"
                     f"scale=1080:{HALF}:force_original_aspect_ratio=increase:flags=lanczos,"
                     f"crop=1080:{HALF},setsar=1,{tail}[tv{i}]")
        tops.append(i)
    # video and audio joined separately, so the sound keeps the exact cut times
    f.append("".join(f"[bv{i}]" for i in bots) + f"concat=n={len(bots)}:v=1:a=0[bot]")
    f.append("".join(f"[ba{i}]" for i in bots) + f"concat=n={len(bots)}:v=0:a=1,alimiter=limit=0.97:level=false[aud]")
    f.append("".join(f"[tv{i}]" for i in tops) + f"concat=n={len(tops)}:v=1:a=0[top]")
    f.append("[top][bot]vstack=inputs=2[stack]")
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(f), "-map", "[stack]", "-map", "[aud]",
         "-map_metadata", "-1", "-map_chapters", "-1", "-c:v", "libx264", "-preset", "slow", "-crf", "17",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-t", f"{total:.2f}", clean])
    burn(clean, ass, out, [cfg.get("font") or "Arial"],
         beside(cfg_path, cfg["fonts_dir"]) if cfg.get("fonts_dir") else None, crf=17, preset="slow")
    print(out)
    print(clean, "(no text, for your editor)")
    if frame_at is not None:
        still = f"{stem}-{frame_at:g}s.png"
        run(["ffmpeg", "-v", "error", "-y", "-ss", str(frame_at), "-i", out, "-frames:v", "1", still])
        print(still)
    print("  ! nobody is blurred here. The person on screen has to OK it before you post it.")


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
    elif a[0] == "--example":
        print(json.dumps(EXAMPLE, indent=2))
    elif len(a) == 1:
        build(a[0])
    elif len(a) == 3 and a[1] == "--frame":
        build(a[0], secs(a[2]))
    else:
        sys.exit("Use: reveal.py reveal.json [--frame 6]")


if __name__ == "__main__":
    cli(main)
