
import os
import json
import threading
import requests

from flask import Flask, request, jsonify, Response

app = Flask(__name__)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")

DATA_FILE = "tracks.json"
lock = threading.Lock()


def load_tracks():
    if not os.path.exists(DATA_FILE):
        return []

    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_tracks(tracks):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(tracks, f, ensure_ascii=False, indent=2)


@app.route("/")
def home():
    return "WMM Music Server is running!"


@app.route("/webhook", methods=["POST"])
def webhook():
    if not WEBHOOK_SECRET:
        return "Server secret not configured", 500

    secret = request.headers.get(
        "X-Telegram-Bot-Api-Secret-Token", ""
    )

    if secret != WEBHOOK_SECRET:
        return "Forbidden", 403

    update = request.get_json(silent=True) or {}

    message = update.get("channel_post")

    if not message:
        return jsonify({"ok": True})

    audio = message.get("audio")

    if not audio:
        document = message.get("document") or {}

        if document.get("mime_type", "").startswith("audio/"):
            audio = document

    if not audio:
        return jsonify({"ok": True})

    title = (
        audio.get("title")
        or message.get("caption")
        or audio.get("file_name")
        or "неизвестный трек"
    )

    track = {
        "id": str(audio["file_id"]),
        "title": title,
        "artist": audio.get("performer", "wmm"),
        "duration": audio.get("duration", 0),
        "file_name": audio.get("file_name", ""),
        "message_id": message.get("message_id", 0),
        "date": message.get("date", 0)
    }

    with lock:
        tracks = load_tracks()

        tracks = [
            t for t in tracks
            if t.get("id") != track["id"]
        ]

        tracks.insert(0, track)

        tracks = tracks[:500]

        save_tracks(tracks)

    return jsonify({"ok": True})


@app.route("/api/tracks")
def get_tracks():
    return jsonify(load_tracks())


@app.route("/api/stream/<file_id>")
def stream_track(file_id):
    if not BOT_TOKEN:
        return "Bot token not configured", 500

    info_url = (
        f"https://api.telegram.org/bot{BOT_TOKEN}/getFile"
    )

    try:
        info = requests.get(
            info_url,
            params={"file_id": file_id},
            timeout=20
        ).json()

        if not info.get("ok"):
            return "Telegram file not found", 404

        file_path = info["result"]["file_path"]

        file_url = (
            f"https://api.telegram.org/file/bot"
            f"{BOT_TOKEN}/{file_path}"
        )

        headers = {}

        if request.headers.get("Range"):
            headers["Range"] = request.headers["Range"]

        upstream = requests.get(
            file_url,
            headers=headers,
            stream=True,
            timeout=30
        )

        response_headers = {}

        for header in (
            "Content-Type",
            "Content-Length",
            "Content-Range",
            "Accept-Ranges"
        ):
            if header in upstream.headers:
                response_headers[header] = upstream.headers[header]

        return Response(
            upstream.iter_content(chunk_size=64 * 1024),
            status=upstream.status_code,
            headers=response_headers
        )

    except Exception:
        return "Streaming error", 502


@app.route("/api/health")
def health():
    return jsonify({
        "status": "online",
        "tracks": len(load_tracks())
    })
