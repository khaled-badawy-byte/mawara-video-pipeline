#!/usr/bin/env python3
"""Pull the video a person sent the bot, using the bot token on the runner."""
import argparse, json, os, urllib.request

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file-id", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args()
    tok = os.environ["TELEGRAM_BOT_TOKEN"]
    info = json.load(urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/getFile?file_id={a.file_id}"))
    if not info.get("ok"):
        raise SystemExit(f"telegram refused the file: {info}")
    path = info["result"]["file_path"]
    print("telegram file:", path)
    with urllib.request.urlopen(f"https://api.telegram.org/file/bot{tok}/{path}") as r, open(a.out, "wb") as f:
        f.write(r.read())
    print("bytes:", os.path.getsize(a.out))

if __name__ == "__main__":
    main()
