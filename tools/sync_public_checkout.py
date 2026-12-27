"""Copy reviewed source categories to the existing clean Sc0rStudios checkout."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from build_release import ROOT, release_files

EXTRA = ("ROADMAP.md", "CONTRIBUTING.md", "SECURITY.md", ".gitignore")
EXPECTED_REMOTE = "https://github.com/DarkSc0r/Sc0rStudios.git"


def main():
    checkout = ROOT / "Sc0rStudios"
    if not (checkout / ".git").exists():
        raise SystemExit("The existing Sc0rStudios checkout was not found")
    def git(*args: str) -> str:
        return subprocess.check_output(["git", "-C", str(checkout), *args], text=True).strip()
    if git("remote", "get-url", "origin") != EXPECTED_REMOTE:
        raise SystemExit("The checkout origin differs from the expected repository")
    if git("status", "--porcelain"):
        raise SystemExit("Checkout has edits. Review them before synchronizing.")
    if git("branch", "--show-current") not in {"develop", "feature/sc0rdev"}:
        raise SystemExit("Switch the checkout to develop or feature/sc0rdev before synchronizing")
    sources = release_files() + [ROOT / name for name in EXTRA]
    for pattern in ("tests/*.py", "tests/fixtures/*-markers.txt", "tools/*.py", ".github/workflows/*.yml"):
        sources.extend(ROOT.glob(pattern))
    for pattern in ("Sc0rDev/*.md", "Sc0rDev/*.example.json", "Sc0rDev/sc0rdev/*.py",
                    "Sc0rDev/tests/*.py", "Sc0rDev/tasks/*.json", "Sc0rDev/*.cmd", "Sc0rDev/.gitignore"):
        sources.extend(ROOT.glob(pattern))
    for source in sorted(set(sources)):
        if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
            raise SystemExit("Invalid source location: " + str(source))
        target = checkout / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.resolve().is_relative_to(checkout.resolve()):
            raise SystemExit("Invalid target location: " + str(target))
        if not target.exists() or target.read_bytes() != source.read_bytes():
            shutil.copy2(source, target)
    print("Reviewed source locations synchronized. Inspect and stage the application before committing.")


if __name__ == "__main__":
    main()
