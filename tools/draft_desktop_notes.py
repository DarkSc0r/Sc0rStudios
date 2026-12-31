"""Draft user-facing release notes from reviewed history for a human editor."""
import argparse
from pathlib import Path
from subprocess import check_output
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from studio.desktop_release import compose_draft_notes


def draft(baseline, revision, roadmap):
    refs = [check_output(["git","rev-parse","--verify",ref+"^{commit}"],text=True).strip()
            for ref in (baseline,revision)]
    subjects = check_output(["git","log","--no-merges","--format=%s","..".join(refs)],text=True,encoding="utf8")
    return compose_draft_notes(subjects.splitlines(),roadmap)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--from-ref",required=True)
    parser.add_argument("--ref",required=True)
    parser.add_argument("--reviewed-roadmap",type=Path,help="Optional reviewed, publishable task titles, one per line")
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    roadmap=args.reviewed_roadmap.read_text(encoding="utf-8-sig").splitlines() if args.reviewed_roadmap else []
    with args.out.open("x",encoding="utf8") as output:
        output.write(draft(args.from_ref,args.ref,roadmap))
    print("Draft only. Review each section and add testing instructions and known issues.")


if __name__=="__main__":
    main()
