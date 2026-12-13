"""Content-addressed profile store with a write-ahead undo journal."""

import json
import os
import re
import sys
import tempfile
import zipfile
from contextlib import suppress
from copy import deepcopy
from pathlib import Path

import games
import packages as pkg


def data_directory(module):
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "Data"
    folder = Path(module).resolve().parent
    # Updated Python files run under <installation>/Data/versions/vX.Y.Z.
    if (
        not (folder / "Run MBEMM.bat").is_file()
        and folder.parent.name == "versions"
        and folder.parent.parent.name == "Data"
        and re.fullmatch(r"v?\d+\.\d+\.\d+", folder.name)
    ):
        return folder.parent.parent
    return folder / "Data"


DATA = data_directory(__file__)


def save(file, obj):
    games.write(file, json.dumps(obj, indent=2, ensure_ascii=False).encode())


def blank(app):
    return {
        "format": 1,
        "app": app,
        "root": "",
        "detection": "Manual",
        "enabled": False,
        "mirrored": True,
        "temporary": None,
        "dx_on": False,
        "sdk": "",
        "dx": "",
        "loader": {},
        "patch": {},
        "mods": {},
        "original_key": None,
        "console": None,
        "foreign": [],
    }


def components(p):
    return [p["loader"], p["patch"], p.get("saved_settings", {})] + [
        m["files"] for m in p["mods"].values()
    ]


def hashes(p):
    return {v for c in components(p) for v in c.values()}


def modes(p):
    if p["temporary"] is None:
        return p["enabled"], p["dx_on"]
    return p["temporary"], p["temporary"] and p["dx_on"]


def deployment(p):
    sdk, dx = modes(p)
    files = dict(p["patch"]) if dx else {}
    if sdk:
        if not p["loader"]:
            raise ValueError("Install the loader before enabling it.")
        files.update(p["loader"])
        for m in p["mods"].values():
            if m["active"]:
                files.update(m["files"])
    return files


def validate(p, app):
    if p["app"] != app or p["format"] != 1:
        raise ValueError("Backup belongs to another game or format.")
    for field in ("enabled", "dx_on"):
        if type(p[field]) != bool:
            raise ValueError("Invalid profile switch.")
    for field in ("root", "sdk", "dx", "detection"):
        if not isinstance(p[field], str):
            raise TypeError("Invalid profile field.")
    for field in ("console", "original_key"):
        if p[field] is not None and not re.fullmatch(r"[a-zA-Z0-9_]{0,48}", p[field]):
            raise ValueError("Invalid console key.")
    seen = set()
    for comp in components(p):
        for k, v in comp.items():
            games.checked(Path("__profile_only__"), k)
            if k.casefold() in seen or not re.fullmatch("[a-f0-9]{64}", v):
                raise ValueError("Invalid or overlapping profile files.")
            seen.add(k.casefold())
    if p.get("loader_removed") and (p["loader"] or p["sdk"] or p["enabled"]):
        raise ValueError("Invalid removed loader state.")
    for k in p.get("saved_settings", {}):
        if not p.get("loader_removed") or not k.startswith("sdk_mods/settings/"):
            raise ValueError("Invalid archived mod settings.")
    for k in p["loader"]:
        if not (
            k.startswith(("sdk_mods/", games.BIN + "Plugins/"))
            or k == games.BIN + "ddraw.dll"
        ):
            raise ValueError("Unexpected loader path.")
    if (
        p["loader"]
        and not {
            "sdk_mods/__main__.py",
            games.BIN + "ddraw.dll",
            games.BIN + "Plugins/unrealsdk.dll",
        }
        <= p["loader"].keys()
    ):
        raise ValueError("Incomplete SDK.")
    if p["patch"] and set(p["patch"]) != {
        games.BIN + "dxgi.dll",
        games.BIN + "d3d9.dll",
    }:
        raise ValueError("Invalid DXVK package.")
    if p["dx_on"] and not p["patch"]:
        raise ValueError("Missing DXVK files.")
    for key, m in p["mods"].items():
        name = m["module"]
        if (
            key != name.casefold()
            or key in pkg.CORE
            or not name
            or "." in name
            or "/" in name
        ):
            raise ValueError("Invalid module name.")
        for f in ("file", "name", "version", "url", "repo", "description", "hash"):
            if not isinstance(m[f], str):
                raise TypeError("Invalid mod metadata.")
        prefix = "sdk_mods/" + name
        if (
            type(m["active"]) != bool
            or not m["files"]
            or any(
                k != prefix + ".sdkmod" and not k.startswith(prefix + "/")
                for k in m["files"]
            )
        ):
            raise ValueError("Unexpected mod path.")
        if (
            prefix + ".sdkmod" not in m["files"]
            and prefix + "/__init__.py" not in m["files"]
        ):
            raise ValueError("Missing SDK entry point.")
        if any(
            k.lower() in (prefix.lower() + ".sdkmod", prefix.lower() + "/__init__.py")
            for k in p["loader"]
        ):
            raise ValueError("Module already supplied by Willow2.")
    deployment(p)


