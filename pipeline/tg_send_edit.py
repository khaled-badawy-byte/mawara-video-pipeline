#!/usr/bin/env python3
"""Send the finished edit back with one line saying what the edit did."""
import argparse, json, os, subprocess, urllib.request

CAPTION = "النسخة المعدّلة: {cutaways} قطع B-roll من {sentences} جملة · {out_seconds} ثانية"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True); ap.add_argument("--chat-id", required=True)
    ap.add_argument("--report", default="")
    a = ap.parse_args()
    tok = os.environ["TELEGRAM_BOT_TOKEN"]
    cap = "النسخة المعدّلة جاهزة."
    if a.report and os.path.exists(a.report):
        rep = json.load(open(a.report, encoding="utf-8"))
        cap = CAPTION.format(**rep)
    size = os.path.getsize(a.file)
    # a bot can upload at most 50 MB, so squeeze the edit down before sending
    if size >= 45_000_000:
        small = os.path.join(os.path.dirname(a.file) or ".", "edit_small.mp4")
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", a.file,
               "-vf", "scale=-2:1280", "-c:v", "libx264", "-crf", "31",
               "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k", small]
        subprocess.run(cmd, check=True)
        print("squeezed", size, "->", os.path.getsize(small))
        a.file = small
        size = os.path.getsize(a.file)
    if size >= 48_000_000:
        req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage",
            data=json.dumps({"chat_id": a.chat_id, "text": cap + "\nالملف طلع أكبر من حد تليجرام، خد اللينك من الـartifact: " + os.environ.get("RUN_URL", "")}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            print("sendMessage:", r.status)
        return
    boundary = "----edit"
    parts = []
    for k, v in {"chat_id": a.chat_id, "caption": cap, "supports_streaming": "true"}.items():
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"video\"; filename=\"edit.mp4\"\r\n"
                  "Content-Type: video/mp4\r\n\r\n").encode())
    body = b"".join(parts) + open(a.file, "rb").read() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendVideo", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        out = json.load(r)
        print("sendVideo:", r.status, "ok" if out.get("ok") else out)

if __name__ == "__main__":
    main()
