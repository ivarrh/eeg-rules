#!/usr/bin/env python3
"""
Report the duration of every scenario audio clip, by condition and by scene.
Run from the experiment folder (needs eeg_pilot.py and the stimuli CSV next to it):

    python audio_durations.py
    python audio_durations.py --stim stimuli_es_with_audio.csv
    python audio_durations.py --audio-dir audio_fast        # check the sped-up clips

Writes audio_durations.csv (one row per scenario) next to this script.
Only the standard library is needed for .wav files (soundfile is used for other formats).
"""
import argparse
import csv
import os
import statistics as st
import wave

import eeg_pilot
from eeg_pilot import load_stimuli, resolve_behavior, find_intros


def duration(path):
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError):
        import soundfile as sf
        info = sf.info(path)
        return info.frames / float(info.samplerate)


def summary(values):
    return (f"n={len(values):3d}  mean={st.mean(values):5.2f}s  sd={st.pstdev(values):4.2f}  "
            f"min={min(values):5.2f}  max={max(values):5.2f}")


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("--stim", default=os.path.join(here, "stimuli_es_with_audio.csv"))
    ap.add_argument("--audio-dir", default="audio", help="folder with behaviors/ and intros/ (e.g. audio_fast)")
    args = ap.parse_args()
    eeg_pilot.AUDIO_DIR = args.audio_dir

    stim = load_stimuli(args.stim)
    base = os.path.dirname(os.path.abspath(args.stim))
    rows, missing = [], []
    for r in stim:
        p = resolve_behavior(base, r["audio_file"])
        if p is None:
            missing.append(r["audio_file"])
            continue
        rows.append(dict(scene=r["scene"], condition=r["condition"], item=r["item"],
                         audio_file=r["audio_file"], duration=round(duration(p), 4)))
    if missing:
        print(f"WARNING: {len(missing)} files not found, e.g. {missing[:3]}")
    if not rows:
        raise SystemExit("no audio files found")

    print(f"\nAll scenarios: {summary([r['duration'] for r in rows])}")
    print("\nBy condition (core = letter+purpose violated, off = neither, over = letter only, under = purpose only):")
    conds = ["core", "off", "over", "under"]
    means = {}
    for c in conds:
        v = [r["duration"] for r in rows if r["condition"] == c]
        if v:
            means[c] = st.mean(v)
            print(f"  {c:6s} {summary(v)}")
    if len(means) > 1:
        print(f"  largest difference between condition means: {1000 * (max(means.values()) - min(means.values())):.0f} ms")
    print("\nBy scene:")
    for s in sorted({r["scene"] for r in rows}):
        print(f"  {s:14s} {summary([r['duration'] for r in rows if r['scene'] == s])}")
    print("\nScene x condition means (s):")
    scenes = sorted({r["scene"] for r in rows})
    print("  " + " " * 14 + "".join(f"{c:>8s}" for c in conds))
    for s in scenes:
        cells = []
        for c in conds:
            v = [r["duration"] for r in rows if r["scene"] == s and r["condition"] == c]
            cells.append(f"{st.mean(v):8.2f}" if v else f"{'-':>8s}")
        print(f"  {s:14s}" + "".join(cells))

    print("\nIntro narration (origin + rule), total seconds per scene:")
    for s in scenes:
        files = find_intros(base, s)
        if files:
            print(f"  {s:14s} {sum(duration(f) for f in files):5.1f}s  ({len(files)} files)")
        else:
            print(f"  {s:14s} none found")

    out = os.path.join(here, "audio_durations.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()