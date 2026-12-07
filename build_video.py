#!/usr/bin/env python3
"""Build "Astral Age Sprint: One Minute of Star Magic" (video.mp4).

An 80s New Age space magic fantasy pilot, 60 seconds, vertical 1080x1920.

Everything in the video is original and made by this program:
  * 8 still images in assets/ (shot-01.jpg .. shot-08.jpg) — original
    airbrushed-style artwork of Lyra, a young star-mage in a violet
    constellation cloak, generated for this entry. No borrowed art.
  * The soundtrack — an original 60-second dreamy synth-pad + music-box
    piece, synthesised here from scratch with numpy (no samples, no
    borrowed music).
  * The title on the final shot, drawn here with PIL.

Pipeline:
  1. Synthesise the soundtrack to audio.wav (48 kHz stereo).
  2. Letter the title "ASTRAL AGE" onto the final shot.
  3. Render each shot as a 7.5 s slow-zoom segment (ffmpeg zoompan).
  4. Concatenate the segments and mix the soundtrack (H.264 + AAC).
  5. Build keyframes.jpg with the exact commands from the competition
     rules (8 stills at equal spacing, tiled 4x2) in a scratch dir so the
     still-*.png files never enter the repository.

Run:  python3 build_video.py
Needs: python3 with numpy + Pillow, and ffmpeg / ffprobe on PATH.
Output: video.mp4 and keyframes.jpg in this directory.
"""

import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
VIDEO = os.path.join(HERE, "video.mp4")
KEYFRAMES = os.path.join(HERE, "keyframes.jpg")
AUDIO = os.path.join(HERE, "audio.wav")

DURATION = 60.0            # "One Minute of Star Magic"
SHOT_SECONDS = 7.5         # 8 shots x 7.5 s = 60 s
WIDTH, HEIGHT = 1080, 1920
FPS = 30
SR = 48000

SHOTS = [os.path.join(ASSETS, f"shot-0{i}.jpg") for i in range(1, 9)]

# ---------------------------------------------------------------- audio

# Four dreamy chords, 15 s each: Cmaj7 - Am7 - Fmaj7 - G6.
CHORDS = [
    [130.81, 164.81, 196.00, 246.94],   # Cmaj7
    [110.00, 130.81, 164.81, 196.00],   # Am7
    [87.31, 110.00, 130.81, 164.81],    # Fmaj7
    [98.00, 123.47, 146.83, 164.81],    # G6
]

# Music-box melody (C major pentatonic), one note every 0.75 s.
# A gentle line that rises, hovers, and settles — deterministic.
MELODY = [
    523.25, 659.25, 783.99, 880.00, 1046.50, 880.00, 783.99, 659.25,
    587.33, 659.25, 783.99, 1046.50, 1318.51, 1046.50, 880.00, 783.99,
    659.25, 783.99, 880.00, 1046.50, 880.00, 783.99, 659.25, 587.33,
    523.25, 587.33, 659.25, 783.99, 659.25, 587.33, 523.25, 0.0,
    523.25, 659.25, 783.99, 880.00, 1046.50, 1318.51, 1567.98, 1318.51,
    1046.50, 880.00, 783.99, 659.25, 783.99, 880.00, 1046.50, 880.00,
    783.99, 659.25, 587.33, 659.25, 783.99, 659.25, 587.33, 523.25,
    659.25, 783.99, 659.25, 587.33, 523.25, 659.25, 587.33, 523.25,
    523.25, 659.25, 783.99, 880.00, 783.99, 659.25, 587.33, 523.25,
    523.25, 659.25, 783.99, 880.00, 1046.50, 880.00, 783.99, 659.25,
]


