# Snoozey Clips

**Find the moments worth clipping in a long recording. Cut them into captioned vertical clips, with the other person blurred when you need it.**

A free Claude Code skill from [snoozey](https://snoozeyai.com). Give it a call, a podcast or a livestream. It lists the best 15 to 60 second moments with a score and the reasons, then cuts the ones you pick.

## What you get

- `find`: transcribes on your computer, then scores every window out of 100 for a strong first line, reactions, laughs, praise, numbers and a story shape. It lists the best eight, and flags price talk as private and names everyone who has to OK a clip.
- `cut`: 9:16 clips framed on the face, one-word captions, a hook card, an `.srt` and a clean copy with no text for your editor. Two people side by side get stacked. Cut by number or by time (`--at 3:02-4:22`).
- `duo.py`: a two-person call clip with the other person's face and name label blurred on every frame. If the face is lost, the whole tile is blurred. It saves a check sheet of frames to look at.
- `reveal.py`: a reaction clip. The shared screen on top, the other person's tile below.
- Price talk is flagged as private, so you can leave it out. Names you list are never captioned or put on a hook card.

It never posts anything, and it never writes over your recording.

## Install

Paste this into Claude Code:

```text
Install the snoozey-clips skill: clone https://github.com/lukedlsantos/snoozey-clips, run mkdir -p ~/.claude/skills, copy its inner snoozey-clips folder into ~/.claude/skills/, then run python3 ~/.claude/skills/snoozey-clips/scripts/clips.py check and tell me what's missing.
```

Or by hand:

```bash
git clone --depth 1 https://github.com/lukedlsantos/snoozey-clips
mkdir -p ~/.claude/skills
cp -r snoozey-clips/snoozey-clips ~/.claude/skills/
python3 ~/.claude/skills/snoozey-clips/scripts/clips.py check
```

## Requirements

- Python 3.9 or newer.
- ffmpeg built with libass, so it can draw captions. On a Mac, Homebrew's plain `ffmpeg` can't: use `brew install ffmpeg-full`. `clips.py check` tells you.
- A local whisper, or a transcript you already have. `mlx-whisper` on Apple Silicon Macs, or `openai-whisper` or `whisper-ctranslate2` anywhere else. A Zoom or YouTube `.vtt`, an `.srt`, or whisper's JSON works instead, with no whisper at all.
- For faces and the blur: `numpy` and `opencv-python-headless<5`. Optional: `fonttools` (variable fonts), `yt-dlp` (a link as the source).

```bash
python3 -m venv ~/.snoozey-clips && ~/.snoozey-clips/bin/pip install numpy 'opencv-python-headless<5' fonttools
```

Then run the scripts with `~/.snoozey-clips/bin/python3`. The first face search downloads a 230 KB model. The first transcription downloads a whisper model.

## Use

```text
find the best clips in call.mp4
cut 1 and 3
make a clip of 3:02 to 3:40 with the other person blurred
```

Fonts and colours come from flags or a small JSON file. See [config.md](snoozey-clips/references/config.md).

## What it can't do

- It reads words and loudness. It can't see a face pull or know what will do well. Watch the top few before you cut.
- Without one audio file per person or a transcript with names, it can't tell who is talking.
- The blur hides a face and a name label. It doesn't change a voice, and it misses anything you didn't list: a name on a shared screen, a chat, an email. Look at the check sheet and watch the clip.
- Face finding is tuned for faces facing the camera. A face in profile, in the dark or very small can be missed. Then the whole tile is blurred, which is safe but plain.
- Captions are one word at a time, written for languages with spaces between words.
- Tested on macOS. Linux should work. Windows is untested.
- HDR phone video is cut as normal video, so colours can shift.

## License

[MIT](LICENSE). See [NOTICE.md](NOTICE.md).
