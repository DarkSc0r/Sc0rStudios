"""Export a Studio review plan as CMX3600 primary picture cuts."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import style_import


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fps", default=30, type=int)
    args = parser.parse_args()
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        edl, relink = style_import.export_edl(plan, args.fps)
        style_import.edl_cuts(edl, args.fps, relink["reels"], relink["timeline_start"])
        sidecar = args.output.with_suffix(".reels.json")
        if args.output.suffix.casefold() != ".edl" or args.output.exists() or sidecar.exists():
            raise ValueError("Choose a new .edl path in an existing directory")
        args.output.write_text(edl, encoding="utf-8")
        sidecar.write_text(json.dumps(relink, indent=2) + "\n", encoding="utf-8")
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
