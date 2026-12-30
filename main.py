#!/usr/bin/env python3
"""Entrypoint: copy PREDICTED.json /bot -> /output (bila ada), lalu jalankan bot."""
import os
import shutil
import subprocess
import sys


def copy_predicted() -> None:
    candidates = ["/bot/PREDICTED.json",
                  os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json")]
    src = next((p for p in candidates if os.path.isfile(p)), None)
    if src and os.path.isdir("/output"):
        try:
            shutil.copyfile(src, "/output/PREDICTED.json")
            print(f"[entry] PREDICTED.json copied {src} -> /output/PREDICTED.json", flush=True)
        except OSError as exc:
            print(f"[entry] copy PREDICTED.json gagal: {exc}", flush=True)


def main() -> int:
    copy_predicted()
    here = os.path.dirname(os.path.abspath(__file__))
    bot = os.path.join(here, "python", "main.py")
    if not os.path.isfile(bot):
        bot = "/bot/python/main.py"
    print(f"[entry] menjalankan bot {bot}", flush=True)
    proc = subprocess.run([sys.executable, bot, *sys.argv[1:]])
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