class Vault:
    def __init__(self, app, base=DATA):
        if app not in games.GAMES:
            raise ValueError("Unknown AppID.")
        self.app = app
        self.base = base / app
        self.objects = self.base / "objects"
        self.objects.mkdir(exist_ok=True, parents=True)
        self.available = games.checked(self.base, "Available Mods")
        self.available.mkdir(exist_ok=True)
        self.file = self.base / "profile.json"
        self.journal = self.base / "undo.json"
        self.p = (
            json.loads(self.file.read_bytes()) if self.file.exists() else blank(app)
        )
        validate(self.p, app)

    def put(self, data):
        h = pkg.sha(data)
        if not (self.objects / h).exists():
            games.write(self.objects / h, data)
        return h

    def get(self, h):
        if not re.fullmatch("[a-f0-9]{64}", h):
            raise ValueError("Invalid object ID.")
        data = (self.objects / h).read_bytes()
        if pkg.sha(data) != h:
            raise ValueError("Corrupt local file: " + h)
        return data

    def store(self, files):
        return {k: self.put(v) for k, v in files.items()}

    def collect(self):
        if not self.journal.exists():
            used = hashes(self.p)
            for obj in self.objects.iterdir():
                if obj.name not in used and re.fullmatch("[a-f0-9]{64}", obj.name):
                    with suppress(OSError):
                        obj.unlink()

    def destination(self, path):
        # Empty path in a journal operation always denotes this profile's
        # Available Mods directory. Game operations require a verified root.
        if path == "":
            return games.checked(self.base, "Available Mods")
        return games.game_root(self.app, path)

    def targets(self, p):
        result = {(p["root"], k): v for k, v in deployment(p).items()}
        if p.get("mirrored"):
            for mod in p["mods"].values():
                if not mod["active"]:
                    result.update(
                        {
                            ("", k.removeprefix("sdk_mods/")): h
                            for k, h in mod["files"].items()
                        }
                    )
        return result

    def capture_available(self, p):
        if not p.get("mirrored"):
            return
        root = self.destination("")
        for m in p["mods"].values():
            if m["active"]:
                continue
            comp = m["files"]
            for k in list(comp):
                path = games.checked(root, k.removeprefix("sdk_mods/"))
                if path.is_file():
                    comp[k] = self.put(path.read_bytes())
            if "sdk_mods/" + m["module"] + ".sdkmod" in comp:
                continue
            for f in games.checked(root, m["module"]).rglob("*"):
                rel = f.relative_to(root).as_posix()
                games.checked(root, rel)
                if f.is_file() and "sdk_mods/" + rel not in comp:
                    comp["sdk_mods/" + rel] = self.put(f.read_bytes())

    def relocation_source(self, root):
        """Describe what can safely be read before changing a game's location."""
        if root is None:
            return self.p
        # Validate the replacement before touching either installation.
        destination = games.game_root(self.app, root)
        if games.saved_root(self.app, self.p["root"]) is not None:
            return self.p
        if (
            not self.p["root"]
            and not deployment(self.p)
            and self.p["temporary"] is None
        ):
            return self.p

        # Never plan writes or removals against an unavailable location. An empty
        # target path is reserved for Available Mods in the transaction journal.
        source = deepcopy(self.p)
        source["root"] = str(destination)
        # When Steam carried the mod files across, read the latest in-game edits
        # there. For a clean installation, start with only the local mirror and
        # populate the game from cache using the normal collision checks.
        for key, digest in deployment(source).items():
            if key.startswith("sdk_mods/settings/"):
                continue
            file = games.checked(destination, key)
            if file.is_file() and pkg.sha(file.read_bytes()) == digest:
                return source
        source.update(enabled=False, dx_on=False, temporary=None)
        return source

    def capture(self, source=None):
        p = deepcopy(self.p if source is None else source)
        self.capture_available(p)
        files = deployment(p)
        if not files:
            return p
        root = games.game_root(self.app, p["root"])
        for comp in components(p):
            for k in list(comp):
                if k in files:
                    path = games.checked(root, k)
                    if path.is_file():
                        comp[k] = self.put(path.read_bytes())
        if modes(p)[0]:
            folders = {"sdk_mods/settings": p["loader"]}
            for m in p["mods"].values():
                if (
                    m["active"]
                    and "sdk_mods/" + m["module"] + ".sdkmod" not in m["files"]
                ):
                    folders["sdk_mods/" + m["module"]] = m["files"]
            for rel, comp in folders.items():
                for f in games.checked(root, rel).rglob("*"):
                    k = f.relative_to(root).as_posix()
                    games.checked(root, k)
                    if f.is_file() and k not in comp and k not in p["foreign"]:
                        comp[k] = self.put(f.read_bytes())
        return p

    def apply_file(self, root, k, h):
        target = games.checked(root, k)
        if h is None:
            target.unlink(missing_ok=True)
            for d in target.parents:
                if d == root or d == root / "Binaries" or d == root / games.BIN:
                    break
                try:
                    d.rmdir()
                except OSError:
                    break
        else:
            games.write(target, self.get(h))

    def recover(self):
        if not self.journal.exists():
            return
        games.idle(self.app)
        undo = json.loads(self.journal.read_bytes())
        for path, k, old, new in reversed(undo["ops"]):
            root = self.destination(path)
            f = games.checked(root, k)
            now = pkg.sha(f.read_bytes()) if f.exists() else None
            if now not in (old, new):
                raise RuntimeError(
                    "Recovery stopped because a file changed externally: " + str(f)
                )
            if now != old:
                self.apply_file(root, k, old)
        if undo["key"] is not None:
            games.console(
                self.app, undo["key"], backup=self.base / "WillowInput.ini.bak"
            )
        save(self.file, undo["profile"])
        self.p = undo["profile"]
        self.journal.unlink()

    def change(
        self, edit, *, key=None, session=False, adopt=None, overwrite=(), new_root=None
    ):
        self.recover()
        games.idle(self.app)
        source = self.relocation_source(new_root)
        reconnecting = source is not self.p
        if self.p["temporary"] is not None and not session and not reconnecting:
            raise RuntimeError("Wait for the current launch to end.")
        old = self.capture(source)
        new = deepcopy(old)
        if reconnecting:
            new.update(enabled=self.p["enabled"], dx_on=self.p["dx_on"], temporary=None)
        edit(new)
        new.pop("default", None)
        new["mirrored"] = True
        validate(new, self.app)
        if new["root"]:
            new["root"] = str(games.game_root(self.app, new["root"]))
        if modes(new)[0] and (not modes(old)[0] or old["root"] != new["root"]):
            root = Path(new["root"])
            new["foreign"] = [
                f.relative_to(root).as_posix()
                for f in games.checked(root, "sdk_mods/settings").rglob("*")
                if f.is_file()
            ]
        before = self.targets(old)
        after = self.targets(new)
        if adopt:
            for (path, k), digest in adopt.items():
                existing = games.checked(self.destination(path), k)
                if not existing.is_file() or pkg.sha(existing.read_bytes()) != digest:
                    raise RuntimeError("File changed during refresh: " + str(existing))
                before[path, k] = digest
        # A module may be a folder or a single SDK archive. Refresh and
        # reconnection account for managed packages already at the destination.
        for m in new["mods"].values():
            if m["active"] and not modes(new)[0]:
                continue
            path = new["root"] if m["active"] else ""
            prefix = ("sdk_mods/" if path else "") + m["module"]
            root = self.destination(path)
            if not any(r == path and n.startswith(prefix + "/") for r, n in before):
                folder = games.checked(root, prefix)
                if folder.exists():
                    raise FileExistsError(
                        "Existing mod folder. Use Refresh first: " + str(folder)
                    )
            packed = prefix + ".sdkmod"
            if (path, packed) not in before and games.checked(root, packed).exists():
                raise FileExistsError(
                    "Existing mod package. Use Refresh first: " + packed
                )
        ops = []
        for path, k in sorted(before.keys() | after.keys()):
            root = self.destination(path)
            f = games.checked(root, k)
            prev = before.get((path, k))
            wanted = after.get((path, k))
            if (
                f.is_file()
                and prev is None
                and path
                and k in overwrite
                and wanted is not None
            ):
                # Snapshot pre-existing component files so an interrupted
                # installation can restore them during journal recovery.
                prev = self.put(f.read_bytes())
            if f.exists() and not prev:
                raise FileExistsError(
                    f"Unmanaged file already exists. Back it up and move it first.\n{f}"
                )
            if not f.exists():
                prev = None
            if prev != wanted:
                ops.append([path, k, prev, wanted])
        original = None
        if key is not None:
            original = games.console(self.app)
            if new["root"] and new["original_key"] is None:
                new["original_key"] = original
            if new["root"]:
                new["console"] = key
        games.idle(self.app)
        # A failed reconnection must restore the original saved path and flags,
        # while rolling back only files changed in the verified new directory.
        rollback = self.p if reconnecting else old
        save(self.journal, {"ops": ops, "profile": rollback, "key": original})
        try:
            for path, k, prev, wanted in ops:
                target = games.checked(self.destination(path), k)
                if (pkg.sha(target.read_bytes()) if target.exists() else None) != prev:
                    raise RuntimeError("File changed during operation: " + k)
                self.apply_file(self.destination(path), k, wanted)
            if key is not None:
                games.console(self.app, key, backup=self.base / "WillowInput.ini.bak")
            save(self.file, new)
            self.journal.unlink()
            self.p = new
        except Exception:
            self.recover()
            raise
        self.collect()

    def configure(self, **kwargs):
        replace = set()
        if kwargs.get("enabled") or "root" in kwargs:
            replace.update(self.component_paths(self.p))
        if kwargs.get("dx_on") or "root" in kwargs:
            replace.update(self.p["patch"])
        self.change(
            lambda p: p.update(kwargs), overwrite=replace, new_root=kwargs.get("root")
        )

    @staticmethod
    def component_paths(p):
        return {
            k
            for k in p["loader"]
            if not k.startswith("sdk_mods/settings/")
            or k == "sdk_mods/settings/.gitignore"
        }

    def remove_loader(self):
        def edit(p):
            settings = {
                k: h
                for k, h in p["loader"].items()
                if k.startswith("sdk_mods/settings/")
                and k != "sdk_mods/settings/.gitignore"
            }
            p.update(
                loader={},
                sdk="",
                enabled=False,
                loader_removed=True,
                saved_settings=settings,
            )

        self.change(edit)

    def install(self, kind, version, files, enable=True):
        def edit(p):
            payload = self.store(files)
            if kind == "sdk":
                p.pop("loader_removed", None)
                previous = p.pop("saved_settings", p["loader"])
                for k, v in previous.items():
                    if (
                        k.startswith("sdk_mods/settings/")
                        and k != "sdk_mods/settings/.gitignore"
                    ):
                        payload[k] = v
                p.update(loader=payload, sdk=version, enabled=enable)
            else:
                p.update(patch=payload, dx=version, dx_on=enable)

        self.change(edit, overwrite=set(files))

    def refresh_local(self):
        """Adopt valid unmanaged packages in both locations without executing them."""
        adopted = {}
        counts = [0, 0]
        warnings = []

        def scan(p):
            sources = []
            if p["root"]:
                game = games.game_root(self.app, p["root"])
                sources.append((True, games.checked(game, "sdk_mods")))
            sources.append((False, self.destination("")))
            reserved = set(pkg.CORE)
            for k in p["loader"]:
                if k.startswith("sdk_mods/"):
                    reserved.add(k.split("/")[1].casefold().removesuffix(".sdkmod"))
            found = set()
            for active, folder in sources:
                if not folder.is_dir():
                    continue
                for f in sorted(
                    folder.iterdir(), key=lambda path: path.name.casefold()
                ):
                    if (
                        f.name.startswith(".")
                        or f.name.casefold().removesuffix(".sdkmod") in reserved
                    ):
                        continue
                    try:
                        games.checked(folder, f.name)
                        is_archive = f.is_file() and f.suffix.lower() in (
                            ".zip",
                            ".rar",
                        )
                        if not (
                            f.is_dir() or is_archive or f.suffix.lower() == ".sdkmod"
                        ):
                            continue
                        if f.is_dir() and not (f / "__init__.py").is_file():
                            raise ValueError("missing __init__.py")
                        meta, files = pkg.local(f)
                        if is_archive and meta["hash"] in p.get("scanned_zips", []):
                            continue
                        name = meta["module"]
                        mod_id = name.casefold()
                        if mod_id in reserved:
                            continue
                        if not is_archive and f.name not in (name, name + ".sdkmod"):
                            raise ValueError("package filename and module must match")
                        if (
                            not is_archive
                            and (folder / name).is_dir()
                            and (folder / (name + ".sdkmod")).is_file()
                        ):
                            raise ValueError(
                                "both a folder and an archive exist for this module"
                            )
                        if mod_id in found:
                            raise ValueError("duplicate module")
                        existing = p["mods"].get(mod_id)
                        if existing:
                            if existing["active"] != active:
                                prior = (
                                    games.checked(Path(p["root"]), "sdk_mods")
                                    if existing["active"] and p["root"]
                                    else self.available
                                )
                                if (prior / existing["module"]).exists() or (
                                    prior / (existing["module"] + ".sdkmod")
                                ).exists():
                                    raise ValueError("another copy is already managed")
                            elif is_archive:
                                raise ValueError("module is already managed")
                            if existing["module"] != name:
                                raise ValueError("module name differs in case")
                        stored = self.store(files)
                        if is_archive:
                            # Expand one package just like Import mod. Keep the archive
                            # as a source copy and remember its hash after import.
                            if any(
                                games.checked(folder, part).exists()
                                for part in (name, name + ".sdkmod")
                            ):
                                raise ValueError("extracted package exists")
                            p.setdefault("scanned_zips", []).append(meta["hash"])
                        else:
                            for key, digest in stored.items():
                                target = (
                                    (p["root"], key)
                                    if active
                                    else ("", key.removeprefix("sdk_mods/"))
                                )
                                adopted[target] = digest
                        if existing:
                            if self.p["mods"][mod_id]["files"] != stored:
                                existing["hash"] = meta["hash"]
                                if meta["version"]:
                                    existing["version"] = meta["version"]
                            existing.update(files=stored, active=active)
                        else:
                            meta.update(files=stored, active=active)
                            p["mods"][mod_id] = meta
                            counts[int(active)] += 1
                        found.add(mod_id)
                    except (
                        OSError,
                        ValueError,
                        zipfile.BadZipFile,
                        RuntimeError,
                        AttributeError,
                        TypeError,
                        KeyError,
                    ) as ex:
                        warnings.append(f"{f.name}: {ex}")

        self.change(scan, adopt=adopted)
        return counts[1], counts[0], warnings

    def add(self, items, replace=None):
        def edit(p):
            for meta, files in items:
                m = deepcopy(meta)
                k = m["module"].casefold()
                if replace is not None and k != replace:
                    raise ValueError(
                        "Downloaded module differs from original. Import it separately."
                    )
                if replace is not None:
                    if k not in p["mods"]:
                        raise ValueError(
                            "The original mod is no longer in this profile."
                        )
                    # Apply the previous selection in the same transaction that
                    # deploys the new files. A disabled loader stays disabled.
                    m["active"] = p["mods"][k]["active"]
                elif k in p["mods"]:
                    raise ValueError("Already imported: " + m["module"])
                else:
                    m["active"] = False
                m["files"] = self.store(files)
                p["mods"][k] = m

        self.change(edit)

    def activate(self, keys, on):
        def edit(p):
            for k in keys:
                p["mods"][k]["active"] = on

        self.change(edit)

    def override(self, mode):
        replace = self.component_paths(self.p) | set(self.p["patch"])
        self.change(lambda p: p.update(temporary=mode), session=True, overwrite=replace)

    def backup(self, path):
        self.change(lambda p: None)
        p = deepcopy(self.p)
        with suppress(OSError, ValueError):
            p["console"] = games.console(self.app)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            tmp = Path(temp.name)
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("profile.json", json.dumps(p, indent=2))
                for h in sorted(hashes(p)):
                    z.writestr("objects/" + h, self.get(h))
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def restore(self, path, root):
        with zipfile.ZipFile(path) as z:
            if z.getinfo("profile.json").file_size > 16 * 1024**2:
                raise ValueError("Invalid backup manifest.")
            p = json.loads(z.read("profile.json"))
            p.update(
                root=str(games.game_root(self.app, root)),
                temporary=None,
                foreign=self.p["foreign"],
                original_key=self.p["original_key"],
            )
            validate(p, self.app)
            for h in hashes(p):
                if (
                    z.getinfo("objects/" + h).file_size > pkg.LIMIT
                    or self.put(z.read("objects/" + h)) != h
                ):
                    raise ValueError("Backup checksum mismatch.")
        self.change(lambda dest: dest.update(p), key=p["console"], new_root=p["root"])

    def reset(self):
        def clear(p):
            p.clear()
            p.update(blank(self.app))

        self.change(clear, key=self.p["original_key"])
