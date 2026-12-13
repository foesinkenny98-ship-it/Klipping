#!/usr/bin/env python3
"""Klipper: potong klip video YouTube jadi Shorts, Reels, TikTok, dll.

Jalan di GitHub Codespaces atau komputer sendiri.
Butuh: Python 3.10+, ffmpeg, yt-dlp, dan Deno/Node.
"""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "hasil"
UPLOADS = ROOT / "upload"
MAX_UPLOAD = 2 * 1024**3
CODESPACE = os.environ.get("CODESPACE_NAME", "")
CODESPACE_DOMAIN = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "")
PORT = 8000

# id: (lebar, tinggi)
FORMATS = {
    "shorts": (1080, 1920),
    "reels": (1080, 1920),
    "tiktok": (1080, 1920),
    "story": (1080, 1920),
    "feed": (1080, 1350),
    "square": (1080, 1080),
    "landscape": (1920, 1080),
}
FRAMINGS = {"crop", "blur", "pad"}
COLORS = {"white": "&H00FFFFFF", "yellow": "&H0000E5FF", "green": "&H0066FF66"}
SIZES = {"s": 0.05, "m": 0.065, "l": 0.082}
MAX_CLIP_SECONDS = 15 * 60
MAX_CLIPS = 20

JOBS: dict[str, dict] = {}
RENDER_LOCK = threading.Lock()


