"""Validate and optionally push a manually reviewed development branch to Sc0rStudios."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://github.com/DarkSc0r/Sc0rStudios.git"
BRANCH = re.compile(r"develop|(?:feature|fix)/[a-z0-9][a-z0-9._-]{0,79}")


def output(*args):
    return subprocess.check_output(["git",*args],cwd=ROOT,text=True).strip()


def check(command, cwd=ROOT):
    subprocess.run(command,cwd=cwd,check=True)


def sync(reviewed, push):
    branch = output("branch","--show-current")
    if not BRANCH.fullmatch(branch):
        raise ValueError("Use a reviewed develop, feature, or fix branch")
    if output("status","--porcelain"):
        raise ValueError("Commit and review a clean checkpoint before synchronizing")
    head = output("rev-parse","HEAD")
    if head != reviewed or not re.fullmatch(r"[a-f0-9]{40,64}",reviewed):
        raise ValueError("Supply the full current commit ID after reviewing the change")
    if any(output("remote","get-url",*options,"origin") != ORIGIN
           for options in ((),("--push",))):
        raise ValueError("Origin must be the authorized Sc0rStudios GitHub repository")

    check([sys.executable,"tools/check_public_tree.py","--ref",head,"--check-identity"])
    check([sys.executable,"-m","unittest","discover","-s","tests"])
    check([sys.executable,"-m","unittest","discover","-s","tests"],ROOT/"Sc0rDev")
    for name in ("web/app.js","web/workspace.js"):
        check(["node","--check",name])

    destination = "refs/heads/"+branch
    remote = output("ls-remote","--heads","origin",destination)
    if remote:
        check(["git","fetch","--no-tags","origin",destination])
        check(["git","merge-base","--is-ancestor","FETCH_HEAD",head])
    if output("rev-parse","HEAD") != head or output("status","--porcelain"):
        raise ValueError("Checkout changed after validation")
    refspec = head+":"+destination
    if not push:
        check(["git","push","--dry-run","--porcelain","origin",refspec])
        print("Reviewed checkpoint passed. Dry run only.")
        return
    check(["git","push","--porcelain","origin",refspec])
    actual = output("ls-remote","--heads","origin",destination).split()
    if actual != [head,destination]:
        raise ValueError("Remote checkpoint did not verify")
    print("Verified remote development checkpoint "+head[:12])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed-commit",required=True,help="Full reviewed commit ID of the current development branch")
    parser.add_argument("--push",action="store_true",help="Publish the validated development checkpoint")
    args = parser.parse_args()
    try:
        sync(args.reviewed_commit,args.push)
    except (OSError,ValueError,subprocess.CalledProcessError) as exc:
        print(f"Synchronization stopped: {exc}",file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
