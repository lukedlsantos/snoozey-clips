---
name: snoozey-clips
description: Find the moments worth clipping in a long recording (a call, podcast, livestream or webinar) and cut the picked ones into captioned 9:16 vertical clips, with a hook card, an .srt and a clean copy. Can blur the other person on a two-person call, and build a reaction clip from a screen share. Use when someone says "find clips in this", "clip this call", "find the best moments", "make shorts from this video", "cut 3:02 to 3:40", "blur the other person", or shares a long recording and wants short videos from it.
---

# Clips

A long recording holds a few moments that stand on their own: a reaction, praise, a laugh, a number, a short story with a turn. This skill finds them, scores them, and cuts the ones the user picks. The scripts do the counting. You read the list with the user and check every flag.

Scripts are in `<skill>/scripts/`. `<skill>` is this folder, usually `~/.claude/skills/snoozey-clips`.

## Step 0: Check the tools

```bash
python3 <skill>/scripts/clips.py check
```

numpy, OpenCV and fonttools go in their own venv, because Homebrew's Python and many Linux systems refuse a plain `pip install`. Ask the user before installing anything, then:

```bash
python3 -m venv ~/.snoozey-clips
~/.snoozey-clips/bin/pip install numpy 'opencv-python-headless<5' fonttools
```

From then on run every script with `~/.snoozey-clips/bin/python3` instead of `python3`. Check first whether `~/.snoozey-clips/bin/python3` already exists.

ffmpeg has to draw captions (libass). On a Mac that means `brew install ffmpeg-full`, then `export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"`. A whisper goes in with `pipx install mlx-whisper` (Apple Silicon) or `pipx install openai-whisper`.

If something is missing, show the install line `check` prints and stop until it's there. No whisper is fine when the user has a transcript (`.vtt`, `.srt` or whisper JSON). Zoom and YouTube both give one.

## Step 1: Find

```bash
python3 <skill>/scripts/clips.py find "call.mp4"
python3 <skill>/scripts/clips.py find "call.mp4" --transcript "call.vtt" --me "Your Name"
python3 <skill>/scripts/clips.py find "call.mp4" --speaker You=you.m4a --speaker Guest=guest.m4a --me You
```

It writes `<recording>-clips/` next to the recording with `transcript.json`, `clips.json` and, when it knows who spoke, `speakers.txt`. Each window is scored out of 100:

| part | points | what it hears |
| --- | --- | --- |
| first line | 25 | the opening sentence scored as a hook (`hookscore.py`) |
| stands alone | 15 | doesn't start on "and", "so" or mid-list; doesn't end on an open question |
| reaction | 20 | "wait, what", "no way", "that's insane", laughs, loud bursts with no words |
| praise | 15 | "this saved us", "game changer", "didn't think that was possible" |
| proof | 10 | numbers, "went from", "used to", "doubled" |
| story | 10 | a problem in the first half, a turn or result in the second |
| length | 5 | 20 to 45 seconds is best |
| price talk | -15 | rates, quotes, "per month", money amounts |

Show the list as it prints: time, length, score, first line, why, and every flag. Say plainly that the score reads words and sound only. It can't see a face. Ask the user to watch the top few. A transcript read by you often finds a moment the word lists miss; cut those with `--at`.

## Step 2: Cut

```bash
python3 <skill>/scripts/clips.py cut "call-clips/clips.json" --pick 1,3
python3 <skill>/scripts/clips.py cut "call-clips/clips.json" --at 3:02-3:40 --hook "Built in a weekend"
```

Per clip: `clip-NN.mp4` (1080x1920, captions and hook card), `clip-NN-clean.mp4` (no text), `clip-NN.srt`. Framing follows the face. Two people side by side are stacked, left on top. `--layout single` keeps one crop, `--x 0.3` moves it, `--panel x,y,w,h` twice picks two regions by hand. The hook card uses the first line only when it's 10 words or fewer; otherwise write one and pass `--hook`. Clips stop at 90 seconds.

`cut` blurs nobody. For that, use `duo.py`. Names on `never_names` are left out of the captions, the `.srt` and the hook card, but they are still heard. Price talk is only flagged: `cut` doesn't remove it. Pick a stretch without it with `--at`, or drop the clip. With `--at`, a stretch that starts mid-sentence gets no automatic hook card.

## Step 3: The other person blurred (`duo.py`)

```bash
python3 <skill>/scripts/duo.py --example > duo.json
python3 <skill>/scripts/duo.py duo.json
```

Grab one frame (`ffmpeg -ss 200 -i call.mp4 -frames:v 1 frame.png`), look at it, and read the pixel boxes for `you` and `other` off it. In speaker view (you big, them a thumbnail), `other` is the thumbnail inside `you`: it is blurred in every cut, including cuts that show you. Fill in `cuts` (play order, strongest line first), `hide_words` (their names) and `blur` (any other box that shows a name, email, chat or login). `layout` is `single` (one tile at a time, `"show": "other"` or `"you"` per cut) or `stack` (both tiles). Details: `references/layouts.md`.

It refuses boxes that don't fit, a `you` box that cuts into `other`, cuts past the end, and a title or hook that says a hidden name. It prints a `mute` list when a hidden name is still heard: add it and build again.

## Step 4: A reaction clip (`reveal.py`)

```bash
python3 <skill>/scripts/reveal.py --example > reveal.json
python3 <skill>/scripts/reveal.py reveal.json --frame 3
```

The shared screen on top, the other person's tile below, their reactions as the sound. Nobody is blurred: their face is the point. See `references/layouts.md`.

## Settings

Fonts, colours, your name and names to flag come from flags or a small JSON file (`--config`). See `references/config.md`. The defaults work with nothing set.

## Rules

- **Anyone else seen or heard has to OK the clip before it's posted.** That includes a blurred person: the voice is still theirs. Never hand over a clip of someone else as ready to post. Say who has to OK it.
- **Price talk is private.** A clip flagged PRIVATE gets the price cut out or is dropped. Never suggest posting rates, quotes or budgets.
- **Look at the check sheet** (`<out>-check.jpg`) yourself before calling a blur done, then ask the user to watch the whole clip. If any frame shows a face, a name or a screen with their details, fix the boxes and build again.
- **Fail closed.** If the face is lost, the whole tile is blurred. Never turn that off to make a clip look nicer. If face finding can't run, use `"blur_whole_tile": true` or stop.
- **Names on `never_names` or `hide_words`** never go in a hook, title or caption.
- **Numbers** in a clip get checked with the user before the caption repeats them.
- **Never write over the recording.** Outputs go in their own files; the scripts refuse a path that is the source.
- Nothing is posted or sent. Everything ends as files on the user's computer.