def video_id(url: str) -> str:
    """Ambil ID video. Hanya menerima link YouTube."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    for prefix in ("www.", "m.", "music."):
        host = host.removeprefix(prefix)
    found = ""
    if host == "youtu.be":
        found = parsed.path.strip("/").split("/")[0]
    elif host == "youtube.com":
        parts = parsed.path.strip("/").split("/")
        if parts[0] == "watch":
            found = parse_qs(parsed.query).get("v", [""])[0]
        elif parts[0] in ("shorts", "live", "embed") and len(parts) > 1:
            found = parts[1]
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", found):
        raise ValueError("Link YouTube tidak dikenali.")
    return found


def ytdlp_base() -> list[str]:
    cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-warnings"]
    for runtime in ("deno", "node"):
        if shutil.which(runtime):
            cmd += ["--js-runtimes", runtime]
    return cmd


def run(cmd: list[str], cwd: Path) -> None:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=3600)
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or proc.stdout).strip().splitlines()[-6:])
        if "not a bot" in tail:
            raise RuntimeError("YouTube menolak download dari server ini. Pakai pilihan "
                               "'file video sendiri' di langkah 1.")
        raise RuntimeError(tail or f"Perintah gagal (kode {proc.returncode})")


# ---------- subtitle ----------

def parse_json3(data: dict) -> list[dict]:
    lines = []
    for event in data.get("events", []):
        text = "".join(seg.get("utf8", "") for seg in event.get("segs") or [])
        text = " ".join(text.split())
        if not text:
            continue
        start = event.get("tStartMs", 0) / 1000
        end = start + event.get("dDurationMs", 2000) / 1000
        lines.append({"start": round(start, 2), "end": round(end, 2), "text": text})
    # Subtitle otomatis YouTube saling tumpang tindih; rapikan.
    for current, following in zip(lines, lines[1:]):
        current["end"] = min(current["end"], following["start"])
    return [line for line in lines if line["end"] > line["start"]]


def fetch_subtitles(vid: str, lang: str) -> list[dict]:
    if lang not in ("id", "en"):
        raise ValueError("Bahasa subtitle tidak didukung.")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        run(ytdlp_base() + [
            "--skip-download", "--write-subs", "--write-auto-subs",
            "--sub-langs", f"{lang},{lang}-orig", "--sub-format", "json3",
            "-o", "sub", f"https://www.youtube.com/watch?v={vid}",
        ], tmp_path)
        files = sorted(tmp_path.glob("*.json3"))
        if not files:
            raise RuntimeError("Video ini tidak punya subtitle untuk bahasa itu.")
        return parse_json3(json.loads(files[0].read_text(encoding="utf-8")))


# ---------- caption ASS ----------

def ass_time(seconds: float) -> str:
    cs = max(0, round(seconds * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def ass_text(text: str) -> str:
    # Buang karakter yang dibaca sebagai perintah ASS.
    text = text.replace("\\", "/").replace("{", "(").replace("}", ")")
    return text.strip().replace("\r", "").replace("\n", "\\N")


def build_ass(width: int, height: int, clip: dict, captions: list[dict], style: dict) -> str:
    base = min(width, height)
    size = round(base * SIZES[style["size"]])
    color = COLORS[style["color"]]
    vertical = height / width > 1.5
    align = {"bottom": 2, "middle": 5, "top": 8}[style["position"]]
    # Format 9:16 butuh jarak lebih besar supaya tidak ketutup tombol aplikasi.
    margin_v = round(height * (0.2 if vertical else 0.07))
    border, outline = (3, round(size * 0.18)) if style["box"] else (1, round(size * 0.09))
    outline_color = "&H50000000" if style["box"] else "&H00000000"
    fmt = ("Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
           "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
           "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")

    def style_line(name, fill, fontsize, alignment, margin):
        return (f"Style: {name},Arial,{fontsize},{fill},{fill},{outline_color},&H00000000,"
                f"-1,0,0,0,100,100,0,0,{border},{outline},0,{alignment},60,60,{margin},1")

    out = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}",
        "WrapStyle: 0", "", "[V4+ Styles]", f"Format: {fmt}",
        style_line("Cap", color, size, align, margin_v),
        style_line("Title", "&H00FFFFFF", round(size * 1.1), 8,
                   round(height * (0.11 if vertical else 0.05))),
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    duration = clip["end"] - clip["start"]
    if clip["title"].strip():
        out.append(f"Dialogue: 1,{ass_time(0)},{ass_time(duration)},Title,,0,0,0,,"
                   f"{ass_text(clip['title'])}")
    # Waktu caption mengacu ke video asli; geser ke waktu klip.
    for cap in captions:
        start = max(cap["start"] - clip["start"], 0)
        end = min(cap["end"] - clip["start"], duration)
        if end > start and cap["text"].strip():
            out.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Cap,,0,0,0,,"
                       f"{ass_text(cap['text'])}")
    return "\n".join(out) + "\n"


# ---------- render ----------

def video_filter(width: int, height: int, framing: str, crop_x: float, ass_file: str) -> str:
    fill = f"scale={width}:{height}:force_original_aspect_ratio=increase"
    fit = (f"scale={width}:{height}:force_original_aspect_ratio=decrease"
           ":force_divisible_by=2")
    if framing == "crop":
        chain = f"[0:v]{fill},crop={width}:{height}:(iw-ow)*{crop_x:.3f}:(ih-oh)/2"
    elif framing == "pad":
        chain = f"[0:v]{fit},pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black"
    else:  # blur
        chain = (f"[0:v]split[a][b];[a]{fill},crop={width}:{height},gblur=sigma=30[bg];"
                 f"[b]{fit}[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")
    return f"{chain},setsar=1,ass={ass_file}[v]"


def render(source: Path, work: Path, target: Path, fmt: str, clip: dict, options: dict,
           seek: float = 0) -> None:
    width, height = FORMATS[fmt]
    ass_name = f"{fmt}.ass"
    (work / ass_name).write_text(
        build_ass(width, height, clip, options["captions"], options["style"]),
        encoding="utf-8")
    run([
        "ffmpeg", "-y", "-loglevel", "error", "-ss", f"{seek:.3f}", "-i", str(source.resolve()),
        "-t", f"{clip['end'] - clip['start']:.3f}",
        "-filter_complex",
        video_filter(width, height, options["framing"], options["cropX"], ass_name),
        "-map", "[v]", "-map", "0:a:0?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
        str(target),
    ], work)


def download_clip(vid: str, clip: dict, work: Path) -> Path:
    run(ytdlp_base() + [
        "-S", "res:1080", "-f", "bv*+ba/b",
        "--download-sections", f"*{clip['start']:.3f}-{clip['end']:.3f}",
        "--force-keyframes-at-cuts", "--merge-output-format", "mkv",
        "-o", "source.%(ext)s", f"https://www.youtube.com/watch?v={vid}",
    ], work)
    files = [p for p in work.glob("source.*") if p.suffix != ".part"]
    if not files:
        raise RuntimeError("Download selesai tapi file tidak ditemukan.")
    return files[0]


def run_job(job_id: str, options: dict) -> None:
    job = JOBS[job_id]
    try:
        with RENDER_LOCK:
            out_dir = OUTPUT / job_id
            out_dir.mkdir(parents=True, exist_ok=True)
            total = len(options["clips"])
            for number, clip in enumerate(options["clips"], 1):
                with tempfile.TemporaryDirectory() as tmp:
                    work = Path(tmp)
                    if options["upload"]:
                        source, seek = UPLOADS / options["upload"], clip["start"]
                    else:
                        job["message"] = f"Mengunduh klip {number}/{total}..."
                        source, seek = download_clip(options["video"], clip, work), 0
                    for fmt in options["formats"]:
                        job["message"] = f"Render klip {number}/{total} ({fmt})..."
                        name = f"klip{number}-{fmt}.mp4"
                        render(source, work, out_dir / name, fmt, clip, options, seek)
                        job["files"].append(name)
        job.update(status="done", message=f"Selesai. Tersimpan di folder hasil/{job_id}")
    except Exception as error:  # tampilkan ke pengguna, jangan diam-diam gagal
        job.update(status="error", message=str(error))


def number(value, low: float, high: float) -> float:
    value = float(value)
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError("Angka di luar batas.")
    return value


def validate(body: dict) -> dict:
    clips = []
    for raw in body.get("clips", [])[:MAX_CLIPS]:
        start = number(raw["start"], 0, 86400)
        end = number(raw["end"], 0, 86400)
        if not 0.5 <= end - start <= MAX_CLIP_SECONDS:
            raise ValueError("Durasi tiap klip harus 0,5 detik sampai 15 menit.")
        clips.append({"start": start, "end": end, "title": str(raw.get("title", ""))[:120]})
    formats = [f for f in FORMATS if f in body.get("formats", [])]
    if not clips or not formats:
        raise ValueError("Pilih minimal satu klip dan satu format.")
    captions = [
        {"start": number(c["start"], 0, 86400), "end": number(c["end"], 0, 86400),
         "text": str(c["text"])[:300]}
        for c in body.get("captions", [])[:5000]
    ]
    style = body.get("style", {})
    framing = body.get("framing", "crop")
    if framing not in FRAMINGS:
        raise ValueError("Mode bingkai tidak dikenal.")
    upload = str(body.get("upload") or "")
    if upload and not (re.fullmatch(r"[0-9a-f]{12}", upload) and (UPLOADS / upload).is_file()):
        raise ValueError("File upload tidak ditemukan, pilih ulang filenya.")
    return {
        "upload": upload,
        "video": "" if upload else video_id(str(body.get("url", ""))),
        "clips": clips, "formats": formats, "captions": captions, "framing": framing,
        "cropX": number(body.get("cropX", 0.5), 0, 1),
        "style": {
            "size": style.get("size") if style.get("size") in SIZES else "m",
            "color": style.get("color") if style.get("color") in COLORS else "white",
            "position": style.get("position")
            if style.get("position") in ("bottom", "middle", "top") else "bottom",
            "box": bool(style.get("box")),
        },
    }


# ---------- server ----------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def local_request(self) -> bool:
        # Cegah situs lain memerintah server lokal ini (CSRF / DNS rebinding).
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origins = {f"http://{h}" for h in hosts}
        if CODESPACE and CODESPACE_DOMAIN:
            forwarded = f"{CODESPACE}-{port}.{CODESPACE_DOMAIN}"
            hosts.add(forwarded)
            origins.add(f"https://{forwarded}")
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or origin in origins)

    def send_json(self, data, status=200):
        payload = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def send_file(self, path: Path, content_type: str, download=False):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(path.stat().st_size))
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        self.end_headers()
        with path.open("rb") as handle:
            shutil.copyfileobj(handle, self.wfile)

    def do_GET(self):
        if not self.local_request():
            return self.send_json({"error": "Ditolak."}, 403)
        path = urlparse(self.path).path
        if path == "/":
            return self.send_file(ROOT / "index.html", "text/html; charset=utf-8")
        if match := re.fullmatch(r"/api/job/([0-9a-f]{12})", path):
            job = JOBS.get(match[1])
            return self.send_json(job or {"error": "Job tidak ada."}, 200 if job else 404)
        if match := re.fullmatch(r"/files/([0-9a-f]{12})/(klip\d+-[a-z]+\.mp4)", path):
            target = OUTPUT / match[1] / match[2]
            if target.is_file():
                return self.send_file(target, "video/mp4", download=True)
        self.send_json({"error": "Tidak ditemukan."}, 404)

    def receive_upload(self):
        length = int(self.headers.get("Content-Length", 0))
        if not 0 < length <= MAX_UPLOAD:
            raise ValueError("Ukuran file maksimal 2 GB.")
        UPLOADS.mkdir(exist_ok=True)
        upload_id = uuid.uuid4().hex[:12]
        target = UPLOADS / upload_id
        with target.open("wb") as handle:
            while length:
                chunk = self.rfile.read(min(length, 1 << 20))
                if not chunk:
                    target.unlink()
                    raise ValueError("Upload terputus.")
                handle.write(chunk)
                length -= len(chunk)
        self.send_json({"upload": upload_id})

    def do_POST(self):
        content_type = self.headers.get("Content-Type", "")
        if self.path == "/api/upload":
            # Tipe ini memaksa browser cek CORS dulu, jadi situs lain tidak bisa upload.
            if not self.local_request() or content_type != "application/octet-stream":
                return self.send_json({"error": "Ditolak."}, 403)
            try:
                return self.receive_upload()
            except Exception as error:
                return self.send_json({"error": str(error)}, 400)
        if not self.local_request() or not content_type.startswith("application/json"):
            return self.send_json({"error": "Ditolak."}, 403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 2_000_000:
                raise ValueError("Data terlalu besar.")
            body = json.loads(self.rfile.read(length))
            if self.path == "/api/subtitles":
                vid = video_id(str(body.get("url", "")))
                return self.send_json({"captions": fetch_subtitles(vid, body.get("lang", "id"))})
            if self.path == "/api/render":
                options = validate(body)
                job_id = uuid.uuid4().hex[:12]
                JOBS[job_id] = {"status": "running", "message": "Antre...", "files": []}
                threading.Thread(target=run_job, args=(job_id, options), daemon=True).start()
                return self.send_json({"job": job_id})
            self.send_json({"error": "Tidak ditemukan."}, 404)
        except Exception as error:
            self.send_json({"error": str(error)}, 400)


def main():
    missing = [tool for tool in ("ffmpeg",) if not shutil.which(tool)]
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        missing.append('yt-dlp (pip install -U "yt-dlp[default]")')
    if missing:
        sys.exit("Belum terpasang: " + ", ".join(missing) + ". Lihat README.md")
    if not (shutil.which("deno") or shutil.which("node")):
        print("Peringatan: Deno/Node tidak ditemukan, download YouTube bisa gagal.")
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        sys.exit(f"Port {PORT} sudah dipakai. Mungkin Klipper sudah jalan.")
    shutil.rmtree(UPLOADS, ignore_errors=True)  # buang upload sesi sebelumnya
    print(f"Klipper jalan di http://localhost:{PORT}  (Ctrl+C untuk berhenti)")
    if CODESPACE:
        print("Di Codespaces: buka tab PORTS, lalu klik ikon bola dunia di port 8000.")
    else:
        webbrowser.open(f"http://localhost:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
