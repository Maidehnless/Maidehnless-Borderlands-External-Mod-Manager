"""Windows / Steam integration. App IDs are also the profile keys."""

import os
import re
import tempfile
import time
from pathlib import Path

import psutil

GAMES = {
    "49520": ("Borderlands 2", "Borderlands2.exe", "Borderlands 2"),
    "261640": (
        "Borderlands: The Pre-Sequel",
        "BorderlandsPreSequel.exe",
        "Borderlands The Pre-Sequel",
    ),
    "1712840": (
        "Tiny Tina's Assault on Dragon Keep: A Wonderlands One-shot Adventure",
        "TinyTina.exe",
        "Tiny Tina's Assault On Dragon Keep",
    ),
}
BIN = "Binaries/Win32/"
LOG = BIN + "Plugins/unrealsdk.log"


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            out.close()
            os.replace(temp, path)
        finally:
            out.close()
            temp.unlink(missing_ok=True)


def checked(root, rel):
    path = root
    for part in rel.split("/"):
        if (
            not part
            or part in (".", "..")
            or re.search(r'[\\:<>"|?*\x00-\x1f]', part)
            or part.endswith((" ", "."))
            or re.fullmatch(
                r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9]) *", part.split(".")[0]
            )
        ):
            raise ValueError(f"Invalid Windows path: {rel}")
        path = path / part
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError(f"Linked paths are unsupported: {path}")
    return path


def game_root(app, directory):
    if not directory:
        raise ValueError("Choose the game folder in Game Config first.")
    root = Path(directory).resolve()
    if root.is_file() and root.name.lower() == GAMES[app][1].lower():
        root = root.parents[2]
    if not checked(root, BIN + GAMES[app][1]).is_file():
        raise ValueError(
            f"Expected {BIN}{GAMES[app][1]} under {root}. Choose the game root."
        )
    return root


def saved_root(app, directory):
    """Probe a saved location without treating a disconnected drive as a valid root."""
    if not directory:
        return None
    try:
        return game_root(app, directory)
    except (ValueError, OSError):
        return None


def steam_dirs():
    dirs = [Path(os.getenv("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam"]
    if os.name == "nt":
        import winreg

        for hive, key, val in [
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\WOW6432Node\Valve\Steam",
                "InstallPath",
            ),
        ]:
            try:
                with winreg.OpenKey(hive, key) as k:
                    dirs.append(Path(winreg.QueryValueEx(k, val)[0]))
            except OSError:
                pass
    for d in dirs.copy():
        try:
            vdf = (d / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8-sig")
            dirs.extend(
                Path(p.replace("\\\\", "\\"))
                for p in re.findall(r'(?i)"path"\s+"([^"]+)"', vdf)
            )
        except OSError:
            pass
    return list(dict.fromkeys(dirs))


def detect(app):
    for base in steam_dirs():
        apps = base / "steamapps"
        names = [GAMES[app][2]]
        try:
            acf = (apps / f"appmanifest_{app}.acf").read_text(encoding="utf-8-sig")
            names = re.findall(r'(?i)"installdir"\s+"([^"]+)"', acf) + names
        except OSError:
            pass
        for name in names:
            try:
                return game_root(app, apps / "common" / name)
            except (ValueError, OSError):
                pass


def running(app):
    return [
        p
        for p in psutil.process_iter(["name"])
        if (p.info["name"] or "").lower() == GAMES[app][1].lower()
    ]


def idle(app):
    if running(app):
        raise RuntimeError("Close " + GAMES[app][1] + " before changing files.")


def start(app):
    os.startfile("steam://run/" + app + "//-nolauncher/")


def advanced(app):
    idle(app)
    before = set(psutil.pids())
    since = time.time()
    start(app)
    for _ in range(180):
        time.sleep(0.5)
        for proc in running(app):
            if proc.pid in before:
                continue
            try:
                if proc.create_time() < since - 1:
                    continue
                exe = Path(proc.exe()).resolve()
                root = game_root(app, exe)
                if exe != root / BIN / GAMES[app][1]:
                    continue
                if (
                    root.parent.name.lower() != "common"
                    or not (root.parent.parent / f"appmanifest_{app}.acf").is_file()
                ):
                    raise RuntimeError(
                        "Steam library could not be verified. Close the game and select "
                        + str(root)
                        + " manually."
                    )
                proc.terminate()
                proc.wait(10)
                return root
            except psutil.NoSuchProcess:
                pass
    raise TimeoutError(
        "No new matching Steam process within 90 seconds. Check Steam and use Browse."
    )


def ini(app):
    docs = Path.home() / "Documents"
    if os.name == "nt":
        import ctypes

        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
            docs = Path(buf.value)
    return docs / "My Games" / GAMES[app][2] / "WillowGame/Config/WillowInput.ini"


KEY = re.compile(
    r"(?im)^([ \t]*ConsoleKey[ \t]*=[ \t]*)([^;\r\n]*?)([ \t]*(?:;[^\r\n]*)?\r?$)"
)


def console(app, value=None, *, backup=None):
    file = ini(app)
    data = file.read_bytes()
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "latin1"
    text = data.decode(encoding)
    match = KEY.search(text)
    if not match:
        raise ValueError("No ConsoleKey= entry in " + str(file))
    if value is not None:
        if not re.fullmatch(r"[a-zA-Z0-9_]{0,48}", value):
            raise ValueError("Enter a key name such as Tilde or F6.")
        idle(app)
        if match[2] != value:
            if backup is not None:
                write(backup, data)
            write(
                file,
                (text[: match.start(2)] + value + text[match.end(2) :]).encode(
                    encoding
                ),
            )
    return match[2]
