"""Draft user-facing release notes from reviewed history for a human editor."""
import argparse
from pathlib import Path
import re
from subprocess import check_output

CATEGORIES = {"feat":"New features","fix":"Bug fixes","perf":"Performance"}
ORDER = ("New features","Improvements","Bug fixes","Performance","Known issues")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--from-ref",required=True)
    parser.add_argument("--ref",required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    refs=[check_output(["git","rev-parse","--verify",ref+"^{commit}"],text=True).strip()
          for ref in (args.from_ref,args.ref)]
    subjects=check_output(["git","log","--no-merges","--format=%s","..".join(refs)],text=True,encoding="utf8")
    sections={name:[] for name in ORDER}
    for subject in subjects.splitlines():
        prefix, separator, action=subject.partition(":")
        label=prefix.split("(")[0]
        if not separator:
            action=subject
        action=re.sub(r"[\x00-\x1f\x7f]","",action).strip()
        if action and len(action)<=180 and action not in sections[CATEGORIES.get(label,"Improvements")]:
            sections[CATEGORIES.get(label,"Improvements")].append(action)
    print("Draft only. Review each section and add testing instructions and known issues.")
    with args.out.open("x",encoding="utf8") as output:
        for name in ORDER:
            output.write(name+"\n"+"\n".join("- "+line for line in sections[name])+"\n\n")
        output.write("Testing instructions\n\n")


if __name__=="__main__":
    main()
