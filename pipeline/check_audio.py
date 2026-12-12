"""Fail if a finished master has no audible narration.

A video that reaches the channel with no audio is the worst failure this
pipeline can produce, and it happened twice (OneCoin, Hatton Garden): the
master was written video-only and the narration sat beside it as a separate
audio.m4a. This gate runs on the file that is about to be delivered.
"""
import argparse, json, re, subprocess, sys


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
        capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def mean_volume(path):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-af", "volumedetect",
                        "-f", "null", "-"], capture_output=True, text=True)
    m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", p.stderr)
    return float(m.group(1)) if m else None


def assert_audible(path, min_mean_db=-45.0, max_gap=2.0):
    """Raise SystemExit unless `path` carries audible narration matching the picture."""
    info = probe(path)
    v = [s for s in info["streams"] if s["codec_type"] == "video"]
    au = [s for s in info["streams"] if s["codec_type"] == "audio"]
    if not v:
        raise SystemExit(f"FAIL {path}: no video stream")
    if not au:
        raise SystemExit(f"FAIL {path}: no audio stream at all - the narration never got muxed in")
    vd = float(v[0].get("duration") or info["format"]["duration"])
    ad = float(au[0].get("duration") or info["format"]["duration"])
    if abs(vd - ad) > max_gap:
        raise SystemExit(f"FAIL {path}: audio is {ad:.1f}s against {vd:.1f}s of picture")
    mv = mean_volume(path)
    if mv is None:
        raise SystemExit(f"FAIL {path}: could not measure audio level")
    if mv <= min_mean_db:
        raise SystemExit(f"FAIL {path}: audio is silent (mean {mv} dB, floor {min_mean_db} dB)")
    print(f"OK {path}: audio {ad:.1f}s / video {vd:.1f}s, mean {mv} dB")
    return mv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--min-mean-db", type=float, default=-45.0)
    ap.add_argument("--max-gap", type=float, default=2.0,
                    help="allowed difference in seconds between video and audio")
    a = ap.parse_args()

    info = probe(a.file)
    v = [s for s in info["streams"] if s["codec_type"] == "video"]
    au = [s for s in info["streams"] if s["codec_type"] == "audio"]
    if not v:
        sys.exit(f"FAIL {a.file}: no video stream")
    if not au:
        sys.exit(f"FAIL {a.file}: no audio stream at all - the narration never got muxed in")

    vd = float(v[0].get("duration") or info["format"]["duration"])
    ad = float(au[0].get("duration") or info["format"]["duration"])
    if abs(vd - ad) > a.max_gap:
        sys.exit(f"FAIL {a.file}: audio is {ad:.1f}s against {vd:.1f}s of picture")

    mv = mean_volume(a.file)
    if mv is None:
        sys.exit(f"FAIL {a.file}: could not measure audio level")
    if mv <= a.min_mean_db:
        sys.exit(f"FAIL {a.file}: audio is silent (mean {mv} dB, floor {a.min_mean_db} dB)")

    print(f"OK {a.file}: audio {ad:.1f}s / video {vd:.1f}s, mean {mv} dB")


if __name__ == "__main__":
    main()
