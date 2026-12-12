"""Lift dark clips so a night shot reads as a scene, not a smudge.

A clip whose mean luma sits in the thirties has no mid-tones left at phone
size: it reads as a dark blur with one bright spot. This pass measures each
clip and lifts plus adds contrast on anything below the threshold, and it
refuses a dark clip outright unless it is a card or a still.
"""
import argparse, re, subprocess, sys

DARK_THRESHOLD = 60.0   # mean luma, 0-255; below this a clip counts as dark
LIFT_TARGET = 74.0      # what the lift aims to bring a dark clip up to


def mean_luma(path, fps=2):
    """Average YAVG over the clip, sampled at `fps` frames per second."""
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", path, "-vf",
         f"fps={fps},signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
         "-f", "null", "-"],
        capture_output=True, text=True)
    vals = [float(m) for m in re.findall(r"YAVG=([\d.]+)", p.stderr + p.stdout)]
    return sum(vals) / len(vals) if vals else None


def lift_filter(y, threshold=DARK_THRESHOLD):
    """ffmpeg filter that lifts a dark clip, or None when the clip is fine."""
    if y is None or y >= threshold:
        return None
    d = min(1.0, max(0.0, (threshold - y) / threshold))   # 0..1, how dark
    brightness = round(0.16 * d, 3)
    contrast = round(1 + 0.22 * d, 3)
    gamma = round(1 + 0.30 * d, 3)
    return f"eq=brightness={brightness}:contrast={contrast}:gamma={gamma}"


def usable(path, is_card=False, is_still=False, threshold=DARK_THRESHOLD):
    """May this clip be used? A dark clip only if it is a card or a still."""
    y = mean_luma(path)
    if y is None:
        return False, None, "unreadable"
    if y < threshold and not (is_card or is_still):
        return False, y, f"too dark ({y:.1f} < {threshold}) and not a card or a still"
    return True, y, "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", nargs="+", required=True)
    a = ap.parse_args()
    for f in a.file:
        y = mean_luma(f)
        flt = lift_filter(y)
        print(f"{f}\tmeanY={y:.1f}\t{'no lift' if flt is None else flt}")


if __name__ == "__main__":
    main()
