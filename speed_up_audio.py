#!/usr/bin/env python3
"""
Time-stretch all audio (scenario clips and intros) by one factor, without changing pitch.
The originals are never touched: the result goes into a new folder with the same structure.

    python speed_up_audio.py                       # 1.2x: audio/ -> audio_fast/
    python speed_up_audio.py --factor 1.15         # another speed
    python speed_up_audio.py --factor 1.2 --src audio --dst audio_fast

Needs ffmpeg. Fastest way (no Homebrew build):   pip install imageio-ffmpeg
Or install it yourself:  Mac: brew install ffmpeg      Windows: winget install ffmpeg
Then run the experiment (and the duration check) on the new folder:

    python eeg_pilot.py --participant 1 --audio-dir audio_fast
    python audio_durations.py --audio-dir audio_fast
"""
import argparse
import os
import shutil
import subprocess
import sys

EXTS = (".wav", ".mp3", ".flac", ".ogg", ".m4a")


def atempo_chain(factor):
    """ffmpeg's atempo filter accepts 0.5-2.0 per stage; chain stages for anything outside that."""
    stages = []
    while factor > 2.0:
        stages.append(2.0)
        factor /= 2.0
    while factor < 0.5:
        stages.append(0.5)
        factor /= 0.5
    stages.append(factor)
    return ",".join(f"atempo={s:.6f}" for s in stages)


def find_ffmpeg():
    """ffmpeg on the PATH, or the copy bundled with the imageio-ffmpeg package."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--factor", type=float, default=1.2, help="speed factor (1.2 = 20%% faster)")
    ap.add_argument("--src", default="audio", help="folder with behaviors/ and intros/")
    ap.add_argument("--dst", default="audio_fast", help="new folder (must not exist yet)")
    args = ap.parse_args()

    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        sys.exit("ffmpeg not found. Run:  pip install imageio-ffmpeg   (or brew install ffmpeg), then try again.")
    if not os.path.isdir(args.src):
        sys.exit(f"Source folder not found: {args.src} (run this from the experiment folder)")
    if os.path.exists(args.dst):
        sys.exit(f"{args.dst} already exists. Pick another --dst or delete it, so nothing is overwritten.")
    if not 0.5 <= args.factor <= 2.0:
        sys.exit("Use a factor between 0.5 and 2.0 (speech above about 1.3 starts to sound hurried).")

    filt = atempo_chain(args.factor)
    n = 0
    for root, _dirs, files in os.walk(args.src):
        for f in sorted(files):
            if not f.lower().endswith(EXTS):
                continue
            src = os.path.join(root, f)
            dst = os.path.join(args.dst, os.path.relpath(src, args.src))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            r = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", src, "-filter:a", filt, dst],
                               capture_output=True, text=True)
            if r.returncode != 0:
                sys.exit(f"ffmpeg failed on {src}:\n{r.stderr}")
            n += 1
    print(f"Done: {n} files stretched {args.factor}x into {args.dst}/ (originals untouched).")
    print(f"Next: python audio_durations.py --audio-dir {args.dst}")


if __name__ == "__main__":
    main()