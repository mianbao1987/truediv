"""Assemble the offline x64 test installer from verified Windows runtimes."""

import hashlib
from pathlib import Path
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/cn"
STAGE = BUILD / "stage"
ENGINE = STAGE / "resources/engine"


def extract(name, sha, dest):
    archive = BUILD / name
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
            raise ValueError(f"Unexpected checksum for {name}")
    with zipfile.ZipFile(archive) as z:
        for f in z.namelist():
            if f.startswith("locales/") and f not in {"locales/zh-CN.pak", "locales/en-US.pak"}:
                continue
            if f != "resources/default_app.asar":
                z.extract(f, dest)


def build():
    if STAGE.exists():
        shutil.rmtree(STAGE)
    extract("electron.zip", "2ba6223afa9121f42831fefe92c434334907540165294fc56697449d12e7cfe9", STAGE)
    (STAGE / "electron.exe").rename(STAGE / "TrueDivCN.exe")
    extract("python.zip", "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3", ENGINE)
    (ENGINE / "python312._pth").write_text("python312.zip\n.\nsite-packages\nimport site\n", encoding="ascii")
    shutil.copytree(
        BUILD / "site",
        ENGINE / "site-packages",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "bin", ".DS_Store", "opencv_videoio_ffmpeg*.dll"),
    )
    for file in ("cv2/cv2.pyd", "mss/windows/__init__.py", "PIL/Image.py", "numpy/__init__.py"):
        if not (ENGINE / "site-packages" / file).is_file():
            raise FileNotFoundError(file)
    app = STAGE / "resources/app"
    app.mkdir()
    for f in (ROOT / "cnclient/ui").iterdir():
        if not f.name.startswith(".") and f.suffix in {".cjs", ".js", ".html", ".css", ".json"}:
            shutil.copy2(f, app)
    tracked = subprocess.check_output(
        ["git", "ls-files", "data/cache", "data/digits", "truediv"], cwd=ROOT, text=True
    )
    files = [
        ROOT / name
        for name in tracked.splitlines()
        if not name.startswith("truediv/") or name.endswith((".py", ".json"))
    ]
    for f in [*files, *(ROOT / "cnclient").glob("*.py")]:
        target = ENGINE / f.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
    for name in (
        "LICENSE",
        "LICENSE-EXCEPTION",
        "docs/cn-desktop.md",
        "tools/build_cn.py",
        "tools/cn-installer.nsi",
    ):
        shutil.copy2(ROOT / name, ENGINE)
    shutil.copy2(ROOT / "overlay/installer/icon.ico", STAGE)
    subprocess.run(["makensis", "-NOCD", "-V2", str(ROOT / "tools/cn-installer.nsi")], cwd=BUILD, check=True)


if __name__ == "__main__":
    build()
