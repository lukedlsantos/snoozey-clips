# Notice

snoozey-clips is a Claude Code skill from snoozey (https://snoozeyai.com), released under the MIT licence in `LICENSE`.

## Upstream

`scripts/hookscore.py` comes from the snoozey Instagram skills, which build on `instagram-agent-skill` by Jake Schincariol, released under the MIT licence:

    Copyright (c) 2026 Jake Schincariol

That copyright notice and the MIT permission notice are kept in `LICENSE`, and the notice is repeated at the top of `hookscore.py` so it travels with the skill folder.

## Downloaded on first use, not bundled

- The YuNet face detector from the OpenCV Zoo (MIT), used to frame and blur faces. Fetched once from the OpenCV Zoo repository and checked against a checksum.
- Real-ESRGAN (BSD-3-Clause, by xinntao and contributors), used only when a config sets `"upscale": true` on a Mac. Fetched once from its GitHub release and checked against a checksum.
- Tools you install yourself: ffmpeg, a whisper, yt-dlp, numpy, OpenCV, fonttools. Each has its own licence.
