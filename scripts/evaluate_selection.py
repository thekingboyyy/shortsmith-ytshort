"""Offline by default. --llm explicitly opts into the configured provider."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.selection_eval import evaluate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=ROOT / "backend" / "evaluation" / "moments.json")
    parser.add_argument("--llm", action="store_true", help="Send synthetic transcript snippets to the configured LLM")
    parser.add_argument("--output", type=Path, help="Save the full reproducible JSON report")
    args = parser.parse_args()
    report = evaluate(args.dataset, args.llm)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    summary = {"dataset": report["dataset_version"], "llm": report["llm"],
               "metrics": {name: result["macro_metrics"] for name, result in report["results"].items()}}
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
