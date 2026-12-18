"""Build the single Windows launcher from a clean checkout using CPython 3.11."""
import hashlib
import os
from pathlib import Path
import subprocess
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BUILD = ROOT / "build"
OUT = ROOT / "dist"
RUNTIME = "python-3.11.9-embed-amd64.zip"
DIGEST = "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b"
FILES = (
    "app.py audio_engine.py download.py echo.py networks.py playback.py retrieval.py voices.py "
    "vendor/LICENSE vendor/attentions.py vendor/commons.py vendor/models.py vendor/modules.py "
    "vendor/rmvpe.py vendor/transforms.py web/index.html web/style.css web/ui.js "
    "web/Kagune.ico web/mark.svg web/kagune.png"
).split()


def payload():
    BUILD.mkdir(exist_ok=True)
    embedded = BUILD/RUNTIME
    if not embedded.exists():
        subprocess.run(["curl.exe", "-fLsS", "--retry", "3",
                        "https://www.python.org/ftp/python/3.11.9/"+RUNTIME,
                        "-o", str(embedded)], check=True)
    if hashlib.sha256(embedded.read_bytes()).hexdigest() != DIGEST:
        raise RuntimeError("Python runtime integrity check failed")
    archive = BUILD/"runtime.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as dst:
        with zipfile.ZipFile(embedded) as src:
            for name in src.namelist():
                if name != "python311._pth":
                    dst.writestr(name, src.read(name))
        dst.writestr("python311._pth", "python311.zip\n.\n")
        for name in FILES:
            dst.write(ROOT/name, name)
        for name in ["start.py", "wheels.json"]:
            dst.write(HERE/name, name)
    return archive


def build():
    archive = payload()
    OUT.mkdir(exist_ok=True)
    csc = Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([str(csc), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
                    "/reference:System.IO.Compression.dll", "/reference:System.IO.Compression.FileSystem.dll",
                    "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
                    "/win32icon:"+str(ROOT/"web/Kagune.ico"), "/out:"+str(OUT/"Kagune.exe"),
                    "/resource:"+str(archive)+",Kagune.zip", str(HERE/"Launcher.cs")], check=True)
    sha = hashlib.sha256((OUT/"Kagune.exe").read_bytes()).hexdigest()
    (OUT/"SHA256SUMS.txt").write_text(sha+"  Kagune.exe\n", encoding="ascii")
    print(OUT/"Kagune.exe", sha)


if __name__ == "__main__":
    build()
