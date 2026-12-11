#!/usr/bin/env python3
"""Send the finished video to one Telegram chat. Bots can upload 50 MB per file;
over that, this exits with a clear message instead of failing silently."""
import argparse, os, sys, requests

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True); ap.add_argument("--chat-id", required=True)
    ap.add_argument("--caption", default="")
    a = ap.parse_args()
    size = os.path.getsize(a.file)
    if size > 50*1024*1024:
        print(f"video is {size//1024//1024} MB, over Telegram's 50 MB bot upload limit", file=sys.stderr)
        sys.exit(2)
    tok = os.environ["TELEGRAM_BOT_TOKEN"]
    with open(a.file, "rb") as f:
        r = requests.post(f"https://api.telegram.org/bot{tok}/sendVideo",
                          data={"chat_id": a.chat_id, "caption": a.caption, "supports_streaming": "true"},
                          files={"video": (os.path.basename(a.file), f, "video/mp4")}, timeout=600)
    print(r.status_code, r.text[:300])
    r.raise_for_status()

if __name__ == "__main__":
    main()
