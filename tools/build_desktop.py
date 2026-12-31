"""Create deterministic local Windows package candidates from a pinned Git commit."""
import argparse
import hashlib
from importlib.metadata import distribution
import io
import json
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ("python.exe", "python312.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt")
SOURCE = re.compile(r"^(studio/[a-zA-Z0-9_]+\.py|web/[a-zA-Z0-9_.-]+\.(html|css|js)|LICENSE-PENDING\.md)$")
VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}-dev\.[0-9]{1,6}")
EPOCH = (2020, 1, 1, 0, 0, 0)


def entry(name, data, archive):
    member = ZipInfo(name, EPOCH)
    member.compress_type = ZIP_DEFLATED
    archive.writestr(member, data, compresslevel=3)


def tracked(ref):
    commit = subprocess.check_output(["git", "rev-parse", "--verify", ref+"^{commit}"], cwd=ROOT, text=True).strip()
    source = subprocess.check_output(["git", "archive", "--format=zip", commit, "studio", "web", "LICENSE-PENDING.md"], cwd=ROOT)
    with ZipFile(io.BytesIO(source)) as archive:
        files = {f"App/{name}":archive.read(name) for name in archive.namelist() if SOURCE.fullmatch(name)}
    if "App/studio/desktop_backend.py" not in files:
        raise ValueError("Choose a reviewed desktop-compatible checkpoint")
    return commit,files


def site_packages(requirements):
    resolved = {}
    while requirements:
        name = requirements.pop()
        item = distribution(name)
        key = item.metadata["Name"].lower().replace("_", "-")
        if key in resolved:
            continue
        resolved[key] = item
        for specification in item.requires or ():
            dependency = Requirement(specification)
            if dependency.marker is None or dependency.marker.evaluate({"extra":""}):
                requirements.append(dependency.name)
    return resolved


def bundled_files(optional_whisper):
    if sys.version_info[:2] != (3, 12) or sys.platform != "win32":
        raise ValueError("Build with the pinned Windows CPython 3.12 environment")
    base = Path(sys.base_prefix)
    files = {f"Runtime/{name}":base/name for name in RUNTIME}
    for name in ("DLLs", "Lib", "tcl"):
        directory = base/name
        for path in directory.rglob("*"):
            relative = path.relative_to(base)
            if path.is_file() and not set(relative.parts).intersection(
                    {"__pycache__", "test", "tests", "site-packages", "ensurepip", "idlelib"}):
                files["Runtime/"+relative.as_posix()] = path
    dependencies = ["fastapi","uvicorn","pillow","python-multipart","jsonschema"]
    if optional_whisper:
        dependencies.append("faster-whisper")
    resolved = site_packages(dependencies)
    for item in resolved.values():
        root = item.locate_file("").resolve()
        for item_path in item.files or ():
            path = item.locate_file(item_path).resolve()
            if (path.is_file() and path.is_relative_to(root) and "__pycache__" not in item_path.parts
                    and path.suffix not in {".pyc", ".pth"}):
                files["Runtime/Lib/site-packages/"+path.relative_to(root).as_posix()] = path
    return files,{key:item.version for key,item in sorted(resolved.items())}


def icon(path):
    from PIL import Image, ImageDraw
    canvas = Image.new("RGBA",(256,256), "#141618")
    draw = ImageDraw.Draw(canvas)
    draw.polygon([(24,69),(69,24),(231,24),(231,187),(187,231),(24,231)],fill="#343a40")
    draw.polygon([(34,73),(73,34),(221,34),(221,183),(183,221),(34,221)],fill="#222529")
    draw.line([(34,73),(73,34),(127,34)],fill="#ff9000",width=10)
    draw.line([(221,184),(183,221),(128,221)],fill="#56cbd9",width=10)
    draw.polygon([(63,88),(99,88),(118,105),(118,151),(99,168),(63,168)],fill="#fff4dc")
    draw.polygon([(79,104),(93,104),(102,112),(102,144),(93,152),(79,152)],fill="#222529")
    draw.line([(190,96),(145,96),(137,104),(137,120),(145,128),(181,128),(190,137),(190,151),(182,160),(135,160)],
              fill="#fff4dc",width=15,joint="curve")
    canvas.save(path,sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ref")
    parser.add_argument("--version")
    parser.add_argument("--date")
    notes_source=parser.add_mutually_exclusive_group()
    notes_source.add_argument("--notes", type=Path)
    notes_source.add_argument("--draft-notes-from")
    parser.add_argument("--whisper", action="store_true")
    parser.add_argument("--icon-only", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    icon(args.out/"dark-sc0r.ico")
    if args.icon_only:
        return
    if not all((args.ref,args.version,args.date,args.notes or args.draft_notes_from)) or not VERSION.fullmatch(args.version):
        parser.error("Supply a reviewed commit, development version, date and release notes or their baseline")
    commit, source = tracked(args.ref)
    runtime, packages = bundled_files(args.whisper)
    if args.draft_notes_from:
        from draft_desktop_notes import draft
        notes = draft(args.draft_notes_from,commit,()).strip()
    else:
        notes = args.notes.read_text(encoding="utf-8-sig").strip()
    if len(notes) > 12000 or not notes:
        raise ValueError("Provide concise release notes for review")
    source["App/BUILD.json"] = json.dumps({"commit":commit,"version":args.version,
        "python":sys.version.split()[0],"dependencies":packages},sort_keys=True).encode()
    archive = args.out/f"DarkSc0rStudio-{args.version}-win-x64.zip"
    files = {**source,**runtime}
    index = {}
    with ZipFile(archive,"w",allowZip64=True) as out:
        for name, value in sorted(files.items()):
            content = value.read_bytes() if isinstance(value,Path) else value
            entry(name,content,out)
            index[name] = hashlib.sha256(content).hexdigest()
        inventory = json.dumps(index,sort_keys=True,separators=(",",":")).encode()
        entry("inventory.json",inventory,out)
    with archive.open("rb") as source_file:
        digest = hashlib.file_digest(source_file,"sha256").hexdigest()
    metadata = {"version":args.version,"channel":"development","commit":commit,"date":args.date,
                "package":archive.name,"bytes":archive.stat().st_size,"sha256":digest,
                "inventorySha256":hashlib.sha256(inventory).hexdigest(),"notes":notes}
    (args.out/(args.version+".candidate.json")).write_text(json.dumps(metadata,indent=2),encoding="utf8")
    print(archive.name, digest)


if __name__ == "__main__":
    main()
