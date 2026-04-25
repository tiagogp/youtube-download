import os
import re
import threading
import unicodedata
import uuid
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_from_directory
import yt_dlp

app = Flask(__name__)

DOWNLOAD_DIR = Path(__file__).parent / "downloads"
DOWNLOAD_DIR.mkdir(exist_ok=True)


def to_kebab(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = name.encode("ascii", "ignore").decode("ascii")
    name = name.lower()
    name = re.sub(r"[^a-z0-9]+", "-", name)
    name = name.strip("-")
    return name

# Track job progress: job_id -> {"status", "progress", "filename", "error"}
jobs: dict[str, dict] = {}


def _progress_hook(job_id: str):
    def hook(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            downloaded = d.get("downloaded_bytes", 0)
            pct = int(downloaded / total * 100) if total else 0
            jobs[job_id]["progress"] = pct
            jobs[job_id]["status"] = "downloading"
        elif d["status"] == "finished":
            jobs[job_id]["status"] = "processing"
    return hook


def _run_download(job_id: str, url: str, fmt: str):
    out_tmpl = str(DOWNLOAD_DIR / "%(title)s.%(ext)s")
    ydl_opts = {
        "outtmpl": out_tmpl,
        "progress_hooks": [_progress_hook(job_id)],
        "quiet": True,
        "no_warnings": True,
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        },
        "extractor_retries": 5,
        "ignoreerrors": False,
    }

    if fmt == "mp3":
        ydl_opts.update({
            "format": "bestaudio/best",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        })
    elif fmt == "mp4-720":
        ydl_opts["format"] = "bestvideo[height<=720]+bestaudio/best[height<=720]"
        ydl_opts["merge_output_format"] = "mp4"
    elif fmt == "mp4-1080":
        ydl_opts["format"] = "bestvideo[height<=1080]+bestaudio/best[height<=1080]"
        ydl_opts["merge_output_format"] = "mp4"
    elif fmt == "mp4-1440":
        ydl_opts["format"] = "bestvideo[height<=1440]+bestaudio/best[height<=1440]"
        ydl_opts["merge_output_format"] = "mp4"
    elif fmt == "mp4-4k":
        ydl_opts["format"] = "bestvideo[height<=2160]+bestaudio/best[height<=2160]"
        ydl_opts["merge_output_format"] = "mp4"
    else:  # best
        ydl_opts["format"] = "bestvideo+bestaudio/best"
        ydl_opts["merge_output_format"] = "mp4"

    for browser in ("safari", "firefox", "chrome", None):
        if browser:
            ydl_opts["cookiesfrombrowser"] = (browser,)
        else:
            ydl_opts.pop("cookiesfrombrowser", None)
        try:
            with yt_dlp.YoutubeDL({**ydl_opts, "quiet": True}) as ydl:
                ydl.extract_info(url, download=False)
            break  # browser cookies work, keep this setting
        except Exception:
            continue

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            # Use the actual path yt-dlp wrote to disk (avoids sanitized-name mismatches)
            downloads = info.get("requested_downloads") or []
            if downloads and downloads[0].get("filepath"):
                filepath = Path(downloads[0]["filepath"])
            else:
                # fallback: newest file in downloads dir
                files = sorted(DOWNLOAD_DIR.iterdir(), key=lambda f: f.stat().st_mtime, reverse=True)
                filepath = files[0] if files else None

            if filepath and filepath.exists():
                kebab_name = to_kebab(filepath.stem) + filepath.suffix
                kebab_path = filepath.parent / kebab_name
                filepath.rename(kebab_path)
                jobs[job_id]["filename"] = kebab_name
                jobs[job_id]["status"] = "done"
                jobs[job_id]["progress"] = 100
            else:
                jobs[job_id]["status"] = "error"
                jobs[job_id]["error"] = "File not found after download"
    except Exception as e:
        jobs[job_id]["status"] = "error"
        jobs[job_id]["error"] = str(e)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/download", methods=["POST"])
def start_download():
    data = request.get_json()
    url = (data or {}).get("url", "").strip()
    fmt = (data or {}).get("format", "mp4")
    if not url:
        return jsonify({"error": "URL is required"}), 400

    job_id = str(uuid.uuid4())
    jobs[job_id] = {"status": "starting", "progress": 0}
    t = threading.Thread(target=_run_download, args=(job_id, url, fmt), daemon=True)
    t.start()
    return jsonify({"job_id": job_id})


@app.route("/status/<job_id>")
def status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404
    return jsonify(job)


@app.route("/file/<path:filename>")
def serve_file(filename: str):
    return send_from_directory(DOWNLOAD_DIR, filename, as_attachment=True)


if __name__ == "__main__":
    app.run(debug=False, host="127.0.0.1", port=8080)
