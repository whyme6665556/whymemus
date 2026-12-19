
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
            data = json.load(f)

        return data if isinstance(data, list) else []

    except Exception as e:
        print("Ошибка чтения tracks.json:", e)
        return []


def save_tracks(tracks):
    temp_file = DATA_FILE + ".tmp"

    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(tracks, f, ensure_ascii=False, indent=2)

    os.replace(temp_file, DATA_FILE)


def send_message(chat_id, text):
    if not BOT_TOKEN:
        return

    try:
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": text
            },
            timeout=15
        )
    except Exception as e:
        print("Ошибка отправки сообщения:", e)


def get_audio(message):
    audio = message.get("audio")

    if audio:
        return audio

    document = message.get("document") or {}

    mime = document.get("mime_type", "").lower()
    filename = document.get("file_name", "").lower()

    audio_extensions = (
        ".mp3", ".m4a", ".aac", ".flac",
        ".wav", ".ogg", ".opus", ".wma"
    )

    if mime.startswith("audio/") or filename.endswith(audio_extensions):
        return document

    return None


def save_track(message):
    audio = get_audio(message)

    if not audio:
        return False

    file_id = audio.get("file_id")

    if not file_id:
        return False

    filename = audio.get("file_name", "")
    title = (
        audio.get("title")
        or message.get("caption")
        or filename
        or "неизвестный трек"
    )

    track = {
        "id": str(file_id),
        "title": title,
        "artist": audio.get("performer", "wmm"),
        "duration": audio.get("duration", 0),
        "file_name": filename,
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

    print("Сохранён трек:", title)

    return True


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

    # Новые публикации в канале
    message = update.get("channel_post")

    # Обычные сообщения боту, в том числе пересланные старые песни
    if not message:
        message = update.get("message")

    if not message:
        return jsonify({"ok": True})

    chat = message.get("chat") or {}
    chat_id = message.get("chat_id") or chat.get("id")

    text = (message.get("text") or "").strip()

    if text.startswith("/start"):
        send_message(
            chat_id,
            "Привет! 🎵\n\n"
            "Перешли мне старую песню из канала @wmmsh, "
            "и она добавится в библиотеку WMM Music.\n\n"
            "Новые песни из канала будут добавляться автоматически."
        )
        return jsonify({"ok": True})

    saved = save_track(message)

    # Подтверждение в личке, если пользователь переслал песню
    if saved and chat.get("type") == "private":
        send_message(
            chat_id,
            "🎵 Песня добавлена в библиотеку WMM Music!"
        )

    return jsonify({"ok": True})


@app.route("/api/tracks")
def get_tracks():
    return jsonify(load_tracks())


@app.route("/api/stream/<file_id>")
def stream_track(file_id):
    if not BOT_TOKEN:
        return "Bot token not configured", 500

    info_url = f"https://api.telegram.org/bot{BOT_TOKEN}/getFile"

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

    except Exception as e:
        print("Ошибка стриминга:", e)
        return "Streaming error", 502


@app.route("/api/health")
def health():
    return jsonify({
        "status": "online",
        "tracks": len(load_tracks())
    })


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
