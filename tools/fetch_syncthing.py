"""Fetch the pinned official Syncthing binary for the offline installer."""

from __future__ import annotations

import hashlib
import io
import tempfile
import urllib.request
import zipfile
from pathlib import Path


VERSION = "2.1.7"
SHA256 = "3ce7da770f546a8d02b65b2e7ee31f2a3b8b7c3f990ede045590cca4172ecfe1"
NAME = f"syncthing-windows-amd64-v{VERSION}.zip"
URL = f"https://github.com/syncthing/syncthing/releases/download/v{VERSION}/{NAME}"
DEST = Path(__file__).resolve().parents[1] / "build" / "syncthing"


def fetch() -> None:
    cached = Path(tempfile.gettempdir()) / NAME
    if cached.is_file() and hashlib.sha256(cached.read_bytes()).hexdigest() == SHA256:
        archive = cached.read_bytes()
    else:
        request = urllib.request.Request(URL, headers={"User-Agent": "WeChatTextExport-Builder"})
        with urllib.request.urlopen(request, timeout=90) as response:
            archive = response.read(25_000_001)
    if len(archive) > 25_000_000 or hashlib.sha256(archive).hexdigest() != SHA256:
        raise ValueError("Official Syncthing archive failed its pinned checksum")
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        root = f"syncthing-windows-amd64-v{VERSION}/"
        files = {"syncthing.exe", "LICENSE.txt"}
        DEST.mkdir(parents=True, exist_ok=True)
        for name in files:
            data = package.read(root + name)
            (DEST / name).write_bytes(data)
    if not (DEST / "syncthing.exe").is_file() or not (DEST / "LICENSE.txt").is_file():
        raise FileNotFoundError("Syncthing release is incomplete")


if __name__ == "__main__":
    fetch()
