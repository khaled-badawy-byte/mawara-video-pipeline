#!/usr/bin/env python3
"""Stitch rendered chunk videos, in order, into the finished episode."""
import argparse, os, subprocess, sys


def dur(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", p], capture_output=True, text=True)
    return float(out.stdout.strip() or 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks", nargs="+", required=True, help="chunk mp4s in order")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    for p in a.chunks:
        if not os.path.exists(p):
            sys.exit(f"missing chunk: {p}")
    listing = os.path.join(os.path.dirname(a.out) or ".", "concat.txt")
    with open(listing, "w", encoding="utf-8") as f:
        for p in a.chunks:
            f.write(f"file '{os.path.abspath(p)}'\n")
    # copy when every chunk came from the same pipeline; re-encode only if that fails
    copy = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0",
                           "-i", listing, "-c", "copy", a.out],
                          capture_output=True, text=True)
    if copy.returncode != 0 or dur(a.out) < 1:
        print("stream copy failed, re-encoding:", copy.stderr[-300:], file=sys.stderr)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing,
                        "-c:v", "libx264", "-crf", "20", "-preset", "veryfast",
                        "-c:a", "aac", "-b:a", "128k", a.out], check=True)
    want = sum(dur(p) for p in a.chunks)
    got = dur(a.out)
    print(f"episode: {len(a.chunks)} chunks, {got:.1f}s (sum of chunks {want:.1f}s) -> {a.out}")
    if abs(got - want) > 1.0:
        sys.exit(f"duration mismatch: {got:.1f}s vs {want:.1f}s")
    from check_audio import assert_audible
    assert_audible(a.out)


if __name__ == "__main__":
    main()
