"""Inspect packages as data. Never import code from the mods."""

import binascii
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
import tomllib
import zipfile
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen

import rarfile
from packaging.version import InvalidVersion, Version

from games import BIN, checked

VERSION = "0.2.8"
ARCHIVES = (".zip", ".sdkmod", ".rar")
TEMP = None
SELF = "Maidehnless/Maidehnless-Borderlands-External-Mod-Manager"
SDK = "bl-sdk/willow2-mod-manager"
DX = "doitsujin/dxvk"
HOME = "https://bl-sdk.github.io/willow2-mod-db/"
LIMIT = 512 * 1024**2
CORE = {
    "console_mod_menu",
    "keybinds",
    "legacy_compat",
    "mods_base",
    "networking",
    "save_options",
    "ui_utils",
    "willow2_mod_menu",
    "settings",
    "__main__",
    "__pycache__",
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def newer(latest, local):
    try:
        return Version(latest) > Version(local or "0")
    except InvalidVersion:
        return False


def repo(url):
    match = re.match(
        r"https://(?:www\.)?(?:github\.com|raw\.githubusercontent\.com)/([\w.-]+/[\w.-]+)(?:/|$)",
        url,
        re.IGNORECASE,
    )
    return match[1].removesuffix(".git") if match else ""


def fetch(url, digest="", limit=LIMIT):
    if urlsplit(url).scheme != "https":
        raise ValueError("Only HTTPS downloads are supported.")
    with urlopen(
        Request(url, headers={"User-Agent": "MBEMM/" + VERSION}), timeout=25
    ) as r:
        if urlsplit(r.url).scheme != "https":
            raise ValueError("Insecure redirect.")
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Download exceeds size limit.")
    if digest and digest != "sha256:" + sha(data):
        raise ValueError("Release checksum mismatch.")
    return data


def api(path):
    return json.loads(fetch("https://api.github.com/repos/" + path, limit=12 * 1024**2))


def latest(owner):
    return api(owner + "/releases/latest")


def asset(release, pattern):
    matches = [
        a for a in release["assets"] if re.fullmatch(pattern, a["name"], re.IGNORECASE)
    ]
    if len(matches) != 1:
        raise ValueError("Expected one matching release asset for " + pattern)
    a = matches[0]
    return fetch(a["browser_download_url"], a.get("digest"))


def direct_url(url):
    """Resolve a GitHub file page without requesting its HTML or a redirect."""
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname in ("github.com", "www.github.com"):
        match = re.fullmatch(r"/([\w.-]+/[\w.-]+)/(?:blob|raw)/(.+)", parts.path)
        if match:
            return (
                "https://raw.githubusercontent.com/"
                + match[1]
                + "/"
                + quote(unquote(match[2]), safe="/")
            )
    return url


def options(url):
    """Return (label, stable download link, tag, digest) choices for repository or direct link."""
    url = url.strip()
    r = repo(url)
    if not r and re.fullmatch(r"[\w.-]+/[\w.-]+", url):
        return options("https://github.com/" + url)
    path = unquote(urlsplit(url).path)
    if (
        r
        and urlsplit(url).hostname == "github.com"
        and re.fullmatch(r"/[^/]+/[^/]+(?:/releases(?:/latest)?)?/?", path)
    ):
        try:
            release = latest(r)
            items = [
                (
                    a["name"],
                    a["browser_download_url"],
                    release["tag_name"],
                    a.get("digest"),
                )
                for a in release["assets"]
                if a["name"].lower().endswith(ARCHIVES)
            ]
            if items:
                return items
        except HTTPError as e:
            if e.code != 404:
                raise
        branch = quote(api(r)["default_branch"], safe="")
        tree = api(r + "/git/trees/" + branch + "?recursive=1")["tree"]
        items = [
            (
                t["path"],
                "https://raw.githubusercontent.com/"
                + r
                + "/"
                + branch
                + "/"
                + quote(t["path"]),
                "",
                "",
            )
            for t in tree
            if t["type"] == "blob" and t["path"].lower().endswith(ARCHIVES)
        ]
        return items or [
            (
                r.split("/")[1] + ".zip",
                f"https://github.com/{r}/archive/refs/heads/{branch}.zip",
                "",
                "",
            )
        ]
    if urlsplit(url).scheme != "https":
        raise ValueError("Enter a GitHub repository or HTTPS download link.")
    return [(path.split("/")[-1], direct_url(url), "", "")]


def candidate(m):
    url = m["url"]
    r = repo(m["repo"] or url)
    if r and url and "/releases/download/" not in url and m.get("version"):
        try:
            release = latest(r)
            tag = release["tag_name"]
            hits = [
                a
                for a in release["assets"]
                if a["name"].casefold() == m["file"].casefold()
            ]
            if len(hits) == 1 and newer(tag, m["version"]):
                a = hits[0]
                return (a["name"], a["browser_download_url"], tag, a.get("digest"))
        except (OSError, ValueError, KeyError):
            pass
    if r and ("/releases/download/" in url or not url):
        choices = options("https://github.com/" + r)
        norm = lambda s: re.sub(r"[-_.]?v?\d+(?:\.\d+)+", "", s.lower())
        hits = [x for x in choices if norm(Path(x[0]).name) == norm(m["file"])]
        if len(hits) == 1:
            return hits[0]
        if len(choices) == 1:
            return choices[0]
        raise ValueError(
            "No unique matching release. Edit the download link in Properties."
        )
    return options(url)[0]


def probe(m):
    item = candidate(m)
    _, link, _tag, digest = item
    if digest:
        return "current" if digest == "sha256:" + m["hash"] else "update"
    return "current" if sha(fetch(link)) == m["hash"] else "update"


def readzip(data, limit=LIMIT):
    out = {}
    seen = set()
    total = 0
    with zipfile.ZipFile(BytesIO(data)) as z:
        for i in z.infolist():
            n = i.filename.rstrip("/")
            checked(Path("__archive_only__"), n)
            if stat.S_ISLNK(i.external_attr >> 16) or n.lower() in seen:
                raise ValueError("Linked or duplicate entry: " + n)
            seen.add(n.lower())
            total += i.file_size
            if total > limit or len(seen) > 25000:
                raise ValueError("Archive too large.")
            if not i.is_dir():
                out[n] = z.read(i)
    return out


def rar_tools():
    # Use only the OS tool or a standard installation on Windows.
    if os.name == "nt":
        yield Path(os.environ["SystemRoot"]) / "System32/tar.exe", ["-xOqf"]
        yield (
            Path(os.environ["ProgramFiles"]) / "7-Zip/7z.exe",
            ["e", "-so", "-spd", "-bb0", "-p-", "--"],
        )
    elif path := shutil.which("bsdtar"):
        yield Path(path), ["-xOqf"]


def rar_member(path, info):
    # Stream only this member to stdout. No archive path is ever extracted to disk.
    for program, flags in rar_tools():
        if not program.is_file():
            continue
        command = [str(program), *flags, str(path)]
        if flags == ["-xOqf"]:
            command.append("--")
        command.append(info.filename)
        with subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process:
            timeout = threading.Timer(60, process.kill)
            timeout.start()
            try:
                data = process.stdout.read(info.file_size + 1)
                if len(data) != info.file_size:
                    process.kill()
                    continue
                if process.wait() != 0:
                    continue
                if info.CRC is not None and binascii.crc32(data) != info.CRC:
                    continue
                return data
            finally:
                timeout.cancel()
    raise ValueError(
        "Could not unpack "
        + info.filename
        + ". Check the RAR file or install 64-bit 7-Zip in its default location."
    )


def readrar(data, limit=LIMIT):
    entries = []
    seen = set()
    total = 0
    try:
        with rarfile.RarFile(BytesIO(data), errors="strict") as archive:
            if archive.needs_password() or len(archive.volumelist()) != 1:
                raise ValueError("Encrypted or multi-part RARs are unsupported.")
            for info in archive.infolist():
                name = info.filename.rstrip("/")
                checked(Path("__archive_only__"), name)
                if (
                    info.file_redir
                    or info.is_symlink()
                    or not (info.is_file() or info.is_dir())
                    or name.casefold() in seen
                ):
                    raise ValueError("Linked, unusual or duplicate RAR entry: " + name)
                seen.add(name.casefold())
                total += info.file_size
                if info.file_size < 0 or total > limit or len(seen) > 25000:
                    raise ValueError("Archive too large.")
                if info.is_file():
                    entries.append(info)
    except rarfile.Error as ex:
        raise ValueError(
            "Cannot read RAR. Use an intact, unencrypted single archive."
        ) from ex
    with tempfile.TemporaryDirectory(dir=TEMP) as temp:
        path = Path(temp) / "source.rar"
        path.write_bytes(data)
        return {i.filename: rar_member(path, i) for i in entries}


def unpack(data):
    if data.startswith(b"Rar!\x1a\x07"):
        return readrar(data)
    try:
        return readzip(data)
    except zipfile.BadZipFile as ex:
        raise ValueError(
            "Expected a valid ZIP, RAR or .sdkmod file. Check the download link."
        ) from ex


def loader(data):
    files = readzip(data)
    if (
        not {BIN + "ddraw.dll", BIN + "Plugins/unrealsdk.dll", "sdk_mods/__main__.py"}
        <= files.keys()
    ):
        raise ValueError("Unexpected Willow2 archive layout.")
    if any(
        not k.startswith(("sdk_mods/", BIN + "Plugins/")) and k != BIN + "ddraw.dll"
        for k in files
    ):
        raise ValueError("Unexpected file in Willow2 release.")
    return files


def patch(data):
    out = {}
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as tar:
        for i in tar:
            if (
                i.isfile()
                and re.fullmatch(r"[^/]+/x32/(d3d9|dxgi)\.dll", i.name)
                and i.size < 64 * 1024**2
            ):
                out[BIN + Path(i.name).name] = tar.extractfile(i).read()
    if len(out) != 2:
        raise ValueError("Missing DXVK x32 libraries.")
    return out


def local(path):
    if path.is_file():
        if path.stat().st_size > LIMIT:
            raise ValueError("Package exceeds 512 MiB.")
        return parse(path.name, path.read_bytes())
    files = {}
    size = 0
    for f in path.rglob("*"):
        k = f.relative_to(path).as_posix()
        checked(path, k)
        if f.is_file():
            size += f.stat().st_size
            if size > LIMIT or len(files) > 25000:
                raise ValueError("Folder too large.")
            files[k] = f.read_bytes()
    # Some downloads arrive inside a wrapper directory. Prefer a real mod
    # folder over an archive included as an asset or backup inside that mod.
    if not any(k.split("/")[-1] == "__init__.py" for k in files):
        archives = [k for k in files if k.lower().endswith(ARCHIVES)]
        if len(archives) == 1:
            name = archives[0]
            return parse(Path(name).name, files[name])
        if len(archives) > 1:
            raise ValueError(
                "This folder contains multiple archives. Open it and select the mods to import."
            )
    return parse(path.name, files)


def parse(filename, data, url="", tag=""):
    folder = isinstance(data, dict)
    url = direct_url(url)
    files = data if folder else unpack(data)
    fingerprint = (
        sha("".join(k + sha(v) for k, v in sorted(files.items())).encode())
        if folder
        else sha(data)
    )
    if "sdk_mods/__main__.py" in files:
        raise ValueError("This is the SDK. Use Install Loader instead.")
    nested = [k for k in files if k.lower().endswith(".sdkmod")]
    if (
        nested
        and len(nested) == 1
        and not any(k.endswith("__init__.py") for k in files)
    ):
        m, payload = parse(Path(nested[0]).name, files[nested[0]], url, tag)
        m.update(file=filename, hash=fingerprint)
        return m, payload
    roots = [k[:-11] for k in files if k.split("/")[-1] == "__init__.py"]
    roots = [k for k in roots if not any(k != p and k.startswith(p) for p in roots)]
    if len(roots) != 1:
        raise ValueError(
            "Expected one SDK package with __init__.py. Import each inner mod separately."
        )
    root = roots[0]
    module = (
        root.rstrip("/").split("/")[-1]
        if root
        else (filename if folder else Path(filename).stem)
    )
    if module.casefold() in CORE or not module or "." in module:
        raise ValueError("Reserved or invalid SDK module: " + module)
    inner = {k[len(root) :]: v for k, v in files.items() if k.startswith(root)}
    if filename.lower().endswith(".sdkmod") and not folder:
        if root != module + "/" or len(inner) != len(files):
            raise ValueError("An .sdkmod must have one top-level package.")
        payload = {"sdk_mods/" + module + ".sdkmod": data}
    else:
        payload = {"sdk_mods/" + module + "/" + k: v for k, v in inner.items()}
    try:
        meta = tomllib.loads(inner.get("pyproject.toml", b"").decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        meta = {}
    project = meta.get("project", {})
    info = meta.get("tool", {}).get("sdkmod", {})
    urls = project.get("urls", {})
    source = repo(url) or next(
        (repo(s) for s in urls.values() if isinstance(s, str) and repo(s)), ""
    )
    if urlsplit(url).hostname in (
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    ):
        url = ""
    legacy = {}
    if not project and not info:
        # Older SDK mods store simple literal fields on the SDKMod class.
        source_text = inner["__init__.py"][:65536].decode("utf-8-sig", errors="replace")
        if "ModMenu.SDKMod" in source_text:
            for field, _, value in re.findall(
                r"""(?m)^[ \t]+(Name|Version)(?:\s*:\s*str)?\s*=\s*(['"])([^'"\r\n]{1,128})\2[ \t]*\r?$""",
                source_text,
            ):
                legacy.setdefault(field, value)
    m = {
        "name": str(
            info.get("name") or project.get("name") or legacy.get("Name") or module
        ),
        "module": module,
        "file": filename,
        "description": str(project.get("description", "")).strip(),
        "version": str(project.get("version") or legacy.get("Version") or tag),
        "repo": "https://github.com/" + source if source else "",
        "url": url,
        "tag": tag,
        "hash": fingerprint,
        "active": False,
    }
    return m, payload


def download(item):
    name, url, tag, digest = item
    return parse(Path(name).name, fetch(url, digest), url, tag)
