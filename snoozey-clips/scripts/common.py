#!/usr/bin/env python3
"""Shared parts of snoozey-clips: tool checks, transcripts, video facts, faces, captions.

MIT, copyright (c) 2026 snoozey.
"""

import glob
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request

CACHE = os.path.expanduser(os.environ.get("SNOOZEY_CLIPS_CACHE", "~/.cache/snoozey-clips"))
FONT_DIR = os.path.join(CACHE, "fonts")
CAP_S = 90.0

MAC = platform.system() == "Darwin"
APPLE_SILICON = MAC and platform.machine() == "arm64"

DEFAULTS = {
    "me": None,                  # your name among the speakers
    "never_names": [],           # names that must not appear in a clip
    "reactions": [],             # extra reaction phrases to listen for (plain text)
    "praise": [],                # extra praise phrases to listen for (plain text)
    "font": "Arial",
    "fonts_dir": None,           # a folder with your font files
    "caption_color": "#FFFFFF",
    "outline_color": "#000000",
    "hook_color": "#FFFFFF",
    "hook_box": "#141414",
}


def load_config(path):
    """The defaults, with your JSON file on top."""
    cfg = dict(DEFAULTS)
    if path:
        data = read_json(path)
        unknown = sorted(k for k in data if k not in cfg and not k.startswith("_"))
        if unknown:
            sys.exit(f"{path}: unknown setting {', '.join(unknown)}. Known: {', '.join(DEFAULTS)}.")
        cfg.update({k: v for k, v in data.items() if not k.startswith("_")})
        if cfg["fonts_dir"]:
            cfg["fonts_dir"] = beside(path, cfg["fonts_dir"])
    return cfg


def read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except OSError as e:
        sys.exit(f"Can't open {path}: {e.strerror}.")
    except ValueError as e:
        sys.exit(f"{path} is not valid JSON: {e}.")


def beside(config_path, value):
    """A path in a config file counts from the folder the file is in."""
    value = os.path.expanduser(value)
    return value if os.path.isabs(value) else os.path.join(os.path.dirname(os.path.abspath(config_path)), value)


# ---------- tools ----------

INSTALL = {
    "ffmpeg": ("brew install ffmpeg-full && export PATH=\"$(brew --prefix ffmpeg-full)/bin:$PATH\""
               if MAC else "sudo apt install ffmpeg   (or your system's package manager)"),
    "whisper": ("pipx install mlx-whisper" if APPLE_SILICON else
                "pipx install openai-whisper   (or: pipx install whisper-ctranslate2)"),
    "python": ("python3 -m venv ~/.snoozey-clips && ~/.snoozey-clips/bin/pip install numpy "
               "'opencv-python-headless<5' fonttools   then run the scripts with ~/.snoozey-clips/bin/python3"),
}


def find_whisper():
    """The first local transcriber on this machine, or None."""
    names = (["mlx_whisper"] if APPLE_SILICON else []) + ["whisper", "whisper-ctranslate2"]
    return next((n for n in names if shutil.which(n)), None)


def has_libass():
    out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    return bool(re.search(r"\sass\s", out))


def has_module(name):
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def need(captions=False, modules=()):
    """Stop before any work starts if a needed tool is missing, and say how to get it."""
    gone = [t for t in ("ffmpeg", "ffprobe") if not shutil.which(t)]
    if gone:
        sys.exit(f"Missing: {' and '.join(gone)}.\n  Install: {INSTALL['ffmpeg']}")
    if captions and not has_libass():
        sys.exit("Your ffmpeg can't draw captions (it was built without libass).\n"
                 f"  Install: {INSTALL['ffmpeg']}")
    gone = [m for m in modules if not has_module(m)]
    if gone:
        names = {"cv2": "OpenCV"}
        sys.exit(f"Missing Python packages: {', '.join(names.get(m, m) for m in gone)}.\n"
                 f"  Install: {INSTALL['python']}")


