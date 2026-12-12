#!/usr/bin/env python3
"""Turn a still photograph into a shot the renderer can cut like any other.

The renderer already pans and pushes across whatever clip it is given, so a
still only has to become a plain video of the right shape and it inherits the
same camera motion as the rest of the film.

Portrait or square archival photographs are fitted with a blurred fill rather
than cropped to 16:9, because cropping a 1970 press photograph to a letterbox
usually cuts the person out of it.
"""
import argparse, os, subprocess, sys

W, H = 1920, 1080


def still_to_clip(src, dest, seconds=10.0, fps=25):
    vf = (
        f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
        f"gblur=sigma=28,eq=brightness=-0.12[bg];"
        f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p"
    )
    cmd = ["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", src, "-t", f"{seconds}",
           "-filter_complex", vf, "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "20", "-pix_fmt", "yuv420p", dest]
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stills", required=True, help="directory of still*.jpg")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--seconds", type=float, default=10.0)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    made = 0
    for name in sorted(os.listdir(a.stills)):
        if not name.lower().endswith((".jpg", ".jpeg", ".png")):
            continue
        digits = "".join(ch for ch in name if ch.isdigit())
        if not digits:
            continue
        idx = int(digits)
        dest = os.path.join(a.outdir, f"s{idx:02d}.mp4")
        still_to_clip(os.path.join(a.stills, name), dest, a.seconds)
        made += 1
        print(f"scene {idx:02d}: {name} -> {os.path.basename(dest)}")
    print(f"{made} stills became shots")


if __name__ == "__main__":
    main()
