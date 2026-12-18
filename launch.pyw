"""Desktop entry point. Log local diagnostics even without a console window."""
import ctypes
from pathlib import Path
import runpy
import sys
import traceback

root = Path(__file__).resolve().parent
sys.stdout = sys.stderr = (root/"kagune.log").open("a", encoding="utf8", buffering=1)
try:
    runpy.run_path(str(root/"app.py"), run_name="__main__")
except Exception as exc:
    traceback.print_exc()
    ctypes.windll.user32.MessageBoxW(None, f"{exc}\n\nSee kagune.log in {root}", "Kagune", 16)
