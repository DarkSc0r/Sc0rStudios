"""Git and filesystem boundaries. No commands come from model output."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess

DENY = {".git", ".github", ".codex", ".agents", "sc0rdev", "tools", "data", "models",
        "tests", "fixtures", "results", "dist", ".venv", "node_modules", "__pycache__",
        "scripts", "tools-bin", "voiceovers", "musicimports", "secrets"}
PROTECTED = {"security.md", "agents.md", "requirements.txt", "pyproject.toml", "package.json",
             "package-lock.json", "setup-studio.ps1", "setup.cfg", ".gitignore"}
SECRET = re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----|gh[pousr]_[a-zA-Z0-9]{25,}|github_pat_[a-zA-Z0-9_]{30,}|AKIA[A-Z0-9]{16}|sk-[a-zA-Z0-9_-]{28,}")
TEXT = {".md", ".py", ".js", ".css", ".html", ".txt", ".toml", ".json"}
GIT = shutil.which("git")


def command(argv, cwd, timeout=120, *, home=None, merge=True):
    if not argv or not Path(argv[0]).is_absolute():
        raise ValueError("Command requires a trusted absolute executable")
    env = {key: val for key, val in os.environ.items() if key.upper() in {
        "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "LANG", "SYSTEMDRIVE"}}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_TERMINAL_PROMPT": "0", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})
    if home is not None:
        env.update({"HOME":str(home),"USERPROFILE":str(home),"APPDATA":str(home),"LOCALAPPDATA":str(home)})
    # No shell, credentials, proxy, Python hooks, or inherited Git directives.
    return subprocess.run(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT if merge else subprocess.PIPE,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)


def git(root, *args):
    if not GIT:
        raise ValueError("Git is required")
    result = command([GIT, "-c", "core.hooksPath=" + os.devnull, "-c", "diff.external=",
                      "-c", "core.fsmonitor=false", *args], root, merge=False)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout)[-1800:])
    return result.stdout


def relative(value):
    if not isinstance(value, str) or len(value) > 200 or not re.fullmatch(r"[A-Za-z0-9_./ -]+", value):
        raise ValueError("Invalid relative file path")
    path = PurePosixPath(value)
    if path.as_posix() != value or path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError("Only canonical relative paths are allowed")
    for part in path.parts:
        if (part.startswith(".") or part.endswith((".", " ")) or
                re.fullmatch(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", part)):
            raise ValueError("Reserved or hidden path")
    return path


def safe(root, value, *, editing=False, include_tests=False):
    path = relative(value)
    blocked = DENY - ({"tests"} if include_tests and not editing else set())
    if any(part.lower() in blocked or re.search(r"(?i)secret|credential|private|token|password", part)
           for part in path.parts) or (editing and path.name.lower() in PROTECTED):
        raise ValueError("Protected file: " + value)
    target = root
    for part in path.parts:
        target = target / part
        stat = target.lstat()
        if target.is_symlink() or getattr(stat, "st_file_attributes", 0) & 0x400:
            raise ValueError("Links and reparse points are prohibited")
    if not target.is_file() or target.suffix.lower() not in TEXT or target.stat().st_size > 160_000:
        raise ValueError("Only bounded existing text files are supported")
    return target


def read(target):
    text = target.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
    if "\0" in text or SECRET.search(text):
        raise ValueError("Potential credential or binary content in " + target.name)
    return text


def digest(target):
    return hashlib.sha256(target.read_bytes()).hexdigest()


def context(root, task, dest):
    baseline = git(root, "rev-parse", "HEAD").strip()
    identity = hashlib.sha256(json.dumps(task, sort_keys=True).encode()).hexdigest()
    cache_path = dest/"context.json"
    if cache_path.is_file():
        prior = json.loads(cache_path.read_text(encoding="utf-8"))
        if prior.get("baseline") == baseline and prior.get("task") == identity:
            return prior["context"]
    tracked = sorted(filter(None, git(root, "ls-files", "-z").split("\0")))
    words = set(re.findall(r"[a-z]{4,}", (task["objective"] + " " + " ".join(task["requirements"])).lower()))
    def priority(name):
        lower = name.lower()
        return (name in task["allowed"], name in task.get("context", []),
                sum(word in lower for word in words),
                PurePosixPath(name).name.lower() in {"readme.md", "architecture.md", "requirements.txt"})
    selected, remaining = {}, 18000
    for name in sorted(tracked, key=priority, reverse=True):
        if remaining < 500 or len(selected) >= 8:
            break
        if not any(priority(name)) or any(matches(name, rule) for rule in task["forbidden"]):
            continue
        try:
            path = safe(root, name, include_tests=True)
            text = read(path)
        except (ValueError, OSError):
            continue
        # Keep all requested edit targets if small; summarize large context by omission.
        size = min(remaining, 9000)
        selected[name] = text[:size]
        remaining -= len(selected[name])
    catalog = [name for name in tracked if re.fullmatch(r"[A-Za-z0-9_./ -]+", name)
               and not any(part.lower() in DENY - {"tests"} for part in PurePosixPath(name).parts)]
    result = {"files": selected, "catalog": catalog[:100],
              "diff": git(root, "diff", "--stat", "--no-ext-diff")[:1200]}
    cache = {"baseline": baseline, "task": identity, "context": result}
    (dest/"context.json").write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return result


def matches(name, rule):
    return name.casefold() == rule.casefold().rstrip("/") or (
        rule.endswith("/") and name.casefold().startswith(rule.casefold()))


def allowed(name, task):
    return (any(matches(name, rule) for rule in task["allowed"])
            and not any(matches(name, rule) for rule in task["forbidden"]))
