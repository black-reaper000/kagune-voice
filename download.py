"""Install the shared RVC networks. Verify downloads before opening checkpoints."""
import hashlib
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("KAGUNE_HOME", ROOT))
ASSETS = DATA / "assets"
FILES = {
    "hubert_base.pt": "f54b40fd2802423a5643779c4861af1e9ee9c1564dc9d32f54f20b5ffba7db96",
    "rmvpe.pt": "6d62215f4306e3ca278246188607209f09af3dc77ed4232efdd069798c4ec193",
    "pretrained_v2/f0G40k.pth": "3b2c44035e782c4b14ddc0bede9e2f4a724d025cd073f736d4f43708453adfcb",
}


def valid(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == digest


if __name__ == "__main__":
    ASSETS.mkdir(exist_ok=True)
    for key, sha in FILES.items():
        path = ASSETS / Path(key).name
        if valid(path, sha):
            continue
        tmp = path.with_suffix(".part")
        print("Downloading", key, flush=True)
        subprocess.run(["curl.exe", "-fL", "--retry", "3", "-o", str(tmp),
                        "https://huggingface.co/lj1995/VoiceConversionWebUI/resolve/main/" + key],
                       check=True)
        if not valid(tmp, sha):
            raise RuntimeError("Checksum failed for " + key)
        tmp.replace(path)
