#!/usr/bin/env python3
"""Send the finished video to one Telegram chat. Bots can upload 50 MB per file,
so anything bigger is re-encoded down to fit before sending."""
import argparse, os, subprocess, sys, requests

LIMIT = 49 * 1024 * 1024

def duration(path):
    out = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=nw=1:nk=1",path],
                         capture_output=True, text=True).stdout.strip()
    try: return float(out)
    except ValueError: return 0.0

def fit(path):
    """Return a path whose size is under the Telegram bot limit."""
    if os.path.getsize(path) <= LIMIT:
        return path
    dur = duration(path) or 60.0
    dest = "/tmp/telegram_" + os.path.basename(path)
    kbps = int((44 * 8 * 1024 * 1024) / dur / 1000)
    for attempt in range(3):
        vk = max(900, kbps - 128 - attempt * 400)
        subprocess.run(["ffmpeg","-v","error","-y","-i",path,"-c:v","libx264","-preset","veryfast",
                        "-b:v",f"{vk}k","-maxrate",f"{int(vk*1.3)}k","-bufsize",f"{int(vk*2)}k",
                        "-pix_fmt","yuv420p","-c:a","aac","-b:a","128k","-movflags","+faststart",dest],
                       check=True)
        size = os.path.getsize(dest)
        print(f"delivery copy {size//1024//1024} MB ({vk} kbps video, {dur:.0f}s)")
        if size <= LIMIT:
            return dest
    raise SystemExit("could not compress the video under Telegram's 50 MB limit")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True); ap.add_argument("--chat-id", required=True)
    ap.add_argument("--caption", default="")
    a = ap.parse_args()
    send = fit(a.file)
    tok = os.environ["TELEGRAM_BOT_TOKEN"]
    with open(send, "rb") as f:
        r = requests.post(f"https://api.telegram.org/bot{tok}/sendVideo",
                          data={"chat_id": a.chat_id, "caption": a.caption, "supports_streaming": "true"},
                          files={"video": (os.path.basename(a.file), f, "video/mp4")}, timeout=600)
    print(r.status_code, r.text[:300])
    r.raise_for_status()

if __name__ == "__main__":
    main()
