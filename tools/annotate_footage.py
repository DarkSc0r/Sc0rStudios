"""Add, review and score private NeoTech-style footage annotations."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from studio import annotations,core


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset",type=Path)
    operation=parser.add_subparsers(dest="operation",required=True)
    add=operation.add_parser("add")
    add.add_argument("asset_id")
    add.add_argument("start")
    add.add_argument("end")
    add.add_argument("kind",choices=annotations.KINDS)
    add.add_argument("--note",default="")
    add.add_argument("--human",metavar="REVIEWER")
    review=operation.add_parser("confirm")
    review.add_argument("id",type=int)
    review.add_argument("reviewer")
    review.add_argument("--kind",choices=annotations.KINDS)
    review.add_argument("--note")
    review.add_argument("--story",help="Stable ID linking shots the reviewer confirmed belong to the same story")
    review.add_argument("--phase",choices=("setup","process","payoff"))
    operation.add_parser("list")
    suggestions=operation.add_parser("import-suggestions")
    suggestions.add_argument("ledger",type=Path)
    score=operation.add_parser("score")
    score.add_argument("predictions",type=Path)
    score.add_argument("--tolerance",type=float,default=5)
    score.add_argument("--exhaustive",action="store_true",
                       help="Use only when the supplied span and footage classes were exhaustively reviewed")
    args=parser.parse_args()
    try:
        dataset=(json.loads(args.dataset.read_text(encoding="utf-8-sig"))
                 if args.dataset.is_file() else {"schema_version":1,"annotations":[]})
        if args.operation=="add":
            result=annotations.add_annotation(dataset,asset_id=args.asset_id,start=args.start,end=args.end,
                kind=args.kind,note=args.note,status="human-confirmed" if args.human else "suggestion",reviewer=args.human)
        elif args.operation=="confirm":
            result=annotations.confirm_annotation(dataset,args.id,args.reviewer,kind=args.kind,note=args.note,story=args.story,phase=args.phase)
        elif args.operation=="import-suggestions":
            rows=json.loads(args.ledger.read_text(encoding="utf-8-sig"))
            result=annotations.import_temporal_suggestions(dataset,rows)
        elif args.operation=="score":
            predictions=json.loads(args.predictions.read_text(encoding="utf-8-sig"))
            result=annotations.score_confirmed(dataset,predictions,tolerance=args.tolerance,exhaustive=args.exhaustive)
        else:
            result=dataset
        if args.operation in {"add","confirm","import-suggestions"}:
            core.atomic_json(args.dataset,dataset)
    except (OSError,KeyError,TypeError,ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result,indent=2,ensure_ascii=False))


if __name__=="__main__":
    main()