def synth_soundtrack(path: str) -> None:
    """Synthesise the original 60 s soundtrack and write a stereo WAV."""
    n = int(SR * DURATION)
    t = np.arange(n, dtype=np.float64) / SR
    left = np.zeros(n)
    right = np.zeros(n)

    # --- synth pads: detuned sines + soft sub-octave, slow attack/release.
    chord_len = DURATION / len(CHORDS)
    for ci, chord in enumerate(CHORDS):
        start = ci * chord_len
        end = min(DURATION, start + chord_len + 2.0)  # 2 s crossfade overlap
        i0, i1 = int(start * SR), int(end * SR)
        seg_t = t[i0:i1] - start
        env = np.minimum(1.0, seg_t / 3.0)                       # slow attack
        env *= np.minimum(1.0, (end - start - seg_t) / 3.0)      # slow release
        env = np.clip(env, 0.0, 1.0)
        for f in chord:
            for detune, amp in ((1.0, 0.16), (1.003, 0.12), (0.5, 0.10),
                                (2.0, 0.04)):
                left[i0:i1] += amp * env * np.sin(2 * np.pi * f * detune * seg_t)
                right[i0:i1] += amp * env * np.sin(
                    2 * np.pi * f * detune * 1.0015 * seg_t)

    # --- music-box arpeggio: bright sine + faint 3rd harmonic, fast decay.
    step = 0.75
    for k, f in enumerate(MELODY):
        if f == 0.0:
            continue
        s0 = int(k * step * SR)
        s1 = min(n, s0 + int(2.5 * SR))
        lt = (np.arange(s1 - s0, dtype=np.float64)) / SR
        decay = np.exp(-lt / 0.9)
        tone = np.sin(2 * np.pi * f * lt) + 0.25 * np.sin(2 * np.pi * 3 * f * lt)
        left[s0:s1] += 0.22 * decay * tone
        right[s0:s1] += 0.22 * decay * tone

    # --- master: gentle fade in/out, normalise, stereo 16-bit WAV.
    fade_in = np.minimum(1.0, t / 1.5)
    fade_out = np.minimum(1.0, (DURATION - t) / 4.0)
    master = np.clip(fade_in * fade_out, 0.0, 1.0)
    stereo = np.stack([left, right], axis=1) * master[:, None]
    peak = np.max(np.abs(stereo))
    stereo = (stereo / peak * 0.85 * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(stereo.tobytes())
    print(f"wrote {path}")


# ---------------------------------------------------------------- title

def letter_title() -> str:
    """Draw the series title onto the final shot; return the titled path."""
    src = Image.open(SHOTS[-1]).convert("RGB")
    w, h = src.size
    titled = src.copy()

    # Soft dark band at the bottom so the title stays readable.
    band = Image.new("RGBA", (w, 340), (0, 0, 0, 0))
    bd = ImageDraw.Draw(band)
    for y in range(340):
        bd.line([(0, y), (w, y)], fill=(8, 4, 24, int(150 * (y / 340) ** 1.5)))
    band_full = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    band_full.paste(band, (0, h - 340))
    titled = Image.alpha_composite(titled.convert("RGBA"),
                                   band_full).convert("RGB")

    draw = ImageDraw.Draw(titled)
    serif = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
    sans = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    title_font = ImageFont.truetype(serif, 92)
    sub_font = ImageFont.truetype(sans, 30)

    def spaced(text, font, fill, y, glow=None, spacing=18):
        # Letter-spaced centred text, with an optional soft glow.
        widths = [draw.textlength(ch, font=font) for ch in text]
        total = sum(widths) + spacing * (len(text) - 1)
        x = (w - total) / 2
        if glow is not None:
            glow_layer = Image.new("RGBA", titled.size, (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_layer)
            gx = x
            for ch, cw in zip(text, widths):
                gd.text((gx, y), ch, font=font, fill=glow)
                gx += cw + spacing
            glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(6))
            titled.paste(Image.alpha_composite(titled.convert("RGBA"),
                                               glow_layer).convert("RGB"), (0, 0))
            fresh = ImageDraw.Draw(titled)
            for ch, cw in zip(text, widths):
                fresh.text((x, y), ch, font=font, fill=fill)
                x += cw + spacing
            return
        for ch, cw in zip(text, widths):
            draw.text((x, y), ch, font=font, fill=fill)
            x += cw + spacing

    spaced("ASTRAL AGE", title_font, (255, 226, 150), h - 300,
           glow=(255, 190, 80, 160))
    spaced("EPISODE 1  ·  THE STARWEAVER WAKES", sub_font,
           (205, 225, 255), h - 185, spacing=6)
    out = os.path.join(HERE, "shot-08-titled.jpg")
    titled.save(out, quality=95)
    print(f"wrote {out}")
    return out


# ---------------------------------------------------------------- render

def run(cmd, **kw):
    print("+ " + " ".join(str(c) for c in cmd))
    subprocess.run(cmd, check=True, **kw)


def render_video(titled_last: str) -> None:
    """Render the 8 slow-zoom segments, concat, mix audio -> video.mp4."""
    imgs = SHOTS[:-1] + [titled_last]
    tmp = tempfile.mkdtemp(prefix="astral-age-")
    try:
        segs = []
        for i, img in enumerate(imgs):
            seg = os.path.join(tmp, f"seg_{i}.mp4")
            run([
                "ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", img,
                "-vf", ("zoompan=z='min(zoom+0.0002,1.03)':d=1:"
                        "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                        f"s={WIDTH}x{HEIGHT}:fps={FPS}"),
                "-t", str(SHOT_SECONDS), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-r", str(FPS), seg,
            ])
            segs.append(seg)
        concat = os.path.join(tmp, "concat.txt")
        with open(concat, "w") as f:
            for seg in segs:
                f.write(f"file '{seg}'\n")
        silent = os.path.join(tmp, "silent.mp4")
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
             "-i", concat, "-c", "copy", silent])
        run([
            "ffmpeg", "-y", "-v", "error", "-i", silent, "-i", AUDIO,
            "-map", "0:v", "-map", "1:a",
            "-af", "afade=t=in:st=0:d=1.5,afade=t=out:st=56:d=4",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart", VIDEO,
        ])
        print(f"wrote {VIDEO}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def build_keyframes() -> None:
    """Build keyframes.jpg with the exact commands from the rules.

    Runs in a scratch directory so the still-*.png files never enter the
    repository; only keyframes.jpg is copied to the repo root.
    """
    tmp = tempfile.mkdtemp(prefix="astral-age-keys-")
    try:
        script = f"""set -e
D=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "{VIDEO}")
for i in 0 1 2 3 4 5 6 7; do
  T=$(awk -v i=$i -v d="$D" 'BEGIN {{ printf "%.3f", (i + 0.5) * d / 8 }}')
  ffmpeg -v error -y -ss "$T" -i "{VIDEO}" -frames:v 1 \\
    -vf "scale=248:441:force_original_aspect_ratio=decrease,pad=248:441:(ow-iw)/2:(oh-ih)/2:black" still-$i.png
done
ffmpeg -v error -y -i still-%d.png -vf "tile=4x2:padding=4:color=black" -frames:v 1 -q:v 3 keyframes.jpg
"""
        subprocess.run(["bash", "-c", script], cwd=tmp, check=True)
        shutil.copyfile(os.path.join(tmp, "keyframes.jpg"), KEYFRAMES)
        print(f"wrote {KEYFRAMES}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    for shot in SHOTS:
        if not os.path.exists(shot):
            sys.exit(f"missing shot image: {shot}")
    synth_soundtrack(AUDIO)
    titled_last = letter_title()
    render_video(titled_last)
    build_keyframes()
    print(VIDEO)


if __name__ == "__main__":
    main()
