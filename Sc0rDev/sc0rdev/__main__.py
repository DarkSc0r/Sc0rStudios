import argparse
import json
from pathlib import Path
import subprocess
import sys

from . import __version__
from .provider import Ollama
from .repository import git
from .resources import lock
from .tasks import run, rollback, write_json


def main():
    parser = argparse.ArgumentParser(description="Sc0rDev: local patch proposals with bounded validation")
    parser.add_argument("--version",action="version",version=__version__)
    parser.add_argument("--config",type=Path,default=Path(__file__).resolve().parents[1]/"sc0rdev.example.json")
    parser.add_argument("--state",type=Path,default=Path(__file__).resolve().parents[1]/"runs")
    subs = parser.add_subparsers(dest="action",required=True)
    subs.add_parser("models")
    work = subs.add_parser("run")
    work.add_argument("--repo",required=True,type=Path)
    work.add_argument("--task",required=True,type=Path)
    work.add_argument("--trust-baseline",action="store_true")
    for name in ("status","rollback","approve"):
        item = subs.add_parser(name)
        item.add_argument("id")
    args = parser.parse_args()
    try:
        cfg = json.loads(args.config.read_text(encoding="utf-8"))
        if not 5 <= cfg["timeout_seconds"] <= 900 or not 2048 <= cfg["context_tokens"] <= 32768:
            raise ValueError("Timeout must be 5–900 seconds and context 2,048–32,768 tokens")
        if args.action == "models":
            provider = Ollama(cfg["endpoint"],cfg["timeout_seconds"],cfg["context_tokens"])
            print(json.dumps({name:round(item["size"]/1e9,2) for name,item in provider.models().items()},indent=2))
            return 0
        base = args.state.resolve()
        if args.action == "run":
            if base.is_relative_to(args.repo.resolve()):
                raise ValueError("Run storage must be outside the selected repository")
            base.mkdir(parents=True,exist_ok=True)
            with lock():
                result = run(args.repo,json.loads(args.task.read_text(encoding="utf-8")),cfg,base,args.trust_baseline)
        else:
            import re
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,48}",args.id):
                raise ValueError("Invalid task ID")
            folder = base/args.id
            state = folder/"state.json"
            result = json.loads(state.read_text(encoding="utf-8"))
            if args.action == "rollback":
                with lock():
                    rollback(folder/"worktree",folder,result["baseline"])
                    result = json.loads(state.read_text(encoding="utf-8"))
                    result["state"] = "Pending"
                    result["attempts"] = []
                    write_json(state,result)
            elif args.action == "approve":
                if result["state"] != "Awaiting approval":
                    raise ValueError("Task is not awaiting approval")
                tree = folder/"worktree"
                diff = git(tree,"diff","--no-ext-diff","--no-textconv")
                saved = (folder/"changes.patch").read_text(encoding="utf-8")
                if not saved.startswith("diff --git ") and "\ndiff --git " in saved:
                    saved = "diff --git " + saved.split("\ndiff --git ",1)[1]
                if diff != saved:
                    raise ValueError("Worktree differs from the reviewed patch")
                if any(not file.lower().endswith(".md") for file in result["files"]):
                    raise ValueError("Generated code needs independent isolated execution before approval")
                result["state"] = "Completed"
                write_json(state,result)
        print(json.dumps(result,indent=2,ensure_ascii=True))
        return 0 if result["state"] not in {"Failed","Blocked"} else 1
    except (ValueError,RuntimeError,OSError,KeyError,subprocess.TimeoutExpired) as exc:
        print(f"Sc0rDev: {exc}",file=sys.stderr)
        return 2

if __name__ == "__main__":
    sys.exit(main())
