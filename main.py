#!/usr/bin/env python3
"""make.fun entry program for "Astral Age Sprint: One Minute of Star Magic".

Copies the entry's still sheet (keyframes.jpg, made from video.mp4 with
the exact commands in the competition rules) to /output/entry.png and
prints that path. Standard library only.

The sheet is 1004x886 pixels, 8 stills in time order, 4 across and 2 down
— it is what the judge sees.
"""

import os
import shutil


def main() -> None:
    out = os.path.join(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"),
                       "entry.png")
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "keyframes.jpg")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    shutil.copyfile(src, out)
    print(out)


if __name__ == "__main__":
    main()
