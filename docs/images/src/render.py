"""Render one figure page to PNG with headless Chrome, then trim the empty area below and to the right.

Usage: python docs/images/src/render.py <page.html> <out.png> [css width, default 1108] [css height, default 1100]
Needs Google Chrome and Pillow. Set CHROME to the browser's path when it is not in the default place."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops

CHROME = os.environ.get("CHROME") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
page = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
width = int(sys.argv[3]) if len(sys.argv) > 3 else 1108
height = int(sys.argv[4]) if len(sys.argv) > 4 else 1100
out.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as work:
    shot = Path(work) / "shot.png"
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
           "--user-data-dir=" + str(Path(work) / "profile"), "--force-device-scale-factor=1.5",
           "--window-size=%d,%d" % (width, height), "--screenshot=" + str(shot), page.as_uri()]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if done.returncode != 0 or not shot.exists() or shot.stat().st_size == 0:
        print("no screenshot written; exit", done.returncode)
        print((done.stderr or "")[-600:])
        sys.exit(1)
    img = Image.open(shot).convert("RGB")
    img.load()
blank = Image.new("RGB", img.size, (255, 255, 255))
box = ImageChops.difference(img, blank).getbbox()
if box:
    pad = 21
    img = img.crop((0, 0, min(img.width, box[2] + pad), min(img.height, box[3] + pad)))
img.save(out, optimize=True)
print("wrote", out.name, img.size, "bytes", out.stat().st_size)
