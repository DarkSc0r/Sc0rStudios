"""Scan staged files and existing commits for common secret/private-file patterns."""
from __future__ import annotations
import re
import subprocess
import sys

PATTERNS = {
    "credential": r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----|(?:gh[pousr]_[A-Za-z0-9]{25,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[A-Z0-9]{16}|sk-(?:proj-)?[A-Za-z0-9_-]{28,})",
    "literal credential": r"\b(?:api[_-]?key|password|auth[_-]?token|secret)\s*[:=]\s*['\"][A-Za-z0-9_+./=-]{12,}['\"]",
    "personal machine path": r"\b[A-Za-z]:[/\\]+Users[/\\]+(?!Public(?:[/\\]|$))[^/\\\r\n]+[/\\]",
}
PRIVATE = {"data", "models", ".venv", "results", "tools-bin", "incoming", "voiceovers", "musicimports", "runs"}
ALLOWED = {".py", ".css", ".js", ".html", ".json", ".md", ".txt", ".ps1", ".cmd", ".yml"}
ROOT_FILES = {"VERSION", ".gitattributes", ".gitignore"}


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def scan():
    targets = []
    for line in git("ls-files", "-s", "-z").decode("utf-8").split("\0"):
        if line:
            metadata, name = line.split("\t", 1)
            targets.append(("staged", name, metadata.split()[1]))
    for commit in git("rev-list", "--all").decode().splitlines():
        for entry in git("ls-tree", "-r", "-z", commit).decode("utf-8").split("\0"):
            if entry:
                metadata, name = entry.split("\t", 1)
                targets.append((commit[:7], name, metadata.split()[2]))
    checked = set()
    failed = False
    from pathlib import PurePosixPath
    for origin, name, blob in targets:
        if (name, blob) in checked:
            continue
        checked.add((name, blob))
        p = PurePosixPath(name)
        banned = PRIVATE.intersection(part.lower() for part in p.parts)
        if banned or (p.suffix.lower() not in ALLOWED and p.name not in ROOT_FILES):
            print(f"{origin}: {name}: excluded file type or directory", file=sys.stderr)
            failed = True
            continue
        try:
            data = git("cat-file", "blob", blob).decode("utf-8-sig")
        except UnicodeDecodeError:
            print(f"{origin}: {name}: contains non-text data", file=sys.stderr)
            failed = True
            continue
        for category, expression in PATTERNS.items():
            if re.search(expression, data, flags=re.IGNORECASE):
                print(f"{origin}: {name}: review {category}", file=sys.stderr)
                failed = True
    if failed:
        return 1
    print(f"Public tree check passed for {len(checked)} distinct staged or historical files")
    return 0


if __name__ == "__main__":
    sys.exit(scan())
