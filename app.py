import os
import re
import secrets
import signal
import shutil
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, request, Response, jsonify, send_file, abort, render_template

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4096
BASE = Path("/opt/music-cutter")
ROOT = BASE / "jobs"
PASSWORD = os.environ["CUTTER_PASSWORD"]
JOBS = {}
LOCK = threading.Lock()
POOL = ThreadPoolExecutor(max_workers=1)
TTL = 86400

@app.before_request
def auth():
    a = request.authorization
    if not a or a.type != "basic" or not secrets.compare_digest((a.username or "").encode(), b"admin") or not secrets.compare_digest((a.password or "").encode(), PASSWORD.encode()):
        return Response("Authentication required", 401, {"WWW-Authenticate": 'Basic realm="Music Cutter"'})

@app.after_request
def headers(r):
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["X-Frame-Options"] = "DENY"
    return r

def canonical(raw):
    u = urlsplit(raw.strip())
    host = u.netloc.lower()
    if u.scheme != "https" or host not in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"}:
        raise ValueError("لینک HTTPS معتبر یوتیوب را وارد کنید.")
    if host == "youtu.be":
        vid = u.path.strip("/")
    elif u.path == "/watch":
        vid = parse_qs(u.query).get("v", [""])[0]
    elif u.path.startswith(("/shorts/", "/live/")):
        vid = u.path.split("/")[2]
    else:
        vid = ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        raise ValueError("شناسه ویدیو معتبر نیست.")
    return "https://www.youtube.com/watch?v=" + vid

def seconds(s):
    if not re.fullmatch(r"[0-9]{1,3}:[0-5][0-9]:[0-5][0-9]", s):
        raise ValueError("زمان باید به صورت HH:MM:SS باشد.")
    h, m, s = map(int, s.split(":"))
    return h * 3600 + m * 60 + s

def update(j, **kw):
    with LOCK:
        JOBS[j].update(kw)

def sweep():
    for p in ROOT.iterdir():
        if p.is_dir() and re.fullmatch(r"[a-f0-9]{32}", p.name) and JOBS.get(p.name, {}).get("state") != "running" and time.time() - p.stat().st_mtime > TTL:
            shutil.rmtree(p, ignore_errors=True)
            JOBS.pop(p.name, None)

def worker(j, url, start, end):
    path = ROOT / j
    try:
        if shutil.disk_usage(ROOT).free < 512 * 1024 * 1024:
            raise RuntimeError("فضای آزاد سرور کمتر از ۵۱۲ مگابایت است.")
        cmd = [str(BASE / "venv/bin/yt-dlp"), "--ignore-config", "--no-playlist", "--no-cache-dir", "--no-progress", "--socket-timeout", "20", "--retries", "2", "--fragment-retries", "2", "--js-runtimes", "deno:" + str(BASE / "deno/bin/deno"), "-f", "bestaudio", "--download-sections", f"*{start}-{end}", "--force-keyframes-at-cuts", "-x", "--audio-format", "mp3", "--audio-quality", "320K", "-o", str(path / "music.%(ext)s"), "--", url]
        with (path / "job.log").open("wb") as log:
            proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                rc = proc.wait(timeout=900)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                raise RuntimeError("مهلت دانلود تمام شد.")
        if rc or not (path / "music.mp3").is_file():
            lines = (path / "job.log").read_text(errors="replace").splitlines()
            raise RuntimeError(next((x for x in reversed(lines) if "ERROR:" in x), "دانلود ناموفق بود.")[:700])
        for p in path.iterdir():
            if p.name not in {"music.mp3", "job.log"} and p.is_file():
                p.unlink()
        update(j, state="done")
    except Exception as e:
        for p in path.iterdir():
            if p.name != "job.log" and p.is_file():
                p.unlink()
        update(j, state="error", error=str(e)[:700])

@app.get("/")
def index():
    return render_template("index.html")

@app.post("/jobs")
def create():
    if not request.is_json:
        return jsonify(error="Invalid request"), 415
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Invalid request"), 400
    try:
        url = canonical(str(data.get("url", "")))
        start = seconds(str(data.get("start", "")))
        end = seconds(str(data.get("end", "")))
        if not 0 <= start < end or end - start > 1800:
            raise ValueError("بازه باید مثبت و حداکثر ۳۰ دقیقه باشد.")
    except ValueError as e:
        return jsonify(error=str(e)), 400
    with LOCK:
        sweep()
        if any(v["state"] == "running" for v in JOBS.values()):
            return jsonify(error="یک دانلود در حال انجام است."), 409
        j = secrets.token_hex(16)
        (ROOT / j).mkdir(mode=0o700)
        JOBS[j] = {"state": "running"}
    POOL.submit(worker, j, url, start, end)
    return jsonify(id=j), 202

@app.get("/jobs/<j>")
def status(j):
    if not re.fullmatch(r"[a-f0-9]{32}", j):
        abort(404)
    with LOCK:
        sweep()
        job = JOBS.get(j)
        if job:
            return jsonify(job)
    if (ROOT / j / "music.mp3").is_file():
        return jsonify(state="done")
    abort(404)

@app.get("/download/<j>")
def download(j):
    if not re.fullmatch(r"[a-f0-9]{32}", j):
        abort(404)
    with LOCK:
        sweep()
        if JOBS.get(j, {}).get("state") in ("running", "error"):
            abort(404)
        p = ROOT / j / "music.mp3"
        if not p.is_file():
            abort(404)
        return send_file(p, as_attachment=True, download_name="music.mp3", mimetype="audio/mpeg")
