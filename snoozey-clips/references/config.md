# Settings

Everything has a default. Change it with a flag, or put it in a small JSON file and pass `--config settings.json` to `find` and `cut`. Leave out anything you don't need.

```json
{
  "me": "Your Name",
  "never_names": ["Their Name", "Their Company"],
  "reactions": ["no chance", "unreal"],
  "praise": ["you nailed it"],
  "font": "Inter Tight ExtraBold",
  "fonts_dir": "fonts",
  "caption_color": "#FFFFFF",
  "outline_color": "#000000",
  "hook_color": "#FFFFFF",
  "hook_box": "#141414"
}
```

| setting | default | what it does |
| --- | --- | --- |
| `me` | none | your name among the speakers. Everyone else is flagged as needing to OK a clip. Same as `--me`. |
| `never_names` | none | names that must not be in a clip. A clip that says one is flagged, and the name is left out of its captions, `.srt` and hook card. It is still heard. |
| `reactions`, `praise` | none | extra phrases to listen for, in plain words, in any language. |
| `font` | `Arial` | caption and hook font. Same as `--font`. |
| `fonts_dir` | none | a folder with your `.ttf` or `.otf` files, counted from the settings file. Same as `--fonts-dir`. |
| `caption_color`, `outline_color` | white, black | caption words and their outline. |
| `hook_color`, `hook_box` | white, near-black | the hook card's text and box. |

Colours are `#RRGGBB`.

## Fonts

Any font installed on the computer works by its name. A font name with a weight, like `Inter Tight ExtraBold`, also works when only the variable font is installed (with fonttools): a fixed copy is made once in `~/.cache/snoozey-clips/fonts`. If a font isn't found, the clip still renders in a fallback font and the script says which one it used.

`duo.py` and `reveal.py` take the same `font`, `fonts_dir` and colour settings inside their own JSON. `duo.py` also has `caption_font` (default `Georgia`), `title_font`, `subtitle_font` and their `_size`s.

## The transcript

`find` uses the first local whisper it finds: `mlx_whisper` on Apple Silicon, then `whisper`, then `whisper-ctranslate2`. `--model` and `--language` pass through. Or bring your own with `--transcript`:

- `.vtt` or `.srt`, from Zoom, Meet, Teams, YouTube or an editor. Names at the start of a line (`Their Name: ...`) or in voice tags are read as who spoke, and kept out of the captions.
- JSON from whisper, mlx_whisper, faster-whisper, whisperX, whisper.cpp or the OpenAI API.

Caption timing is best with word timings (whisper JSON). With `.vtt` or `.srt`, each line's time is shared out across its words.

`--turns speakers.txt` names who spoke, with lines like `3:02 Their Name: that's insane`.
