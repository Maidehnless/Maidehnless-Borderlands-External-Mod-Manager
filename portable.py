"""Portable startup and one-time migration. Only standard-library imports here."""

import errno
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Only these top-level names were owned by the old manager.
LEGACY_NAMES = {
    "49520",
    "261640",
    "1712840",
    "Backups",
    "manager.log",
    "settings.json",
    "runtime",
    "versions",
}


def legacy_folder():
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / "MBEMM" if base and Path(base).is_absolute() else None


def check_path(path):
    if path.is_symlink() or path.is_junction():
        raise RuntimeError(f"Cannot safely migrate a linked folder or file: {path}")


def file_hash(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").digest()


def inventory(source):
    """Do not traverse links or assume other files belong to MBEMM."""
    files, dirs = [], []

    def visit(path):
        check_path(path)
        if path.is_dir():
            dirs.append(path.relative_to(source))
            for child in sorted(path.iterdir()):
                visit(child)
        elif path.is_file():
            files.append(path.relative_to(source))
        else:
            raise RuntimeError(f"Unsupported file in the old MBEMM folder: {path}")

    for name in sorted(LEGACY_NAMES):
        entry = source / name
        if entry.exists() or entry.is_symlink():
            visit(entry)
    return files, dirs


def copy_verified(source, data, files, dirs):
    """Publish a complete copy before retiring any originals on another volume."""
    digests = {}
    with tempfile.TemporaryDirectory(prefix=".mbemm-move-", dir=data.parent) as stage:
        incoming = Path(stage) / "Data"
        incoming.mkdir()
        for rel in dirs:
            (incoming / rel).mkdir()
        for rel in files:
            shutil.copy2(source / rel, incoming / rel)
            digest = file_hash(incoming / rel)
            if digest != file_hash(source / rel):
                raise RuntimeError(
                    f"Migration verification failed. Original retained: {rel}"
                )
            digests[rel] = digest
        if (source / "manager.lock").exists() or inventory(source) != (
            files,
            dirs,
        ):
            raise RuntimeError(
                "Old data changed during migration. Close MBEMM and try again."
            )
        if data.exists():
            raise RuntimeError(
                "A local Data folder appeared during migration. Neither copy was replaced."
            )
        incoming.rename(data)
    # Keep changed, locked, unknown or newly added files untouched.
    for rel in files:
        try:
            original = source / rel
            check_path(original)
            if file_hash(original) == digests[rel]:
                original.unlink()
        except (OSError, RuntimeError) as exc:
            print("Retained original:", exc)
    for directory in [*(source / d for d in reversed(dirs)), source]:
        try:
            directory.rmdir()
        except OSError:
            pass
    if source.exists():
        print("Some files were left in the old folder. Review", source)


def migrate(source, data):
    """Move an old installation once. Existing portable profiles always win."""
    if source is None or not source.is_dir():
        return False
    check_path(source)
    if source.resolve() == data.resolve() or source.resolve() in data.resolve().parents:
        raise RuntimeError(
            "Extract MBEMM outside the old AppData folder before upgrading."
        )
    if (source / "manager.lock").exists():
        raise RuntimeError(
            "Close the old MBEMM before moving its files. The old manager.lock is present."
        )
    entries = {item.name for item in source.iterdir()}
    if not entries.intersection(LEGACY_NAMES):
        return False
    print("Moving existing MBEMM data to", data, flush=True)
    if entries <= LEGACY_NAMES:
        for entry in source.iterdir():
            check_path(entry)
        # A rename on the same volume is atomic, including any pending undo journal.
        try:
            source.rename(data)
            return True
        except OSError as exc:
            if exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != 17:
                raise
    files, dirs = inventory(source)
    copy_verified(source, data, files, dirs)
    return True


def prepare(data, source):
    check_path(data)
    if not data.exists() or not any(data.iterdir()):
        if data.exists():
            data.rmdir()
        migrate(source, data)
    data.mkdir(exist_ok=True)
    for name in ("Temp", "versions", "runtime"):
        check_path(data / name)
    (data / "Temp").mkdir(exist_ok=True)
    # Fail here with a useful explanation instead of falling back to AppData.
    with tempfile.TemporaryFile(dir=data / "Temp"):
        pass


def setup():
    data = HERE / "Data"
    prepare(data, legacy_folder())
    runtime = data / "runtime"
    exe = runtime / "Scripts" / "python.exe"
    env = os.environ.copy()
    env.update(
        PIP_NO_CACHE_DIR="1",
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        TEMP=str(data / "Temp"),
        TMP=str(data / "Temp"),
        TMPDIR=str(data / "Temp"),
    )

    def works(code):
        try:
            return (
                exe.is_file()
                and subprocess.run(
                    [str(exe), "-B", "-c", code],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                ).returncode
                == 0
            )
        except OSError:
            return False

    if not works(
        "import sys,struct;sys.exit(not ((3,12)<=sys.version_info[:2]<=(3,14) and struct.calcsize('P')==8))"
    ):
        print("Setting up the Python runtime in", runtime, flush=True)
        subprocess.run(
            [sys.executable, "-B", "-m", "venv", str(runtime)], env=env, check=True
        )
    # Use python -m pip. The pip.exe shortcut may reference the old location
    # after moving the MBEMM folder.
    if not works(
        "import PySide6.QtWebEngineWidgets,psutil,packaging,rarfile;assert rarfile.__version__=='4.5' and PySide6.__version__=='6.11.3'"
    ):
        print("Installing MBEMM dependencies. This can take a few minutes.", flush=True)
        subprocess.run(
            [
                str(exe),
                "-m",
                "pip",
                "install",
                "--no-cache-dir",
                "--disable-pip-version-check",
                "-r",
                str(HERE / "requirements.txt"),
            ],
            env=env,
            check=True,
        )


if __name__ == "__main__":
    try:
        setup()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print("Portable setup failed:", exc)
        print("Use a writable MBEMM folder and make sure the old manager is closed.")
        sys.exit(1)
