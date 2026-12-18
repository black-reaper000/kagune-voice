"""First-run bootstrap for the Windows distribution. Uses only stdlib until ready."""
import ctypes
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import sys
import time
import traceback
import urllib.error
import urllib.request
import zipfile

from download import ROOT, DATA, ASSETS, FILES, valid

CACHE = DATA / "cache"
LOCK = (ROOT/"wheels.json").read_bytes()
PACKAGES = json.loads(LOCK)
MODEL_SIZES = {"hubert_base.pt": 189507909, "rmvpe.pt": 181184272,
               "pretrained_v2/f0G40k.pth": 73106273}
CHANNEL = sys.stdout
TEST = "--self-test" in sys.argv


def progress(pct, text):
    print(f"{int(pct)}|{text}", file=CHANNEL, flush=True)


def gpu_available():
    if "--cpu" in sys.argv:
        return False
    try:
        driver = ctypes.WinDLL(str(Path(os.environ["SystemRoot"])/"System32"/"nvcuda.dll"))
        count, version = ctypes.c_int(), ctypes.c_int()
        return (driver.cuInit(0) == 0 and driver.cuDeviceGetCount(ctypes.byref(count)) == 0
                and count.value > 0 and driver.cuDriverGetVersion(ctypes.byref(version)) == 0
                and version.value >= 12000)
    except (OSError, AttributeError):
        return False


def fetch(info, name, update):
    size, sha = info["size"], info["sha256"]
    target = CACHE / (sha+".part")
    for attempt in range(4):
        have = target.stat().st_size if target.is_file() else 0
        try:
            if have < size:
                update(have, f"Downloading {name}")
                request = urllib.request.Request(info["url"], headers={"User-Agent":"Kagune/1.0"})
                if have:
                    request.add_header("Range", f"bytes={have}-")
                with urllib.request.urlopen(request, timeout=75) as response:
                    if response.status == 206:
                        if not response.headers.get("Content-Range", "").startswith(f"bytes {have}-"):
                            target.unlink(missing_ok=True)
                            raise OSError("Unexpected download offset")
                    else:
                        have = 0
                    last = 0
                    with target.open("ab" if have else "wb") as stream:
                        while chunk := response.read(1024**2):
                            have += len(chunk)
                            if have > size:
                                raise OSError("Unexpected download size")
                            stream.write(chunk)
                            if time.monotonic()-last > .18:
                                update(have, f"{name}   {have/1e6:.1f} / {size/1e6:.1f} MB")
                                last = time.monotonic()
            if have < size:
                raise OSError("Incomplete download")
            update(size, f"Checking {name}")
            if have == size and valid(target, sha):
                return target
            target.unlink(missing_ok=True)
            raise OSError(f"Checksum failed for {name}")
        except urllib.error.HTTPError as error:
            if error.code in (403, 416):
                target.unlink(missing_ok=True)
            if attempt == 3:
                raise RuntimeError(f"Could not download {name} (HTTP {error.code}). Check your internet connection and reopen Kagune.") from error
        except (OSError, http.client.HTTPException) as error:
            if attempt == 3:
                raise RuntimeError(f"Could not download {name}. {error}") from error
        update(0, f"Retrying {name}")
        time.sleep(2**attempt)


def unpack(wheel, folder, report):
    # The manifest includes only standard, unpackable Python wheels. Archive
    # data and sizes have been checked against the pinned upstream SHA-256.
    with zipfile.ZipFile(wheel) as z:
        total = sum(f.file_size for f in z.infolist())
        done = 0
        last = 0
        for entry in z.infolist():
            parts = Path(entry.filename).parts
            if not parts or entry.is_dir():
                continue
            if parts[0].endswith(".data") and len(parts)>2 and parts[1] in ("purelib","platlib"):
                parts = parts[2:]
            path = folder.joinpath(*parts)
            if not path.is_relative_to(folder) or ".." in parts:
                raise ValueError("Invalid path in wheel")
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open(entry) as src, path.open("wb") as dst:
                while data := src.read(1024**2):
                    dst.write(data)
                    done += len(data)
                    if time.monotonic()-last > .25:
                        report(done/total)
                        last = time.monotonic()


