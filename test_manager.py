"""Offline tests. Never opens Steam or writes to a real installation."""

import errno
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import bootstrap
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