def tool_table():
    """[(name, found, needed for, how to install)]"""
    ff = all(shutil.which(t) for t in ("ffmpeg", "ffprobe"))
    return [
        ("ffmpeg, ffprobe", ff, "everything", INSTALL["ffmpeg"]),
        ("captions in ffmpeg", ff and has_libass(), "captions", INSTALL["ffmpeg"]),
        ("whisper: " + (find_whisper() or "none"), bool(find_whisper()),
         "transcribing (or bring your own transcript)", INSTALL["whisper"]),
        ("numpy", has_module("numpy"), "loudness, faces, the blur", INSTALL["python"]),
        ("OpenCV", has_module("cv2"), "finding faces, the blur", INSTALL["python"]),
        ("fontTools", has_module("fontTools"), "variable fonts (optional)", INSTALL["python"]),
        ("yt-dlp", bool(shutil.which("yt-dlp")), "links as the source (optional)", "pipx install yt-dlp"),
    ]


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, **kw)


def cli(fn):
    """Run a command line and turn tool failures into one readable message."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        fn()
    except subprocess.CalledProcessError as e:
        err = e.stderr or b""
        err = err.decode("utf-8", "replace") if isinstance(err, bytes) else err
        tail = "\n  ".join(err.strip().splitlines()[-4:])
        sys.exit(f"{os.path.basename(str(e.cmd[0]))} failed.\n  {tail}")
    except KeyboardInterrupt:
        sys.exit("Stopped.")


def keep_source(source, *outputs):
    """Never write over the recording."""
    for out in outputs:
        if os.path.realpath(source) == os.path.realpath(out) or (
                os.path.exists(out) and os.path.samefile(source, out)):
            sys.exit(f"{out} is the recording itself. Choose another output name or folder.")


# ---------- times ----------

def clock(t):
    t = int(round(t))
    h, m, s = t // 3600, t % 3600 // 60, t % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def secs(stamp):
    """'3:02', '1:02:03' or '182.5' to seconds."""
    parts = str(stamp).strip().split(":")
    if len(parts) > 3 or not all(re.fullmatch(r"\d+(?:\.\d+)?", p) for p in parts):
        sys.exit(f"Can't read the time {stamp!r}. Use m:ss, like 3:02.")
    return sum(float(v) * 60 ** i for i, v in enumerate(reversed(parts)))


def ass_time(t):
    cs = int(round(max(0.0, t) * 100))
    return f"{cs // 360000}:{cs % 360000 // 6000:02d}:{cs % 6000 // 100:02d}.{cs % 100:02d}"


def srt_time(t):
    ms = int(round(max(0.0, t) * 1000))
    return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"


# ---------- transcripts ----------

CUE = re.compile(r"((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})")
VOICE = re.compile(r"<v(?:\.[^\s>]*)?\s+([^>]+)>")
NAMED = re.compile(r"^\s*([^\W\d_][\w.'’-]*(?: [^\W\d_][\w.'’-]*){0,3}):\s+(?=\S)")


def speaker_of(text):
    """'Their Name: hello' or '<v Their Name>hello' to ('Their Name', 'hello')."""
    m = VOICE.search(text)
    if m:
        return m.group(1).strip(), VOICE.sub("", text)
    m = NAMED.match(text)
    if m and all(p[0].isupper() for p in m.group(1).split()):
        return m.group(1), text[m.end():]
    return None, text


def read_cues(path):
    """[(start, end, speaker or None, text)] from an .srt or .vtt file."""
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        blocks = re.split(r"\n\s*\n", fh.read().replace("\r\n", "\n"))
    cues, last = [], ""
    for block in blocks:
        lines = block.strip().split("\n")
        at = next((i for i, l in enumerate(lines) if CUE.search(l)), None)
        if at is None:
            continue
        a, b = (secs(v.replace(",", ".")) for v in CUE.search(lines[at]).groups())
        # rolling captions repeat the line before: keep each line once
        body = [l.strip() for l in lines[at + 1:] if l.strip()]
        fresh = [l for l in body if re.sub(r"<[^>]+>", "", l).strip() != last]
        if body:
            last = re.sub(r"<[^>]+>", "", body[-1]).strip()
        name, text = speaker_of(" ".join(fresh))
        text = re.sub(r"<[^>]+>", "", text).replace("&amp;", "&").replace("&#39;", "'").strip()
        if text and b > a:
            cues.append((a, b, name, text))
    return cues


def spread(text, start, end):
    """No word timings: share the time out by word length."""
    toks = text.split()
    total = sum(len(t) + 1 for t in toks) or 1
    out, t = [], start
    for tok in toks:
        d = (end - start) * (len(tok) + 1) / total
        out.append({"w": tok, "raw": " " + tok, "s": t, "e": t + d})
        t += d
    return out


def load_words(path):
    """Words with times from .srt, .vtt or JSON.

    JSON can be from whisper, mlx_whisper, faster-whisper, whisperX, whisper.cpp or
    the OpenAI API, or a plain list of {"start", "end", "text"}."""
    if not os.path.exists(path):
        sys.exit(f"No transcript at {path}.")
    if path.lower().endswith((".srt", ".vtt")):
        words = [w for a, b, _, text in read_cues(path) for w in spread(text, a, b)]
        return words or sys.exit(f"{path} has no captions in it.")
    data = read_json(path)
    segs, loose = [], []
    if isinstance(data, list):
        segs = data
    elif isinstance(data, dict):
        segs, loose = data.get("segments") or [], data.get("words") or []
        for t in data.get("transcription") or []:     # whisper.cpp, times in ms
            o = t.get("offsets", {})
            segs.append({"start": o.get("from", 0) / 1000, "end": o.get("to", 0) / 1000, "text": t.get("text", "")})
    try:
        if loose and not any(s.get("words") for s in segs):
            segs = [{"words": loose, "start": 0, "end": 0}]
        if segs and all("word" in s and "text" not in s for s in segs):
            segs = [{"words": segs, "start": 0, "end": 0}]
        timed = [w for s in segs for w in s.get("words") or []]
        # some tools drop the space in front of each word; whisper keeps it
        spaced = any(str(w.get("word", w.get("text", ""))).startswith(" ") for w in timed)
        words, clock_at = [], 0.0
        for seg in segs:
            if seg.get("words"):
                for w in seg["words"]:
                    raw = str(w.get("word", w.get("text", "")))
                    s = float(w.get("start", clock_at))
                    e = float(w.get("end", s + 0.2))
                    clock_at = e
                    words.append({"w": raw.strip(), "raw": raw if spaced else " " + raw, "s": s, "e": e})
            else:
                words += spread(str(seg.get("text", "")), float(seg["start"]), float(seg["end"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        sys.exit(f"{path}: can't find words and times in this JSON. Use whisper's JSON, an .srt or a .vtt.")
    # whisper splits "$26,000" into "$26" + ",000" and "90%" into "90" + "%":
    # a piece with no leading space belongs to the word before it
    merged = []
    for w in words:
        if merged and w["raw"] and not w["raw"][:1].isspace() and w["s"] - merged[-1]["e"] < 0.3:
            merged[-1]["w"] += w["w"]
            merged[-1]["raw"] += w["raw"]
            merged[-1]["e"] = w["e"]
        elif w["w"]:
            merged.append(w)
    if not merged:
        sys.exit(f"{path}: the transcript has no words.")
    return merged


# ---------- video facts ----------

def probe(media):
    """{"w", "h", "seconds", "audio"}. Width and height as the video is shown."""
    out = json.loads(run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,width,height:stream_disposition=attached_pic:"
                          "stream_side_data=rotation:format=duration",
                          "-of", "json", media], text=True).stdout)
    info = {"w": None, "h": None, "audio": False, "seconds": float(out.get("format", {}).get("duration") or 0)}
    for s in out.get("streams", []):
        if s.get("codec_type") == "audio":
            info["audio"] = True
        elif (s.get("codec_type") == "video" and info["w"] is None
              and not s.get("disposition", {}).get("attached_pic")):
            info["w"], info["h"] = s["width"], s["height"]
            turn = next((d["rotation"] for d in s.get("side_data_list", []) if "rotation" in d), 0)
            if abs(int(turn)) % 180 == 90:       # a phone video stored on its side
                info["w"], info["h"] = info["h"], info["w"]
    return info


def need_video(media):
    if not os.path.exists(media):
        sys.exit(f"No recording at {media}.")
    info = probe(media)
    if not info["w"]:
        sys.exit(f"{media} has no picture, only sound. Cutting needs a video.")
    return info


# ---------- faces ----------

YUNET_URL = ("https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
             "face_detection_yunet/face_detection_yunet_2023mar.onnx")
YUNET_SHA = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"


def yunet(cv2, w, h, score=0.8):
    """OpenCV's YuNet face model (230 KB, fetched once and checked). It finds faces the old
    Haar method misses: darker skin, headsets, glasses, faces turned a little."""
    if not hasattr(cv2, "FaceDetectorYN"):
        return None
    path = os.path.join(CACHE, "yunet.onnx")
    if not os.path.exists(path):
        try:
            with urllib.request.urlopen(YUNET_URL, timeout=30) as r:
                data = r.read()
        except OSError as e:
            print(f"  couldn't fetch the face model ({e})", file=sys.stderr)
            return None
        if hashlib.sha256(data).hexdigest() != YUNET_SHA:
            print("  the face model didn't match its checksum; not using it", file=sys.stderr)
            return None
        os.makedirs(CACHE, exist_ok=True)
        with open(path + ".part", "wb") as fh:
            fh.write(data)
        os.replace(path + ".part", path)
    try:
        return cv2.FaceDetectorYN.create(path, "", (w, h), score)
    except cv2.error:
        return None


# ---------- captions ----------

WEIGHTS = {"Thin": 100, "ExtraLight": 200, "Light": 300, "Regular": 400, "Medium": 500,
           "SemiBold": 600, "Bold": 700, "ExtraBold": 800, "Black": 900}


def colour(value):
    """'#RRGGBB' to the &H00BBGGRR that caption files use."""
    m = re.fullmatch(r"(?:#|0x)?([0-9a-fA-F]{6})", str(value).strip())
    if not m:
        sys.exit(f"Can't read the colour {value!r}. Use #RRGGBB, like #FFFFFF.")
    v = m.group(1).upper()
    return f"&H00{v[4:6]}{v[2:4]}{v[0:2]}"


def static_font(font, fonts_dir=None):
    """Captions can't pick a weight out of a variable font. For "<Family> <Weight>" (and
    "<Family> <Weight> Italic") make a static copy once. None when there's nothing to do."""
    italic = font.endswith(" Italic")
    fam, _, wname = (font[:-7] if italic else font).rpartition(" ")
    if wname not in WEIGHTS or not fam:
        return None
    out = os.path.join(FONT_DIR, font.replace(" ", "") + ".ttf")
    if os.path.exists(out):
        return out
    folders = [fonts_dir, "~/Library/Fonts", "/Library/Fonts", "~/.local/share/fonts", "~/.fonts",
               "/usr/share/fonts", "/usr/local/share/fonts"]
    want, source = fam.replace(" ", "").lower(), None
    for folder in filter(None, folders):
        for path in glob.glob(os.path.join(os.path.expanduser(folder), "**", "*.ttf"), recursive=True):
            base = os.path.basename(path).lower()
            if (base.startswith(want) and ("[" in base or "variablefont" in base) and ("italic" in base) == italic
                    and re.match(r"(-italic)?(\[|-variablefont)", base[len(want):])):
                source = source or path
    if not source:
        return None
    if not has_module("fontTools"):
        print(f"  {font} is a variable font; install fonttools to use it", file=sys.stderr)
        return None
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer
    f = TTFont(source)
    spot = {a.axisTag: a.defaultValue for a in f["fvar"].axes}
    spot["wght"] = WEIGHTS[wname]
    f = instancer.instantiateVariableFont(f, spot)
    for rec in f["name"].names:
        if rec.nameID in (1, 4, 16):
            rec.string = font
        elif rec.nameID in (2, 17):
            rec.string = "Regular"
        elif rec.nameID == 6:
            rec.string = fam.replace(" ", "") + "-" + wname + ("Italic" if italic else "")
    f["OS/2"].usWeightClass = 400 if italic else WEIGHTS[wname]
    if italic:      # the file is the italic, so stop the renderer slanting it again
        f["head"].macStyle &= ~3
        f["OS/2"].fsSelection = (f["OS/2"].fsSelection & ~0x21) | 0x40
    os.makedirs(FONT_DIR, exist_ok=True)
    f.save(out)
    return out


