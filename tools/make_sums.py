#!/usr/bin/env python
"""Rewrite SHA256SUMS for every file that gets installed or documents an install."""
import hashlib
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PARTS = ("core", "codex", "claude", "manager", "tools", "plugin", "plugins")


def main():
    lines = []
    for part in PARTS:
        for f in sorted((REPO / part).rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                lines.append(hashlib.sha256(f.read_bytes()).hexdigest().upper() + "  " + f.relative_to(REPO).as_posix())
    for name in ("VERSION", "manage.cmd"):
        lines.append(hashlib.sha256((REPO / name).read_bytes()).hexdigest().upper() + "  " + name)
    (REPO / "SHA256SUMS").write_text("\n".join(lines) + "\n", "utf-8", newline="\n")
    print(f"{len(lines)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