def prepare(mode):
    CACHE.mkdir(exist_ok=True)
    ASSETS.mkdir(exist_ok=True)
    engine = "NVIDIA CUDA" if mode == "cuda" else "CPU"
    wheels = PACKAGES["common"]+[PACKAGES[mode]]
    packages = DATA / ("packages-"+hashlib.sha256(LOCK).hexdigest()[:12]+"-"+mode)
    if not packages.is_dir():
        stage = packages.with_suffix(".partial")
        stage.mkdir(exist_ok=True)
        needed = 0
        for i, info in enumerate(wheels):
            if (stage/(info["sha256"]+".done")).is_file():
                continue
            cached = CACHE/(info["sha256"]+".part")
            remaining = info["size"]-(cached.stat().st_size if cached.exists() else 0)
            needed += max(0,remaining) + info["size"]*1.8
        if shutil.disk_usage(DATA).free < needed+600_000_000:
            raise OSError(f"Free up at least {(needed+600_000_000)/1e9:.1f} GB on the Windows drive, then reopen Kagune.")
        for i, info in enumerate(wheels):
            marker = stage/(info["sha256"]+".done")
            if marker.exists():
                continue
            torch = info is wheels[-1]
            name = engine+" engine" if torch else info["url"].split("/")[-1].split("-")[0]
            start, span = (18, 61) if torch else (3+i, 1)
            file = fetch(info, name, lambda n, text: progress(start+span*.68*n/info["size"], text))
            progress(start+span*.68, "Unpacking "+name)
            unpack(file, stage, lambda ratio: progress(start+span*(.68+.32*ratio),
                                                        f"Unpacking {name}   {ratio:.0%}"))
            marker.touch()
            file.unlink(missing_ok=True)
        stage.rename(packages)
    sys.path.append(str(packages))
    for i, (key, sha) in enumerate(FILES.items()):
        path = ASSETS / Path(key).name
        size = MODEL_SIZES[key]
        if path.is_file() and path.stat().st_size == size:
            continue
        info = {"size":size, "sha256":sha,
                "url":"https://huggingface.co/lj1995/VoiceConversionWebUI/resolve/main/"+key}
        src = fetch(info, path.name, lambda n, text: progress(79+5*i+5*n/size, text))
        src.replace(path)


def test(app, mode):
    import numpy as np
    import soundfile as sf
    from audio_engine import DEFAULTS
    if mode == "cuda" and app.DEVICE != "cuda":
        raise RuntimeError("CUDA unavailable")
    clip = io.BytesIO()
    samples = np.sin(np.arange(20480)*2*np.pi*170/16000)*.15
    sf.write(clip, samples, 16000, format="WAV")
    wav = app.engine.convert("studio", DEFAULTS, clip.getvalue())
    result, sr = sf.read(io.BytesIO(wav))
    if sr != 48000 or len(result) != 3*len(samples) or not np.isfinite(result).all() or result.std() < .00001:
        raise RuntimeError("Conversion self-test failed")
    print("PASS", sys.executable, app.DEVICE, len(result), round(result.std(), 6))
    print("Module paths", sys.path)
    print("Torch", app.torch.__file__)
    print("Device", app.torch.cuda.get_device_name() if mode == "cuda" else "CPU")
    print("Audio devices", {k:len(v) for k,v in app.devices().items()})


def run():
    progress(2, "Detecting graphics hardware")
    mode = "cuda" if gpu_available() else "cpu"
    prepare(mode)
    progress(95, "Loading audio engine. First start may take a few minutes.")
    try:
        import app
    except (OSError, ImportError) as exc:
        raise RuntimeError("Could not load the audio engine. Check the Microsoft Visual C++ x64 runtime and GPU drivers. "+str(exc)[:250]) from exc
    progress(99, "Opening Kagune")
    if TEST:
        test(app, mode)
        progress(100, "Self-test passed")
        return
    app.main(ready=lambda: progress(100, "Ready"))


if __name__ == "__main__":
    sys.stdout = sys.stderr = (DATA/"kagune.log").open("a", encoding="utf8", buffering=1)
    try:
        run()
    except Exception as exc:
        traceback.print_exc()
        message = str(exc).replace("\n", " ")[:450]
        try:
            progress(-1, message)
        except (BrokenPipeError, OSError):
            if not TEST:
                ctypes.windll.user32.MessageBoxW(None, message, "Kagune", 16)
        sys.exit(1)
