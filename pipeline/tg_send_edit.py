#!/usr/bin/env python3
"""Send the finished edit back with one line saying what the edit did."""
import argparse, json, os, urllib.request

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
    if size >= 48_000_000:
        req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage",
            data=json.dumps({"chat_id": a.chat_id, "text": cap + "\nالملف كبير للتحميل هنا، هبعته على مراحل."}).encode(),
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
