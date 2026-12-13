"""Package only the files intended for distribution."""

import base64
import os
import zipfile

from bootstrap import FILES, HERE, VERSION

if __name__ == "__main__":
    if (
        os.getenv("GITHUB_REF_TYPE") == "tag"
        and os.environ["GITHUB_REF_NAME"] != "v" + VERSION
    ):
        raise SystemExit("Set VERSION in packages.py to match the release tag")
    with zipfile.ZipFile(HERE / "MBEMM.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for file in FILES + [
            "Run MBEMM.bat",
            "Build Windows.bat",
            "build_desktop.py",
            "standalone.py",
            "desktop_update.py",
            "requirements-build.txt",
            "Portable Readme.txt",
            "Licenses/Qt.txt",
            "Licenses/LGPL-3.txt",
            "Licenses/GPL-3.txt",
            "bootstrap.py",
            "README.md",
            "test_manager.py",
            "test_window.py",
            "release.py",
            ".github/workflows/release.yml",
            ".gitignore",
        ]:
            if file == "widgets.py":
                # v0.1.0 only unpacks filenames it knows. Supply the same images
                # inside widgets.py for users upgrading through that launcher.
                icons = {
                    name: base64.b64encode(
                        (HERE / "icons" / (name.lower() + ".webp")).read_bytes()
                    ).decode("ascii")
                    for name in ("Back", "Forward", "Refresh")
                }
                source = (HERE / file).read_text(encoding="utf-8")
                z.writestr(
                    "MBEMM/" + file,
                    source.replace(
                        "_embedded_icons = {}", "_embedded_icons = " + repr(icons)
                    ),
                )
            else:
                z.write(HERE / file, "MBEMM/" + file)
