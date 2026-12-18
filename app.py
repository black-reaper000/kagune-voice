"""Local-only Kagune UI and audio API."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from urllib.parse import unquote
import uuid
import webbrowser

import torch
from audio_engine import Engine, devices, controls, DEVICE
from download import ROOT
from retrieval import rows
from voices import LIBRARY, load_generator

PORT = 17861
HOST = f"127.0.0.1:{PORT}"
URL = "http://" + HOST
engine = Engine()
last_seen = time.monotonic()
BUILTINS = [
    dict(key="studio", name="Anteiku", type="RVC v2", rate=40000, speakers=109, f0=True),
    dict(key="low", name="Reaper", type="Deep bass", pitch=-6),
    dict(key="high", name="Rabbit", type="High pitch", pitch=7),
    dict(key="robot", name="Clown", type="Ring modulator", pitch=-2),
    dict(key="clean", name="Human", type="Direct mix", pitch=0),
]


def library():
    items = []
    for file in LIBRARY.glob("*/info.json"):
        if len(file.parent.name) == 32 and (file.parent/"voice.pth").is_file():
            items.append(json.loads(file.read_text(encoding="utf8")))
    return BUILTINS + sorted(items, key=lambda v: v["name"].lower())


def copy_bytes(source, path, count):
    with path.open("wb") as target:
        while count:
            chunk = source.read(min(count, 1024**2))
            if not chunk:
                raise ValueError("Upload interrupted.")
            target.write(chunk)
            count -= len(chunk)


def import_voice(stream, total, model_size, name):
    if not 0 < model_size <= 400*1024**2 or not 0 <= total-model_size <= 1024**3:
        raise ValueError("Choose a .pth up to 400 MB and optional .index up to 1 GB.")
    key = uuid.uuid4().hex
    stage = Path(tempfile.mkdtemp(prefix="stage-", dir=LIBRARY))
    try:
        copy_bytes(stream, stage/"voice.pth", model_size)
        if total > model_size:
            copy_bytes(stream, stage/"voice.index", total-model_size)
        _, meta = load_generator(stage/"voice.pth")
        if total > model_size:
            rows(stage/"voice.index", meta["dim"])
        item = dict(key=key, name=name.strip()[:64] or "My voice", type="RVC "+meta["version"],
                    custom=True, index=total > model_size, **meta)
        (stage/"info.json").write_text(json.dumps(item), encoding="utf8")
        stage.rename(LIBRARY/key)
        return item
    finally:
        if stage.exists():
            shutil.rmtree(stage)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body, mime="application/json", code=200):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; media-src blob:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        return self.headers.get("Host") == HOST and self.headers.get("Origin", URL) == URL

    def do_GET(self):
        global last_seen
        if not self.allowed():
            return self.send({}, code=403)
        if self.path == "/state":
            last_seen = time.monotonic()
            return self.send(dict(**engine.stats, live=engine.running(), busy=engine.busy,
                                  error=engine.error))
        if self.path == "/info":
            return self.send(dict(gpu=torch.cuda.get_device_name() if DEVICE=="cuda" else "CPU",
                                  devices=devices(), voices=library()))
        files = {"/": ("index.html", "text/html; charset=utf-8"),
                 "/ui.js": ("ui.js", "text/javascript"), "/style.css": ("style.css", "text/css"),
                 "/kagune.png": ("kagune.png", "image/png"),
                 "/mark.svg": ("mark.svg", "image/svg+xml"),
                 "/favicon.ico": ("Kagune.ico", "image/x-icon")}
        if self.path not in files:
            return self.send({}, code=404)
        path, mime = files[self.path]
        self.send((ROOT/"web"/path).read_bytes(), mime)

    def do_POST(self):
        global last_seen
        if not self.allowed() or self.headers.get("Origin") != URL:
            return self.send({}, code=403)
        last_seen = time.monotonic()
        length = int(self.headers.get("Content-Length", 0))
        try:
            if self.path == "/stop":
                engine.stop()
                return self.send({})
            if self.path == "/controls":
                engine.params = controls(json.loads(self.rfile.read(min(length, 4096))))
                return self.send({})
            if not engine.lock.acquire(blocking=False):
                return self.send(dict(error="Please wait for processing to finish."), code=409)
            try:
                if engine.running():
                    raise ValueError("Stop live conversion first.")
                engine.error = ""
                if self.path == "/import":
                    engine.busy = "Checking voice"
                    name = unquote(self.headers.get("X-Name", "My voice"))
                    return self.send(import_voice(self.rfile, length, int(self.headers["X-Size"]), name))
                settings = json.loads(self.headers.get("X-Settings", "{}"))
                key = settings.get("key")
                item = next((v for v in library() if v["key"] == key), None)
                if not item:
                    raise ValueError("Select a voice from the library.")
                if self.path == "/remove" and item.get("custom"):
                    # Keep recoverable local copies without touching the original.
                    archive = LIBRARY/"archive"
                    archive.mkdir(exist_ok=True)
                    (LIBRARY/key).rename(archive/key)
                    if engine.loaded == key:
                        engine.loaded = engine.net = None
                    return self.send({})
                engine.busy = "Preparing voice"
                if self.path == "/start":
                    engine.start(key, settings)
                    return self.send({})
                if self.path == "/convert" and 0 < length <= 100*1024**2:
                    return self.send(engine.convert(key, controls(settings), self.rfile.read(length)), "audio/wav")
                raise ValueError("Choose an audio file up to 100 MB.")
            finally:
                engine.busy = ""
                engine.lock.release()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            traceback.print_exc()
            self.send(dict(error=str(e)[:320] or "Operation failed."), code=400)


def launch():
    edge = Path(os.environ.get("ProgramFiles(x86)", ""))/"Microsoft/Edge/Application/msedge.exe"
    if edge.exists():
        subprocess.Popen([str(edge), "--app="+URL, "--window-size=1220,860"])
    else:
        webbrowser.open(URL)


def watchdog(server):
    while True:
        time.sleep(5)
        if time.monotonic()-last_seen > 100 and not engine.busy:
            engine.stop()
            server.shutdown()
            break


def main(ready=None):
    global last_seen
    last_seen = time.monotonic()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as e:
        if getattr(e, "winerror", None) != 10048:
            raise
        import urllib.request
        with urllib.request.urlopen(URL+"/state", timeout=2) as response:
            if "live" not in json.load(response):
                raise RuntimeError("Another application is using port 17861.")
            launch()
            if ready:
                ready()
        sys.exit()
    if "--server" not in sys.argv:
        if "--resume" not in sys.argv:
            launch()
        threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    try:
        if ready:
            ready()
        print(URL, flush=True)
        server.serve_forever()
    finally:
        engine.stop()
        server.server_close()


if __name__ == "__main__":
    main()
