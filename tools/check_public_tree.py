"""Scan staged files and existing commits for common secret/private-file patterns."""
from __future__ import annotations
import argparse
import re
import subprocess
import sys

PATTERNS = {
    "credential": r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----|(?:gh[pousr]_[A-Za-z0-9]{25,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[A-Z0-9]{16}|sk-(?:proj-)?[A-Za-z0-9_-]{28,})",
    "literal credential": r"\b(?:api[_-]?key|password|auth[_-]?token|secret)\s*[:=]\s*['\"][A-Za-z0-9_+./=-]{12,}['\"]",
    "webhook credential": r"https://(?:discord[.]com|discordapp[.]com)/api/(?:v[0-9]+/)?webhooks/[0-9]{15,25}/[A-Za-z0-9_-]{20,}|https://hooks[.]slack[.]com/services/[A-Z0-9]+/[A-Z0-9]+/[A-Za-z0-9]{16,}",
    "private network credential": r"tskey-(?:auth|api|client)-[A-Za-z0-9_-]{12,}",
    "private tailnet hostname": r"[A-Za-z0-9-]+[.]tail[a-f0-9]{5,}[.]ts[.]net",
    "embedded access credential": r"https?://[^\\s/:]+:[^\\s/@]+@|(?:ghr_|ghu_|xox[baprs]-)[A-Za-z0-9_-]{16,}",
    "personal machine path": r"\b[A-Za-z]:[/\\]+Users[/\\]+(?!Public(?:[/\\]|$))[^/\\\r\n]+[/\\]",
}
PRIVATE = {"data", "models", ".venv", "results", "tools-bin", "incoming", "voiceovers", "musicimports",
           "runs", "recordings", "vods", "logs", "transcripts", ".hf-cache", ".uv-cache"}
PRIVATE_NAMES = re.compile(r"[.]local(?:[.]|$)|[-_](?:private|secret)[.]|^[.]env(?:[.]|$)",re.IGNORECASE)
CONTACT = re.compile(r"(?<![a-z0-9_])[a-z0-9][a-z0-9._%+-]*@([a-z0-9-]+(?:[.][a-z0-9-]+)+)",re.IGNORECASE)
EXAMPLE_DOMAINS = {"example.com","example.org","example.net","example.invalid","users.noreply.github.com"}
ALLOWED = {".py", ".css", ".js", ".html", ".json", ".md", ".txt", ".ps1", ".cmd", ".yml"}
ROOT_FILES = {"VERSION", ".gitattributes", ".gitignore"}


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def scan(refs=None, *, check_identity=False):
    targets = []
    for line in git("ls-files", "-s", "-z").decode("utf-8").split("\0"):
        if line:
            metadata, name = line.split("\t", 1)
            targets.append(("staged", name, metadata.split()[1]))
    revisions = [git("rev-parse","--verify",ref+"^{commit}").decode().strip()
                 for ref in refs] if refs else ["--all"]
    for commit in git("rev-list", *revisions).decode().splitlines():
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
        desktop_source = len(p.parts)==2 and p.parts[0]=="desktop" and p.suffix.lower() in {".cs",".csproj"}
        if banned or PRIVATE_NAMES.search(p.name) or (p.suffix.lower() not in ALLOWED and p.name not in ROOT_FILES and not desktop_source):
            print(f"{origin}: {name}: excluded file type or directory", file=sys.stderr)
            failed = True
            continue
        try:
            data = git("cat-file", "blob", blob).decode("utf-8-sig")
        except UnicodeDecodeError:
            print(f"{origin}: {name}: contains non-text data", file=sys.stderr)
            failed = True
            continue
        if any(domain.lower() not in EXAMPLE_DOMAINS and not domain.lower().endswith(".invalid")
               for domain in CONTACT.findall(data)):
            print(f"{origin}: {name}: review contact address",file=sys.stderr)
            failed = True
        for category, expression in PATTERNS.items():
            if re.search(expression, data, flags=re.IGNORECASE):
                print(f"{origin}: {name}: review {category}", file=sys.stderr)
                failed = True
    if check_identity:
        commits = git("log","-z","--format=%h%x1f%ae%x1f%ce%x1f%B",
                      *revisions,"--not","--remotes=origin").decode().split(chr(0))
        for item in filter(None,commits):
            commit,author,committer,message = item.split(chr(31),3)
            if any(not address.endswith(("@localhost","@users.noreply.github.com"))
                   for address in (author,committer)):
                print(f"{commit}: review unpublished commit identity",file=sys.stderr)
                failed = True
            if (any(re.search(expression,message,flags=re.IGNORECASE) for expression in PATTERNS.values())
                    or any(domain.lower() not in EXAMPLE_DOMAINS and not domain.lower().endswith(".invalid")
                           for domain in CONTACT.findall(message))):
                print(f"{commit}: review unpublished commit message",file=sys.stderr)
                failed = True
    if failed:
        return 1
    print(f"Public tree check passed for {len(checked)} distinct staged or historical files")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref",action="append",help="Scan history reachable from this reviewed ref; repeat as needed")
    parser.add_argument("--check-identity",action="store_true")
    args = parser.parse_args()
    sys.exit(scan(args.ref,check_identity=args.check_identity))
