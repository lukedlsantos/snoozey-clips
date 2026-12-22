# duo.py and reveal.py

Both are built from one JSON file. Print a starting one with `--example`. Times are seconds in the recording or `m:ss`. Boxes are pixels in the recording, `[x, y, w, h]`. A config's paths count from the folder the config is in.

## duo.py: the other person blurred

| key | what it does |
| --- | --- |
| `source`, `transcript`, `out` | the recording, its transcript, and the clip to write (`.mp4`) |
| `layout` | `single` (default): one 4:3 card, full width, below the middle, title above. `stack`: your tile on top, theirs below, both 780 wide, captions on the seam |
| `cuts` | play order: `at`, `len`, `gain` (volume), `show` (`other` or `you`, for `single`). A cut can have its own `you`, `other` and `blur` boxes |
| `you`, `other` | the two call tiles. They may not cut into each other. One may sit wholly inside the other: in speaker view `other` is the thumbnail inside `you`, and it is blurred (face and name label) in every cut, including cuts that show you |
| `name_label` | blur the bottom-left of their tile, where call apps print the name (default on) |
| `blur` | any other boxes to blur on every frame: a window title, a chat, a shared screen |
| `blur_whole_tile` | blur their whole tile, no face tracking needed |
| `hide_words` | names never captioned, and refused in the title and hook |
| `mute` | `[[start, seconds], ...]` to silence a name said aloud. The script prints what to add |
| `title`, `subtitle`, `hook`, `hook_secs` | text. `\\N` breaks a line |
| `card_width`, `card_cy`, `aspect`, `radius`, `background` | card size, place, shape, corners, colour |
| `upscale` | Mac only, off by default: sharpen small tiles with Real-ESRGAN (a 45 MB download, once) |
| `video_at` (in a cut) | take the picture from another moment while the sound stays at `at`. Only for a cut that shows the blurred tile alone |

How the blur works: OpenCV's YuNet looks for faces in their tile on every frame. Each face is followed through the cut. A short miss is covered by the area around both sides of it. A miss longer than half a second blurs the whole tile, even when another face is still found. So does a cut with no face at all. The blur is a coarse mosaic plus a blur, at least 18 pixels a block, with blocks that grow with the face.

The check sheet `<out>-check.jpg` holds the start, the end, one frame every two seconds and the frames around each place the face was lost, before captions. Look at all of it.

## reveal.py: a reaction clip

| key | what it does |
| --- | --- |
| `cuts` | their reactions in play order, strongest first: `at`, `len`, `gain` |
| `top` | parts of the shared screen for the top half: `at`, `len`, `x` (left edge of the crop) or `"fit"`. The lengths add up to the cuts |
| `top_crop` | `y`, `w`, `h` of the screen crop |
| `screen` | the whole shared screen, for `"fit"` |
| `tile`, `tile_width`, `tile_lift` | their tile (stop above the name label), its width in the clip, how far above the middle |
| `hook`, `hook_y`, `hook_size` | the big boxed hook for the first seconds |
| `hide_words` | names never captioned |
| `upscale` | Mac only, off by default, slow: about 5 seconds a frame. Finished frames are kept in `<out>-work` for the next run; delete it when done |

Nothing is blurred in a reveal, and the screen share can show names or emails. Check every top part.
