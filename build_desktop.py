"""Build in a fresh location, verify the executable and distribute only the clean bundle."""

import hashlib
import importlib.metadata
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from bootstrap import FILES, HERE, VERSION


def build(stage):
    icon_args = [
        arg
        for f in FILES
        if f.startswith("icons/")
        for arg in ("--add-data", f"{HERE / f}:icons")
    ]
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onedir",
            # Collect the Python runtime modules as individual .pyc files.
            "--debug=noarchive",
            "--windowed",
            "--noupx",
            "--name",
            "MBEMM",
            "--workpath",
            str(stage / "work"),
            "--distpath",
            str(stage / "output"),
            "--specpath",
            str(stage),
            *icon_args,
            "standalone.py",
        ],
        cwd=HERE,
        check=True,
    )
    bundle = stage / "output" / "MBEMM"
    exe = bundle / ("MBEMM.exe" if os.name == "nt" else "MBEMM")
    subprocess.run([str(exe), "--smoke-test"], cwd=stage, check=True, timeout=75)
    if (bundle / "Data").exists():
        raise RuntimeError(
            "Unexpected profile data in the build. Stopping before packaging."
        )
    return bundle


def notices(bundle):
    for file in ("Qt.txt", "LGPL-3.txt", "GPL-3.txt"):
        (bundle / "Licenses").mkdir(exist_ok=True)
        shutil.copyfile(HERE / "Licenses" / file, bundle / "Licenses" / file)
    # Keep the package-supplied licence texts alongside the portable app.
    for package in (
        "PySide6",
        "PySide6_Essentials",
        "PySide6_Addons",
        "shiboken6",
        "psutil",
        "packaging",
        "rarfile",
        "pyinstaller",
    ):
        dist = importlib.metadata.distribution(package)
        for f in dist.files or []:
            if f.parts[0].endswith(".dist-info") and f.name.lower().startswith(
                ("license", "copying", "notice")
            ):
                dest = bundle / "Licenses" / package / f.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dist.locate_file(f), dest)
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.exists():
        shutil.copyfile(python_license, bundle / "Licenses" / "Python.txt")


def package(bundle, target):
    """Export a complete app folder. Never read the developer's Data directory."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(bundle.rglob("*")):
            rel = f.relative_to(bundle)
            if rel.parts[0].casefold() == "data":
                raise ValueError("Refusing to include profiles in a public build.")
            if f.is_file():
                if f.suffix.lower() in {
                    ".zip",
                    ".rar",
                    ".7z",
                    ".tar",
                    ".gz",
                    ".bz2",
                    ".xz",
                }:
                    raise ValueError(
                        f"Unexpected nested archive in the portable build: {rel}"
                    )
                z.write(f, "MBEMM/" + rel.as_posix())
    with zipfile.ZipFile(target) as z:
        if z.testzip() is not None:
            raise ValueError("The portable ZIP failed its integrity check.")


def main():
    if (
        os.name != "nt"
        or platform.machine().lower() not in ("amd64", "x86_64")
        or sys.maxsize <= 2**32
    ):
        raise SystemExit(
            "Build the Windows x64 ZIP on 64-bit Windows with 64-bit Python."
        )
    output = HERE / "dist"
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as folder:
        stage = Path(folder)
        bundle = build(stage)
        notices(bundle)
        shutil.copyfile(HERE / "Portable Readme.txt", bundle / "Readme.txt")
        archive = stage / "MBEMM-Windows-x64.zip"
        package(bundle, archive)
        with archive.open("rb") as f:
            checksum = hashlib.file_digest(f, "sha256").hexdigest()
        result = archive.replace(output / archive.name)
        print(f"MBEMM v{VERSION} built and checked. Share {result}")
        print("SHA-256", checksum)


if __name__ == "__main__":
    main()
