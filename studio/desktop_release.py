"""Deterministic metadata and release-note formatting shared by build tooling."""
from hashlib import sha256
import json
import re
from zipfile import ZIP_DEFLATED, ZipInfo

CATEGORIES = {"feat": "New features", "fix": "Bug fixes", "perf": "Performance"}
ORDER = ("New features", "Improvements", "Bug fixes", "Performance", "Known issues")
ARCHIVE_EPOCH = (2020, 1, 1, 0, 0, 0)


def compose_draft_notes(subjects, roadmap):
    sections = {name: [] for name in ORDER}
    for subject in [*subjects, *roadmap]:
        prefix, separator, action = subject.partition(":")
        label = prefix.split("(")[0]
        action = re.sub(r"[\x00-\x1f\x7f]", "", action if separator else subject).strip()
        category = CATEGORIES.get(label, "Improvements")
        if action and len(action) <= 180 and action not in sections[category]:
            sections[category].append(action)
    paragraphs = [name + "\n" + "\n".join("- " + line for line in sections[name]) for name in ORDER]
    return "\n\n".join(["DRAFT FOR REVIEW", *paragraphs, "Testing instructions"]) + "\n"


def archive_entry(archive, name, data):
    member = ZipInfo(name, ARCHIVE_EPOCH)
    member.compress_type = ZIP_DEFLATED
    archive.writestr(member, data, compresslevel=3)


def inventory_bytes(files):
    return json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf8")


def development_candidate(version, commit, date, archive, length, digest, inventory, notes):
    return {"version": version, "channel": "development", "commit": commit, "date": date,
            "package": archive, "bytes": length, "sha256": digest,
            "inventorySha256": sha256(inventory).hexdigest(), "notes": notes}
