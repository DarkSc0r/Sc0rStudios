"""Import and audit Style DNA references without copying source recordings."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import style_import


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("edl","match","measure","save-profile","combine","compare"))
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    root = args.manifest.resolve().parent
    try:
        config = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
        if args.operation == "combine":
            result = style_import.combine_profiles(config["editors"], approved=config.get("approved") is True)
            if config.get("combined_name"):
                result["profile"] = style_import.save_profile(config["combined_name"],result["measured"],
                                                               result["shared_preferences"],confirmed=True)
        elif args.operation == "compare":
            result = style_import.compare_metrics(config["reference"],config["studio"])
        else:
            reference = (root/config["reference"]).resolve()
            sources = {name:(root/item["path"]).resolve() for name,item in config["reels"].items()}
            if reference in sources.values():
                raise ValueError("Reference and original recordings must be separate files")
            cuts = config.get("cuts")
            if args.operation == "edl" or (cuts is None and "edl" in config):
                cuts = style_import.edl_cuts((root/config["edl"]).read_text(encoding="utf-8-sig"),
                                             config["fps"],config["reels"],config.get("timeline_start"))
            if args.operation == "match":
                result = style_import.match_edits(reference,sources,cuts,config["search"],step=config.get("stride",1.0))
            elif args.operation == "edl":
                result = {"cuts":cuts,"automatic_matches_require_confirmation":True}
            else:
                if config.get("confirmed") is not True:
                    raise ValueError("Review and confirm the mapping before measuring or saving it")
                result = style_import.reference_metrics(reference,sources,cuts)
                if args.operation == "save-profile":
                    result = style_import.save_profile(config["editor"],result,config.get("preferences",{}),confirmed=True)
    except (OSError, TypeError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result,indent=2,ensure_ascii=False))


if __name__ == "__main__":
    main()
