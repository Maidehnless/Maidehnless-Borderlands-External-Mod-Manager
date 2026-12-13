"""Check the published MBEMM package and run the newest verified local version."""

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path
from urllib.request import Request, urlopen

from packaging.version import Version

from packages import SELF, VERSION

HERE = Path(__file__).resolve().parent
CACHE = HERE / "Data" / "versions"
FILES = [
    "main.py",
    "portable.py",
    "games.py",
    "packages.py",
    "vault.py",
    "widgets.py",
    "requirements.txt",
    "icons/back.webp",
    "icons/forward.webp",
    "icons/refresh.webp",
    "icons/49520.jpg",
    "icons/261640.jpg",
    "icons/1712840.jpg",
]


def read(url, timeout, limit):
    with urlopen(
        Request(url, headers={"User-Agent": "MBEMM/" + VERSION}), timeout=timeout
    ) as r:
        if not r.url.startswith("https://"):
            raise ValueError("Untrusted redirect.")
        data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Unexpected release size.")
        return data


def stage(tag, data, digest):
    if "sha256:" + hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("MBEMM checksum did not match GitHub.")
    if not re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
        raise ValueError("Unexpected release tag.")
    dest = CACHE / tag
    with (
        tempfile.TemporaryDirectory(dir=CACHE) as tmp,
        zipfile.ZipFile(BytesIO(data)) as z,
    ):
        app = Path(tmp) / "app"
        prefix = "MBEMM/" if "MBEMM/main.py" in z.namelist() else ""
        for f in FILES:
            if z.getinfo(prefix + f).file_size > 4 * 1024**2:
                raise ValueError("Oversized release file.")
            payload = z.read(prefix + f)
            if (
                f == "requirements.txt"
                and payload.splitlines() != (HERE / f).read_bytes().splitlines()
            ):
                raise ValueError(
                    "Dependencies changed. Install the new full package manually."
                )
            if f.endswith(".py"):
                compile(payload, f, "exec")
            path = app / f
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
        if not dest.exists():
            app.rename(dest)
    return dest


def choose():
    CACHE.mkdir(exist_ok=True, parents=True)
    choices = {Version(VERSION): HERE}
    for d in CACHE.iterdir():
        if re.fullmatch(r"v?\d+\.\d+\.\d+", d.name) and all(
            (d / f).is_file() for f in FILES
        ):
            choices.setdefault(Version(d.name), d)
    try:
        item = json.loads(
            read("https://api.github.com/repos/" + SELF + "/releases/latest", 5, 2**20)
        )
        tag = item["tag_name"]
        if Version(tag) > max(choices):
            asset = next(a for a in item["assets"] if a["name"] == "MBEMM.zip")
            url = asset["browser_download_url"]
            if not url.startswith("https://github.com/" + SELF + "/releases/download/"):
                raise ValueError("Unexpected release URL.")
            return stage(tag, read(url, 20, 16 * 1024**2), asset["digest"])
    except Exception as ex:  # noqa: BLE001 - always allow offline startup
        print("Using local MBEMM. Update check:", ex)
    return choices[max(choices)]


if __name__ == "__main__":
    from portable import legacy_folder, prepare

    prepare(CACHE.parent, legacy_folder())
    folder = choose()
    raise SystemExit(
        subprocess.call([sys.executable, str(folder / "main.py")], cwd=folder)
    )
