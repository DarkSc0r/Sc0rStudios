"""Draft user-facing release notes from reviewed history for a human editor."""
import argparse
from pathlib import Path
import re
from subprocess import check_output

CATEGORIES = {"feat":"New features","fix":"Bug fixes","perf":"Performance"}
ORDER = ("New features","Improvements","Bug fixes","Performance","Known issues")


def draft(baseline, revision, roadmap):
    refs = [check_output(["git","rev-parse","--verify",ref+"^{commit}"],text=True).strip()
            for ref in (baseline,revision)]
    subjects = check_output(["git","log","--no-merges","--format=%s","..".join(refs)],text=True,encoding="utf8")
    sections = {name:[] for name in ORDER}
    for subject in [*subjects.splitlines(),*roadmap]:
        prefix, separator, action = subject.partition(":")
        label = prefix.split("(")[0]
        if not separator:
            action = subject
        action = re.sub(r"[\x00-\x1f\x7f]","",action).strip()
        category = CATEGORIES.get(label,"Improvements")
        if action and len(action)<=180 and action not in sections[category]:
            sections[category].append(action)
    paragraphs = [name+"\n"+"\n".join("- "+line for line in sections[name]) for name in ORDER]
    return "\n\n".join(["DRAFT FOR REVIEW",*paragraphs,"Testing instructions"])+"\n"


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
