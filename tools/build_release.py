from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
DOCS = ("README.md", "START_HERE.md", "DEVELOPMENT_STATUS.md", "CHANGELOG.md", "LICENSE-PENDING.md")
LAUNCH = ("VERSION", "requirements.txt", "Start-Studio.cmd", "Setup-Studio.ps1")


def release_files():
    files = [ROOT / name for name in DOCS + LAUNCH]
    for pattern in ("studio/*.py", "web/*.html", "web/*.css", "web/*.js", "examples/*.example.json"):
        files.extend(ROOT.glob(pattern))
    return sorted(files, key=lambda path: path.relative_to(ROOT).as_posix())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT/"dist")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    version = (ROOT/"VERSION").read_text(encoding="utf-8").strip()
    archive = args.out/f"DarkSc0rStudio-{version}-windows.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=9) as out:
        for path in release_files():
            if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(ROOT):
                raise ValueError("Invalid package member " + str(path))
            entry = ZipInfo(path.relative_to(ROOT).as_posix(), date_time=(2020,1,1,0,0,0))
            entry.compress_type = ZIP_DEFLATED
            out.writestr(entry, path.read_text(encoding="utf-8-sig").encode("utf-8"), compresslevel=9)
    with ZipFile(archive) as source:
        assert source.testzip() is None
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n",encoding="ascii")
    print(archive)

if __name__ == "__main__":
    main()