ASS_HEAD = [
    "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "",
    "[V4+ Styles]",
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
    "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
    "Alignment, MarginL, MarginR, MarginV, Encoding",
]
ASS_EVENTS = ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]


def ass_text(text):
    """Text for a card: a line break is \\N, and braces can't start a command."""
    return text.replace("\r", "").replace("\n", "\\N").replace("{", "(").replace("}", ")")


def bare(word):
    return re.sub(r"[{}\\]", "", word).strip(" ,.;:")


def word_end(t, said_until, nxt, total=None):
    """When a caption word leaves: at the next word, never on top of it, and never
    left hanging through a long silence."""
    end = said_until + 0.8
    if nxt is not None:
        end = min(end, nxt if nxt > t + 0.02 else t + 0.12)
    else:
        end = max(said_until, t + 0.12)
    return min(end, total) if total else end


def hide_set(names):
    """'Their Name' to {'their', 'name'}."""
    return {re.sub(r"[^\w]", "", p.lower()) for n in names for p in str(n).split()} - {""}


def hidden(word, hide):
    w = re.sub(r"['’]s$", "", word.lower().strip(" ,.;:?!\"“”()"))
    w = re.sub(r"[^\w]", "", w)
    return w in hide or (w.endswith("s") and w[:-1] in hide)


