"""Summarize creator-confirmed primary-picture mappings for local Style DNA review."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import core, style_reference


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cut", type=Path, help="Human-edited reference video")
    parser.add_argument("mapping", type=Path, help="Confirmed JSON mapping containing sources and clips")
    args = parser.parse_args()
    doc = json.loads(args.mapping.read_text(encoding="utf-8-sig"))
    if doc.get("creator_confirmed") is not True:
        parser.error("Confirm the source-to-cut mappings before extracting Style DNA metrics")
    sources = {}
    for label, value in doc["sources"].items():
        original = args.mapping.parent / value
        if original.resolve() == args.cut.resolve():
            parser.error("Map clips to original footage separate from the reference cut")
        sources[label] = core.probe(original)["duration"]
    print(json.dumps(style_reference.summarize(core.probe(args.cut)["duration"], sources, doc["clips"]), indent=2))


if __name__ == "__main__":
    main()
