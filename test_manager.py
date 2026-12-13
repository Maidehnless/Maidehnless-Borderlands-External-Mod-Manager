"""Offline tests. Never opens Steam or writes to a real installation."""

import binascii
import errno
import io
import os
import tempfile
import threading
import unittest
import zipfile
from concurrent.futures import CancelledError
from pathlib import Path
from unittest.mock import patch

import bootstrap
import build_desktop
import desktop_update as desktop
import games
import packages as pkg
import portable
import vault
from vault import Vault


def archive(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return data.getvalue()


def rar_archive(files):
    """Tiny stored RAR5 fixture, with one-byte lengths for the test entries."""

    def crc(data):
        return binascii.crc32(data).to_bytes(4, "little")

    def header(data):
        body = bytes([len(data)]) + data
        return crc(body) + body

    result = b"Rar!\x1a\x07\x01\x00" + header(bytes([1, 0, 0]))
    for name, payload in files:
        path = name.encode()
        fields = (
            bytes([2, 2, len(payload), 4, len(payload), 32])
            + crc(payload)
            + bytes([0, 0, len(path)])
        )
        result += header(fields + path) + payload
    return result + header(bytes([5, 4, 0]))


def sample(name="Demo", sdk=False):
    files = {
        name + "/__init__.py": b'raise RuntimeError("never execute imports")',
        name + "/pyproject.toml": b'[project]\nversion="1.4"\nname="Sample"',
    }
    return pkg.parse(name + (".sdkmod" if sdk else ".zip"), archive(files))


SDK = {
    "sdk_mods/__main__.py": b"loader",
    games.BIN + "ddraw.dll": b"one",
    games.BIN + "Plugins/unrealsdk.dll": b"two",
    "sdk_mods/keybinds.sdkmod": b"core",
    "sdk_mods/settings/.gitignore": b"*",
}


class DesktopUpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root / "Data"
        self.data.mkdir()
        self.files = {
            "MBEMM/MBEMM.exe": b"new",
            "MBEMM/_internal/runtime.dll": b"new runtime",
            "MBEMM/Readme.txt": b"docs",
            "MBEMM/Licenses/file": b"licence",
        }
        self.payload = archive(self.files)
        self.asset = update_asset(self.payload)
        self.update = desktop.from_release(self.asset)
        self.path = self.update.archive(self.data)
        self.cancel = threading.Event()
        self.progress = []
        games.write(self.data / "settings.json", b"user data")

    def download(self, payload=None):
        response = io.BytesIO(self.payload if payload is None else payload)
        response.url = "https://release-assets.githubusercontent.com/resource"
        with patch.object(desktop, "urlopen", return_value=response):
            return desktop.download(
                self.data,
                self.update,
                lambda n, total: self.progress.append(n),
                self.cancel,
            )

    def test_official_release_only(self):
        self.assertIsNone(desktop.from_release(dict(self.asset, tag_name=pkg.VERSION)))
        self.assertIsNone(desktop.from_release(dict(self.asset, prerelease=True)))
        for fields in (
            {"digest": ""},
            {"name": "MBEMM.zip"},
            {"browser_download_url": "https://example.org/fake"},
            {"size": 0},
            {"size": desktop.MAX_DOWNLOAD + 1},
        ):
            with self.assertRaises(ValueError):
                desktop.from_release(
                    dict(self.asset, assets=[dict(self.asset["assets"][0], **fields)])
                )

    def test_download_verify_cache_and_extract(self):
        self.assertEqual(self.download(), self.path)
        self.assertEqual(self.progress[-1], len(self.payload))
        with patch.object(desktop, "urlopen", side_effect=AssertionError):
            self.assertEqual(
                desktop.download(self.data, self.update, lambda *_: None, self.cancel),
                self.path,
            )
        stage = desktop.stage(self.data, self.update)
        self.assertEqual((stage / "MBEMM.exe").read_bytes(), b"new")
        self.path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            desktop.stage(self.data, self.update)
        self.assertEqual((self.data / "settings.json").read_bytes(), b"user data")

    def test_cancel_and_corruption(self):
        for bad in (
            self.payload[:-1],
            self.payload + b"extra",
            b"X" * len(self.payload),
        ):
            with self.assertRaises(ValueError):
                self.download(bad)
            self.assertFalse(self.path.exists())
        self.cancel.set()
        with self.assertRaises(CancelledError):
            self.download()
        self.assertFalse(list(self.path.parent.iterdir()))

    def test_rejects_out_of_scope_files(self):
        for name in (
            "MBEMM/Data/settings.json",
            "MBEMM/../test",
            "MBEMM/_internal/../../file",
            "MBEMM/mbemm.EXE",
            "wrong.exe",
            "MBEMM/_internal/runtime.DLL",
        ):
            with (
                zipfile.ZipFile(
                    io.BytesIO(archive({**self.files, name: b"invalid"}))
                ) as z,
                self.assertRaises(ValueError),
            ):
                desktop.members(z)

    def test_rollback_and_success(self):
        self.download()
        incoming = desktop.stage(self.data, self.update)
        games.write(self.root / "MBEMM.exe", b"old")
        games.write(self.root / "_internal/old.dll", b"old runtime")
        games.write(self.root / "unrelated.txt", b"other")

        def fail():
            raise OSError("launch failed")

        with self.assertRaises(OSError):
            desktop.replace_app(self.root, incoming, fail)
        self.assertEqual((self.root / "MBEMM.exe").read_bytes(), b"old")
        self.assertEqual((self.root / "_internal/old.dll").read_bytes(), b"old runtime")
        desktop.replace_app(self.root, incoming, lambda: None)
        self.assertEqual((self.root / "MBEMM.exe").read_bytes(), b"new")
        self.assertFalse((self.root / "_internal/old.dll").exists())
        self.assertEqual((self.data / "settings.json").read_bytes(), b"user data")
        self.assertEqual((self.root / "unrelated.txt").read_bytes(), b"other")

    def test_handoff_cleanup(self):
        self.download()
        folder = desktop.stage(self.data, self.update)
        games.write(self.root / "MBEMM.exe", b"old")
        games.write(self.root / "_internal/old.dll", b"old")
        with (
            patch.object(desktop.sys, "frozen", True, create=True),
            patch.object(desktop.sys, "executable", str(folder / "MBEMM.exe")),
            patch.object(pkg, "VERSION", "99.0.0"),
            patch.object(desktop, "wait_for_exit"),
            patch.object(desktop.subprocess, "Popen") as launch,
        ):
            desktop.finish_install(300)
            self.assertEqual(launch.call_args.args[0][0], str(self.root / "MBEMM.exe"))
            self.assertEqual((self.root / "MBEMM.exe").read_bytes(), b"new")
            desktop.cleanup_install(self.data, 301, self.update.tag, folder.name)
            self.assertFalse(folder.exists())
            self.assertFalse(self.path.exists())
            self.assertEqual((self.data / "settings.json").read_bytes(), b"user data")


def update_asset(data):
    tag = "v99.0.0"
    return {
        "tag_name": tag,
        "assets": [
            {
                "name": desktop.ASSET,
                "browser_download_url": f"https://github.com/{pkg.SELF}/releases/download/{tag}/{desktop.ASSET}",
                "size": len(data),
                "digest": "sha256:" + pkg.sha(data),
            }
        ],
    }


class PortableTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.old = self.base / "AppData" / "Local" / "MBEMM"
        self.install = self.base / "My Desktop" / "MBEMM portable"
        self.install.mkdir(parents=True)
        self.data = self.install / "Data"

    def test_clean_setup_is_private_per_launcher(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.old.parent)}):
            self.assertEqual(portable.legacy_folder(), self.old)
            portable.prepare(self.data, portable.legacy_folder())
            games.write(self.data / "settings.json", b'{"last":"49520"}')
            other = self.base / "Second copy"
            other.mkdir()
            portable.prepare(other / "Data", portable.legacy_folder())
            self.assertFalse((other / "Data/settings.json").exists())
            self.assertFalse(self.old.parent.exists())
            self.assertEqual(vault.data_directory(other / "vault.py"), other / "Data")
            self.assertEqual(vault.data_directory(self.install / "vault.py"), self.data)
            self.assertEqual(
                vault.data_directory(self.data / "versions/v0.3.0/vault.py"), self.data
            )
            self.assertEqual(bootstrap.CACHE, bootstrap.HERE / "Data/versions")

    def test_existing_profiles_move_with_backups_and_cached_files(self):
        with patch.object(games, "running", return_value=[]):
            for app in games.GAMES:
                v = Vault(app, self.old)
                v.add([sample("Test" + app, True)])
            games.write(self.old / "settings.json", b'{"last":"261640"}')
            games.write(self.old / "manager.log", b"previous session")
            games.write(self.old / "runtime/pyvenv.cfg", b"venv")
            games.write(self.old / "versions/v0.2.0/main.py", b"cache")
            games.write(self.old / "Backups/old.zip", b"backup")
            snapshot = {
                f.relative_to(self.old): f.read_bytes()
                for f in self.old.rglob("*")
                if f.is_file()
            }
            portable.prepare(self.data, self.old)
            self.assertFalse(self.old.exists())
            for rel, b in snapshot.items():
                self.assertEqual((self.data / rel).read_bytes(), b)
            for app in games.GAMES:
                v = Vault(app, self.data)
                self.assertIn("test" + app, v.p["mods"])
                for h in vault.hashes(v.p):
                    self.assertEqual(pkg.sha(v.get(h)), h)
            moved = self.base / "renamed MBEMM"
            self.install.rename(moved)
            portable.prepare(moved / "Data", self.old)
            self.assertEqual(
                (moved / "Data/manager.log").read_bytes(), b"previous session"
            )
            self.assertFalse(self.install.exists())

    def test_existing_portable_data_never_merges(self):
        games.write(self.old / "settings.json", b"old")
        games.write(self.data / "settings.json", b"local")
        portable.prepare(self.data, self.old)
        self.assertEqual((self.data / "settings.json").read_bytes(), b"local")
        self.assertEqual((self.old / "settings.json").read_bytes(), b"old")

    def test_unrelated_files_preserved(self):
        games.write(self.old / "other.txt", b"user")
        games.write(self.old / "Backups/snapshot.zip", b"saved")
        portable.prepare(self.data, self.old)
        self.assertEqual((self.old / "other.txt").read_bytes(), b"user")
        self.assertFalse((self.data / "other.txt").exists())
        self.assertTrue((self.data / "Backups/snapshot.zip").exists())
        self.assertFalse((self.old / "Backups/snapshot.zip").exists())

    def test_move_across_drives(self):
        games.write(self.old / "settings.json", b"saved")
        games.write(self.old / "49520/objects/abc", b"contents")
        (self.old / "Backups").mkdir()
        rename = Path.rename

        def cross_drive(src, dst):
            if src == self.old:
                raise OSError(errno.EXDEV, "cross-volume move")
            return rename(src, dst)

        with patch.object(Path, "rename", cross_drive):
            portable.prepare(self.data, self.old)
        self.assertFalse(self.old.exists())
        self.assertEqual((self.data / "49520/objects/abc").read_bytes(), b"contents")
        self.assertTrue((self.data / "Backups").is_dir())

    def test_copy_verification_failure_preserves_source(self):
        file = self.old / "Backups/safe.zip"
        games.write(file, b"important backup")
        games.write(self.old / "unknown", b"stay here")
        with (
            patch.object(
                portable.shutil,
                "copy2",
                side_effect=lambda src, dst: dst.write_bytes(b"truncated"),
            ),
            self.assertRaises(RuntimeError),
        ):
            portable.prepare(self.data, self.old)
        self.assertEqual(file.read_bytes(), b"important backup")
        self.assertFalse(self.data.exists())
        self.assertFalse(list(self.install.glob(".mbemm-move-*")))

    def test_active_old_manager_blocks_move(self):
        games.write(self.old / "manager.lock", b"busy")
        games.write(self.old / "settings.json", b"old")
        with self.assertRaises(RuntimeError):
            portable.prepare(self.data, self.old)
        self.assertFalse(self.data.exists())
        self.assertTrue((self.old / "settings.json").exists())

    def test_runtime_setup_targets_local_directory(self):
        with (
            patch.object(portable, "HERE", self.install),
            patch.object(portable, "legacy_folder", return_value=None),
            patch.object(portable.subprocess, "run") as run,
        ):
            portable.setup()
        create, install = run.call_args_list
        self.assertEqual(create.args[0][-1], str(self.data / "runtime"))
        self.assertEqual(
            install.args[0][0], str(self.data / "runtime/Scripts/python.exe")
        )
        self.assertIn("--no-cache-dir", install.args[0])
        self.assertEqual(install.kwargs["env"]["TEMP"], str(self.data / "Temp"))
        self.assertFalse(self.old.exists())


class ManagerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.exe = self.base / "steamapps/common/BL2" / games.BIN / "Borderlands2.exe"
        self.root = self.exe.parents[2]
        games.write(self.exe, b"base")
        self.app = "49520"
        self.ini = self.base / "config.ini"
        for mock in [
            patch.object(games, "ini", return_value=self.ini),
            patch.object(games, "running", return_value=[]),
        ]:
            mock.start()
            self.addCleanup(mock.stop)
        self.v = Vault(self.app, self.base)
        self.v.configure(root=str(self.root))
        self.v.install("sdk", "v3", SDK)

    def test_reconnect_after_steam_move(self):
        self.v.add([sample("Demo"), sample("Packed", True), sample("Inactive")])
        self.v.activate(["demo", "packed"], True)
        self.v.install(
            "dx", "v2", {games.BIN + "dxgi.dll": b"x", games.BIN + "d3d9.dll": b"d"}
        )
        games.write(self.root / "sdk_mods/Demo/options.json", b"new in-game options")
        games.write(self.root / "sdk_mods/settings/Demo.json", b"current")
        games.write(self.v.available / "Inactive/local.txt", b"updated")
        moved = self.base / "new drive/Steam/Borderlands 2"
        moved.parent.mkdir(parents=True)
        self.root.rename(moved)
        (moved / games.BIN / "dxgi.dll").unlink()
        (moved / "sdk_mods/Demo/__init__.py").write_bytes(b"edited")
        games.write(moved / "sdk_mods/Other/__init__.py", b"unrelated")
        self.v.configure(root=str(moved), detection="Steam")
        v = Vault(self.app, self.base)
        self.assertEqual(v.p["root"], str(moved))
        self.assertEqual(v.p["detection"], "Steam")
        self.assertTrue(v.p["enabled"] and v.p["dx_on"])
        self.assertEqual((moved / games.BIN / "dxgi.dll").read_bytes(), b"x")
        self.assertTrue((moved / "sdk_mods/Packed.sdkmod").exists())
        self.assertEqual(
            v.get(v.p["mods"]["inactive"]["files"]["sdk_mods/Inactive/local.txt"]),
            b"updated",
        )
        v.configure(enabled=False)
        self.assertEqual(
            (moved / "sdk_mods/Other/__init__.py").read_bytes(), b"unrelated"
        )
        v.configure(enabled=True)
        self.assertEqual(
            (moved / "sdk_mods/Demo/options.json").read_bytes(), b"new in-game options"
        )
        self.assertEqual((moved / "sdk_mods/Demo/__init__.py").read_bytes(), b"edited")
        self.assertEqual(
            (moved / "sdk_mods/settings/Demo.json").read_bytes(), b"current"
        )
        self.assertFalse(self.root.exists())

    def test_reconnect_blank_root_with_live_profile(self):
        self.v.add([sample()])
        self.v.activate(["demo"], True)
        self.v.p["root"] = ""
        vault.save(self.v.file, self.v.p)
        v = Vault(self.app, self.base)
        destination = self.base / "new place"
        games.write(destination / games.BIN / games.GAMES[self.app][1], b"exe")
        v.configure(root=str(destination))
        self.assertTrue((destination / "sdk_mods/Demo/__init__.py").is_file())
        self.assertTrue((destination / games.BIN / "ddraw.dll").is_file())
        self.assertFalse((v.available / "sdk_mods").exists())
        self.assertFalse((v.available / "Binaries").exists())
        self.assertTrue(Vault(self.app, self.base).p["mods"]["demo"]["active"])

    def test_reconnect_stale_root_to_clean_install(self):
        self.v.add([sample("Packed", True)])
        self.v.activate(["packed"], True)
        self.exe.unlink()
        stale = self.root / "sdk_mods/Packed.sdkmod"
        stale.write_bytes(b"do not manage this path anymore")
        dest = self.base / "new drive"
        games.write(dest / games.BIN / "BorderlandsPreSequel.exe", b"wrong game")
        before = self.v.file.read_bytes()
        with self.assertRaises(ValueError):
            self.v.configure(root=str(dest))
        self.assertEqual(self.v.file.read_bytes(), before)
        games.write(dest / games.BIN / "Borderlands2.exe", b"correct game")
        settings = dest / "sdk_mods/settings/foreign.json"
        games.write(settings, b"unrelated settings")
        self.v.configure(root=str(dest))
        self.assertEqual(stale.read_bytes(), b"do not manage this path anymore")
        self.assertEqual(
            (dest / "sdk_mods/Packed.sdkmod").read_bytes(),
            sample("Packed", True)[1]["sdk_mods/Packed.sdkmod"],
        )
        self.v.configure(enabled=False)
        self.assertEqual(settings.read_bytes(), b"unrelated settings")

    def test_reconnect_rollback_if_disk_fails(self):
        self.exe.unlink()
        dest = self.base / "elsewhere"
        games.write(dest / games.BIN / "Borderlands2.exe", b"exe")
        original = self.v.p.copy()
        apply = self.v.apply_file

        def fail(root, key, value):
            if key.endswith("ddraw.dll") and value is not None:
                raise OSError("drive full")
            apply(root, key, value)

        with (
            patch.object(self.v, "apply_file", fail),
            self.assertRaisesRegex(OSError, "drive full"),
        ):
            self.v.configure(root=str(dest))
        self.assertEqual(self.v.p, original)
        self.assertEqual(Vault(self.app, self.base).p, original)
        self.assertFalse(self.v.journal.exists())
        self.assertFalse((dest / games.BIN / "Plugins/unrealsdk.dll").exists())
        self.v.configure(root=str(dest))
        self.assertTrue((dest / games.BIN / "ddraw.dll").exists())

    def test_reconnect_loader_off_and_patch_enabled(self):
        self.v.add([sample()])
        self.v.activate(["demo"], True)
        self.v.configure(enabled=False)
        self.v.install(
            "dx", "v2", {games.BIN + "dxgi.dll": b"x", games.BIN + "d3d9.dll": b"d"}
        )
        moved = self.base / "new"
        self.root.rename(moved)
        self.v.configure(root=str(moved))
        self.assertFalse(self.v.p["enabled"])
        self.assertFalse((moved / "sdk_mods").exists())
        self.assertEqual((moved / games.BIN / "dxgi.dll").read_bytes(), b"x")
        self.v.configure(enabled=True)
        self.assertTrue((moved / "sdk_mods/Demo/__init__.py").exists())

    def test_reconnect_keeps_unrecognised_mod_conflict(self):
        self.v.add([sample("Packed", True)])
        self.v.activate(["packed"], True)
        self.exe.unlink()
        dest = self.base / "clean"
        games.write(dest / games.BIN / "Borderlands2.exe", b"game")
        unowned = dest / "sdk_mods/Packed.sdkmod"
        games.write(unowned, b"other package")
        with self.assertRaises(FileExistsError):
            self.v.configure(root=str(dest))
        self.assertEqual(unowned.read_bytes(), b"other package")
        self.assertEqual(self.v.p["root"], str(self.root))
        self.assertFalse((dest / games.BIN / "ddraw.dll").exists())

    def test_move_between_two_live_installations(self):
        self.v.add([sample()])
        self.v.activate(["demo"], True)
        settings = self.root / "sdk_mods/settings/Demo.json"
        games.write(settings, b"edits")
        dest = self.base / "second installation"
        games.write(dest / games.BIN / "Borderlands2.exe", b"exe")
        self.v.configure(root=str(dest))
        self.assertTrue(self.exe.is_file())
        self.assertFalse(settings.exists())
        self.assertEqual((dest / "sdk_mods/settings/Demo.json").read_bytes(), b"edits")

    def test_distribution_refuses_nested_zip(self):
        folder = self.base / "bundle"
        inner = folder / "_internal/base_library.zip"
        games.write(inner, archive({"code.pyc": b"stub"}))
        with self.assertRaisesRegex(ValueError, "nested archive"):
            build_desktop.package(folder, self.base / "out.zip")

    def test_refresh_finds_both_and_ignores_core(self):
        mod = self.root / "sdk_mods/Enabled"
        games.write(mod / "__init__.py", b"active")
        games.write(mod / "assets/data", b"data")
        disabled = self.v.available / "Disabled.sdkmod"
        games.write(disabled, sample("Disabled", True)[1]["sdk_mods/Disabled.sdkmod"])
        self.assertEqual(self.v.refresh_local(), (1, 1, []))
        self.assertEqual(set(self.v.p["mods"]), {"enabled", "disabled"})
        self.assertTrue(self.v.p["mods"]["enabled"]["active"])
        self.assertFalse(self.v.p["mods"]["disabled"]["active"])
        self.assertEqual(self.v.refresh_local(), (0, 0, []))
        self.v.activate(["disabled"], True)
        self.assertFalse(disabled.exists())
        self.assertTrue((self.root / "sdk_mods/Disabled.sdkmod").is_file())
        self.v.activate(["enabled"], False)
        self.assertTrue((self.v.available / "Enabled/assets/data").is_file())
        self.assertFalse(mod.exists())
        self.assertEqual(self.v.refresh_local(), (0, 0, []))

    def test_refresh_detects_external_moves_and_edits(self):
        self.v.add([sample()])
        mod = self.v.available / "Demo"
        (mod / "pyproject.toml").write_bytes(b'[project]\nversion="2.0"')
        self.v.refresh_local()
        self.assertEqual(self.v.p["mods"]["demo"]["version"], "2.0")
        dest = self.root / "sdk_mods/Demo"
        mod.rename(dest)
        self.v.refresh_local()
        self.assertTrue(self.v.p["mods"]["demo"]["active"])
        dest.rename(mod)
        self.v.refresh_local()
        self.assertFalse(self.v.p["mods"]["demo"]["active"])
        self.v.change(lambda p: p["mods"].pop("demo"))
        self.assertFalse(mod.exists())
        self.assertEqual(self.v.refresh_local(), (0, 0, []))

    def test_refresh_zip_and_malformed(self):
        games.write(self.v.available / "A.zip", archive({"A/__init__.py": "hello"}))
        games.write(self.root / "sdk_mods/B.zip", archive({"B/__init__.py": "hello"}))
        bad = self.root / "sdk_mods/not_a_mod.sdkmod"
        games.write(bad, b"not a zip")
        on, off, warnings = self.v.refresh_local()
        self.assertEqual((on, off), (1, 1))
        self.assertEqual(len(warnings), 1)
        self.assertEqual(bad.read_bytes(), b"not a zip")
        self.assertTrue((self.v.available / "A/__init__.py").exists())
        self.assertTrue((self.root / "sdk_mods/B/__init__.py").exists())
        self.assertEqual(self.v.refresh_local(), (0, 0, warnings))
        self.v.activate(["a"], True)
        self.assertEqual(self.v.refresh_local(), (0, 0, warnings))

    def test_refresh_with_disabled_loader(self):
        self.v.configure(enabled=False)
        games.write(self.root / "sdk_mods/Extra/__init__.py", b"manual")
        self.v.refresh_local()
        self.assertFalse(self.v.p["enabled"])
        self.assertTrue(self.v.p["mods"]["extra"]["active"])
        self.assertFalse((self.root / "sdk_mods/Extra").exists())
        self.v.configure(enabled=True)
        self.assertEqual(
            (self.root / "sdk_mods/Extra/__init__.py").read_bytes(), b"manual"
        )

    def test_old_profile_migration(self):
        self.v.add([sample("Old", True)])
        old = self.v.p.copy()
        old.pop("mirrored")
        old["default"] = False
        vault.save(self.v.file, old)
        f = self.v.available / "Old.sdkmod"
        f.unlink()
        restored = Vault(self.app, self.base)
        restored.change(lambda p: None)
        self.assertTrue(f.is_file())
        self.assertTrue(restored.p["mirrored"])
        self.assertNotIn("default", restored.p)
        self.assertTrue(restored.p["enabled"])

    def test_sdk_and_dxvk_overwrite_only_supplied_files(self):
        self.v.reset()
        self.v.configure(root=str(self.root))
        unrelated = self.root / games.BIN / "custom.dll"
        games.write(unrelated, b"keep")
        dx = {games.BIN + k: b"DX" for k in ("dxgi.dll", "d3d9.dll")}
        for k in SDK | dx:
            games.write(self.root / k, b"pre-existing")
        self.v.install("sdk", "v3.8", SDK)
        self.v.install("dx", "v3.2", dx)
        for k, v in (SDK | dx).items():
            self.assertEqual((self.root / k).read_bytes(), v)
        self.v.configure(enabled=False, dx_on=False)
        games.write(self.root / games.BIN / "ddraw.dll", b"replacement")
        games.write(self.root / games.BIN / "d3d9.dll", b"other")
        self.v.configure(enabled=True, dx_on=True)
        self.assertEqual((self.root / games.BIN / "ddraw.dll").read_bytes(), b"one")
        self.assertEqual((self.root / games.BIN / "d3d9.dll").read_bytes(), b"DX")
        self.assertEqual(unrelated.read_bytes(), b"keep")

    def test_overwrite_failure_restores_original_files(self):
        dx = {games.BIN + k: b"DX" for k in ("dxgi.dll", "d3d9.dll")}
        for k in dx:
            games.write(self.root / k, b"original")
        apply = self.v.apply_file

        def fail(root, k, h):
            if k.endswith("dxgi.dll") and h == pkg.sha(b"DX"):
                raise OSError("simulated locked file")
            apply(root, k, h)

        with patch.object(self.v, "apply_file", fail), self.assertRaises(OSError):
            self.v.install("dx", "v3.2", dx)
        for k in dx:
            self.assertEqual((self.root / k).read_bytes(), b"original")
        self.assertFalse(self.v.p["dx_on"])
        self.assertFalse(self.v.journal.exists())

    def test_steam_manifest(self):
        games.write(
            self.base / "steamapps/appmanifest_49520.acf", b'"installdir" "BL2"'
        )
        with patch.object(games, "steam_dirs", return_value=[self.base]):
            self.assertEqual(games.detect(self.app), self.root)
            self.assertIsNone(games.detect("261640"))

    def test_profiles(self):
        for app, (_, exe, _) in games.GAMES.items():
            path = self.base / app / "test"
            games.write(path / games.BIN / exe, b"file")
            v = Vault(app, self.base)
            v.configure(root=str(path))
            v.add([sample("Test" + app)])
            self.assertEqual(list(v.p["mods"]), ["test" + app])

    def test_disable_preserves_changes(self):
        self.v.add([sample(), sample("Beta", True)])
        self.assertFalse((self.root / "sdk_mods/Demo").exists())
        self.v.activate(["demo", "beta"], True)
        mod = self.root / "sdk_mods/Demo"
        (mod / "extra.json").write_bytes(b"settings")
        (mod / "__init__.py").write_bytes(b"edited")
        settings = self.root / "sdk_mods/settings/Demo.json"
        settings.write_bytes(b"new")
        self.v.activate(["demo"], False)
        self.assertFalse(mod.exists())
        self.v.configure(enabled=False)
        self.assertFalse((self.root / "sdk_mods").exists())
        v = Vault(self.app, self.base)
        v.configure(enabled=True)
        v.activate(["demo"], True)
        self.assertEqual((mod / "extra.json").read_bytes(), b"settings")
        self.assertEqual((mod / "__init__.py").read_bytes(), b"edited")
        self.assertEqual(settings.read_bytes(), b"new")
        self.assertTrue((self.root / "sdk_mods/Beta.sdkmod").is_file())
        self.assertNotIn("keybinds", v.p["mods"])

    def test_clean_session(self):
        files = {games.BIN + k: b"dx" for k in ("dxgi.dll", "d3d9.dll")}
        self.v.install("dx", "v3", files)
        self.v.override(False)
        self.assertFalse((self.root / games.BIN / "ddraw.dll").exists())
        self.assertFalse((self.root / games.BIN / "dxgi.dll").exists())
        self.v.override(None)
        self.assertTrue((self.root / games.BIN / "ddraw.dll").exists())
        self.assertTrue((self.root / games.BIN / "dxgi.dll").exists())
        self.v.configure(enabled=False)
        self.v.override(True)
        self.assertTrue((self.root / games.BIN / "ddraw.dll").exists())
        self.v.override(None)
        self.assertFalse((self.root / games.BIN / "ddraw.dll").exists())

    def test_backup_restore_and_isolation(self):
        self.v.add([sample(), sample("Other", True)])
        self.v.activate(["demo"], True)
        unrelated = self.root / "sdk_mods/thirdparty.sdkmod"
        unrelated.write_bytes(b"keep")
        backup = self.base / "backup.zip"
        self.v.backup(backup)
        self.v.reset()
        self.assertEqual(unrelated.read_bytes(), b"keep")
        self.assertEqual(self.exe.read_bytes(), b"base")
        self.assertFalse(list(self.v.objects.iterdir()))
        self.v.restore(backup, self.root)
        self.assertFalse(self.v.p["mods"]["other"]["active"])
        self.assertTrue(self.v.p["mods"]["demo"]["active"])
        with self.assertRaises(ValueError):
            Vault("261640", self.base).restore(backup, self.root)

    def test_unmanaged_collision(self):
        self.v.add([sample("Test", True)])
        path = self.root / "sdk_mods/Test.sdkmod"
        path.write_bytes(b"untouched")
        with self.assertRaises(FileExistsError):
            self.v.activate(["test"], True)
        self.assertEqual(path.read_bytes(), b"untouched")
        self.assertFalse(self.v.p["mods"]["test"]["active"])

    def test_existing_settings(self):
        self.v.configure(enabled=False)
        f = self.root / "sdk_mods/settings/existing.json"
        games.write(f, b"other")
        self.v.configure(enabled=True)
        self.v.reset()
        self.assertEqual(f.read_bytes(), b"other")

    def test_rollback(self):
        apply = self.v.apply_file
        count = 0

        def fail(*args):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError("Test disk failure")
            apply(*args)

        with patch.object(self.v, "apply_file", fail), self.assertRaises(OSError):
            self.v.configure(enabled=False)
        for k, v in SDK.items():
            self.assertEqual((self.root / k).read_bytes(), v)
        self.assertFalse(self.v.journal.exists())

    def test_crash_recovery(self):
        with (
            patch.object(self.v, "apply_file", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.v.configure(enabled=False)
        self.assertTrue(self.v.journal.exists())
        v = Vault(self.app, self.base)
        v.recover()
        self.assertTrue(v.p["enabled"])
        self.assertFalse(v.journal.exists())

    def test_ini(self):
        for encoding in ["utf-16", "utf-8"]:
            before = "[Engine.Console]\r\nConsoleKey=Tilde ; note\r\nOther=20\r\n"
            self.ini.write_bytes(before.encode(encoding))
            self.assertEqual(games.console(self.app), "Tilde")
            self.v.change(lambda p: None, key="F6")
            self.assertEqual(
                (self.v.base / "WillowInput.ini.bak").read_bytes(),
                before.encode(encoding),
            )
            self.assertFalse(self.ini.with_suffix(".ini.mbemm.bak").exists())
            self.assertEqual(
                self.ini.read_bytes(), before.replace("Tilde", "F6").encode(encoding)
            )
            self.v.reset()
            self.assertEqual(self.ini.read_bytes(), before.encode(encoding))
            self.v.configure(root=str(self.root))

    def test_invalid_archives(self):
        for path in (
            "../bad",
            "C:/bad",
            "a/../bad",
            "a/CON.txt",
            "//server/bad",
            "a\\bad",
        ):
            with self.assertRaises(ValueError):
                pkg.readzip(archive({path: "bad"}))
        for name in ["keybinds", "settings", "mods_base"]:
            with self.assertRaises(ValueError):
                sample(name)
        with self.assertRaises(ValueError):
            pkg.parse("wrong.zip", archive({"text.txt": "bad"}))

    def test_malformed_backup(self):
        p = self.v.p.copy()
        p["loader"] = dict(p["loader"])
        p["loader"]["Binaries/Win32/Borderlands2.exe"] = "0" * 64
        with self.assertRaises(ValueError):
            vault.validate(p, self.app)

    def test_replacement_respects_panel_and_loader(self):
        newer = pkg.parse("Demo.sdkmod", archive({"Demo/__init__.py": b"replacement"}))
        self.v.add([sample("Demo", True)])
        game = self.root / "sdk_mods/Demo.sdkmod"
        local = self.v.available / "Demo.sdkmod"
        self.v.add([newer], replace="demo")
        self.assertFalse(self.v.p["mods"]["demo"]["active"])
        self.assertFalse(game.exists())
        self.assertEqual(local.read_bytes(), newer[1]["sdk_mods/Demo.sdkmod"])
        self.v.activate(["demo"], True)
        original = sample("Demo", True)
        self.v.add([original], replace="demo")
        self.assertFalse(local.exists())
        self.assertTrue(self.v.p["mods"]["demo"]["active"])
        self.assertEqual(game.read_bytes(), original[1]["sdk_mods/Demo.sdkmod"])
        self.v.configure(enabled=False)
        self.v.add([newer], replace="demo")
        self.assertFalse(self.v.p["enabled"])
        self.assertTrue(self.v.p["mods"]["demo"]["active"])
        self.assertFalse(game.exists())
        self.assertFalse(local.exists())
        self.v.configure(enabled=True)
        self.assertEqual(game.read_bytes(), newer[1]["sdk_mods/Demo.sdkmod"])

    def test_replacement_failure_preserves_package_and_status(self):
        original = sample()
        self.v.add([original])
        self.v.activate(["demo"], True)
        mod = self.root / "sdk_mods/Demo"
        with self.assertRaises(ValueError):
            self.v.add([sample("Other")], replace="demo")
        replacement = pkg.parse(
            "Demo.zip", archive({"Demo/__init__.py": b"new", "Demo/z.py": b"new"})
        )
        apply = self.v.apply_file

        def fail(root, k, h):
            if k.endswith("/z.py") and h:
                raise OSError("locked")
            apply(root, k, h)

        with patch.object(self.v, "apply_file", fail), self.assertRaises(OSError):
            self.v.add([replacement], replace="demo")
        stored = Vault(self.app, self.base).p["mods"]["demo"]
        self.assertTrue(stored["active"])
        self.assertEqual(stored["hash"], original[0]["hash"])
        self.assertFalse((mod / "z.py").exists())
        self.assertEqual(
            (mod / "__init__.py").read_bytes(), original[1]["sdk_mods/Demo/__init__.py"]
        )

    def test_folder_detection_and_archive_priority(self):
        folder = self.base / "Wrapper"
        data = archive({"Unpacked/__init__.py": b"# ZIP"})
        games.write(folder / "Demo.zip", data)
        games.write(folder / "notes.txt", b"readme")
        meta, payload = pkg.local(folder)
        self.assertEqual(meta["file"], "Demo.zip")
        self.assertEqual(payload, {"sdk_mods/Unpacked/__init__.py": b"# ZIP"})
        games.write(folder / "more.zip", data)
        with self.assertRaisesRegex(ValueError, "multiple archives"):
            pkg.local(folder)
        games.write(folder / "__init__.py", b"# Python")
        meta, payload = pkg.local(folder)
        self.assertEqual(meta["module"], "Wrapper")
        self.assertEqual(payload["sdk_mods/Wrapper/Demo.zip"], data)
        self.assertEqual(payload["sdk_mods/Wrapper/__init__.py"], b"# Python")

    def test_rar_github_links_and_assets(self):
        repo = "https://github.com/PyrexBLJ/blsdk-mods"
        path = "main/AudioControl/AudioControl1_0_1.rar"
        raw = "https://raw.githubusercontent.com/PyrexBLJ/blsdk-mods/" + path
        for url in (
            repo + "/blob/" + path + "?raw=true#L1",
            repo + "/raw/" + path,
            raw,
        ):
            self.assertEqual(pkg.options(url), [("AudioControl1_0_1.rar", raw, "", "")])
        release = {
            "tag_name": "1.0.1",
            "assets": [
                {
                    "name": "AudioControl.RAR",
                    "browser_download_url": repo
                    + "/releases/download/1.0.1/AudioControl.RAR",
                }
            ],
        }
        with patch.object(pkg, "latest", return_value=release):
            self.assertEqual(pkg.options(repo)[0][0], "AudioControl.RAR")
        with (
            patch.object(pkg, "latest", return_value={"assets": []}),
            patch.object(
                pkg,
                "api",
                side_effect=[
                    {"default_branch": "main"},
                    {"tree": [{"type": "blob", "path": path.split("/", 1)[1]}]},
                ],
            ),
        ):
            self.assertEqual(pkg.options(repo)[0][1], raw)

    def test_rar_rejects_bad_paths_duplicates_size_and_html(self):
        with patch.object(pkg, "rar_member") as extract:
            for name in ("../test", "C:/file", "Demo/../evil", "Demo/CON.ini"):
                with self.assertRaises(ValueError):
                    pkg.readrar(rar_archive([(name, b"test")]))
            with self.assertRaises(ValueError):
                pkg.readrar(rar_archive([("A", b"1"), ("a", b"2")]))
            with self.assertRaises(ValueError):
                pkg.readrar(rar_archive([("A", b"123")]), limit=2)
            with self.assertRaises(ValueError):
                pkg.parse("Demo.rar", b"<html>")
            extract.assert_not_called()

    @unittest.skipUnless(
        any(exe.is_file() for exe, _ in pkg.rar_tools()),
        "Requires Windows tar or bsdtar",
    )
    def test_rar_import_refresh_update_and_deploy(self):
        code = b'class Test(ModMenu.SDKMod):\r\n    Name: str = "Test Mod"\r\n    Version: str = "1.0.1"\r\n'
        data = rar_archive([("Test/__init__.py", code), ("Test/test.txt", b"\x00\xff")])
        url = "https://github.com/example/mods/blob/main/Test.rar"
        with patch.object(pkg, "fetch", return_value=data) as fetch:
            meta, files = pkg.download(pkg.options(url)[0])
            fetch.assert_called_once_with(
                "https://raw.githubusercontent.com/example/mods/main/Test.rar", ""
            )
            self.assertEqual(meta["name"], "Test Mod")
            self.assertEqual(meta["version"], "1.0.1")
            self.assertEqual(meta["hash"], pkg.sha(data))
            self.assertEqual(files["sdk_mods/Test/test.txt"], b"\x00\xff")
            self.assertFalse(meta["active"])
            with patch.object(pkg, "latest", side_effect=OSError):
                self.assertEqual(pkg.probe(meta), "current")
            self.v.add([(meta, files)])
            self.v.activate(["test"], True)
            self.assertEqual(
                (self.root / "sdk_mods/Test/__init__.py").read_bytes(), code
            )
        games.write(
            self.v.available / "Bravo.rar",
            rar_archive([("Bravo/__init__.py", b"file")]),
        )
        self.assertEqual(self.v.refresh_local(), (0, 1, []))
        self.assertEqual(self.v.refresh_local(), (0, 0, []))

    def test_loader_removal_survives_restart_backup_and_keeps_mods(self):
        self.v.add([sample("Alpha"), sample("Beta", True)])
        self.v.activate(["alpha"], True)
        self.v.install(
            "dx", "v2", {games.BIN + "dxgi.dll": b"g", games.BIN + "d3d9.dll": b"d"}
        )
        mod = self.root / "sdk_mods/Alpha/__init__.py"
        config = self.root / "sdk_mods/settings/Alpha.json"
        patch = self.root / games.BIN / "dxgi.dll"
        games.write(mod, b"modified")
        games.write(config, b"custom")
        self.v.remove_loader()
        self.assertFalse(mod.exists() or config.exists())
        self.assertFalse((self.root / games.BIN / "ddraw.dll").exists())
        self.assertEqual(patch.read_bytes(), b"g")
        self.assertTrue((self.v.available / "Beta.sdkmod").exists())
        v = Vault(self.app, self.base)
        self.assertTrue(v.p["loader_removed"])
        self.assertFalse(v.p["sdk"] or v.p["enabled"] or v.p["loader"])
        self.assertTrue(v.p["mods"]["alpha"]["active"])
        backup = self.base / "removed.zip"
        v.backup(backup)
        v.reset()
        v.restore(backup, self.root)
        self.assertTrue(v.p["loader_removed"])
        v.install("sdk", "v3", SDK)
        self.assertEqual(mod.read_bytes(), b"modified")
        self.assertEqual(config.read_bytes(), b"custom")
        self.assertTrue((v.available / "Beta.sdkmod").exists())
        self.assertEqual(patch.read_bytes(), b"g")
        self.assertNotIn("loader_removed", v.p)

    def test_update(self):
        m, _ = sample("Demo", True)
        m["url"] = "https://github.com/test/test/raw/main/Demo.sdkmod"
        release = {
            "tag_name": "v2.0",
            "assets": [
                {
                    "name": "Demo.sdkmod",
                    "digest": "sha256:" + "0" * 64,
                    "browser_download_url": "https://github.com/test/test/releases/download/v2.0/Demo.sdkmod",
                }
            ],
        }
        with patch.object(pkg, "latest", return_value=release):
            self.assertEqual(pkg.probe(m), "update")
            release["assets"][0]["digest"] = "sha256:" + m["hash"]
            self.assertEqual(pkg.probe(m), "current")

    def test_live_process_block(self):
        with (
            patch.object(games, "running", return_value=[object()]),
            self.assertRaises(RuntimeError),
        ):
            self.v.reset()
        self.assertTrue(self.v.p["enabled"])

    def test_frozen_paths_and_distribution(self):
        bundle = self.base / "Portable MBEMM"
        exe = bundle / "MBEMM.exe"
        games.write(exe, b"placeholder")
        games.write(bundle / "_internal/icons/back.webp", b"icon")
        with (
            patch.object(vault.sys, "frozen", True, create=True),
            patch.object(vault.sys, "executable", str(exe)),
        ):
            self.assertEqual(
                vault.data_directory(bundle / "_internal/vault.py"), bundle / "Data"
            )
        out = self.base / "app.zip"
        build_desktop.package(bundle, out)
        with zipfile.ZipFile(out) as z:
            self.assertEqual(
                set(z.namelist()),
                {"MBEMM/MBEMM.exe", "MBEMM/_internal/icons/back.webp"},
            )
        games.write(bundle / "Data/settings.json", b"private")
        with self.assertRaises(ValueError):
            build_desktop.package(bundle, self.base / "private.zip")

    def test_manager_update(self):
        data = archive(
            {"MBEMM/" + f: (bootstrap.HERE / f).read_bytes() for f in bootstrap.FILES}
        )
        with patch.object(bootstrap, "CACHE", self.base):
            with self.assertRaises(ValueError):
                bootstrap.stage("v0.1.1", data, "bad")
            staged = bootstrap.stage("v0.1.1", data, "sha256:" + pkg.sha(data))
            self.assertTrue((staged / "main.py").is_file())


if __name__ == "__main__":
    unittest.main()