def burn(clean, ass, final, fonts=(), fonts_dir=None, crf=18, preset="veryfast"):
    """Draw a caption file on a clip. Works from a temp folder, so spaces, quotes and
    colons in your paths can't break the ffmpeg filter."""
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(ass, os.path.join(tmp, "c.ass"))
        os.makedirs(os.path.join(tmp, "fonts"))
        files = [f for f in (static_font(n, fonts_dir) for n in fonts) if f]
        if fonts_dir:
            if not os.path.isdir(fonts_dir):
                sys.exit(f"No fonts folder at {fonts_dir}.")
            files += [f for e in ("ttf", "otf", "ttc") for f in glob.glob(os.path.join(fonts_dir, "*." + e))]
        for f in files:
            shutil.copy(f, os.path.join(tmp, "fonts"))
        log = run(["ffmpeg", "-y", "-v", "info", "-nostats", "-i", os.path.abspath(clean), "-vf",
                   "ass=c.ass:fontsdir=fonts", "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                   "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", os.path.abspath(final)],
                  cwd=tmp).stderr.decode("utf-8", "replace")
    flat = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    for asked, got in set(re.findall(r"fontselect: \((.+?), \d+, \d+\) -> (\S+?),", log)):
        got = os.path.splitext(os.path.basename(got))[0]     # some systems give the file path
        if not flat(got).startswith(flat(asked)[:12]):
            print(f"  font \"{asked}\" wasn't found; {got} was used. Set another font or fonts_dir.")
