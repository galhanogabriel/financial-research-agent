"""Report of a chat evaluation: `uv run python evals/chat_report.py evals/results/<file>-chat.json`

Offline: every verdict of a completed turn is recomputed from the saved run folders (./runs by
default) and the cases file, and compared with the recorded one. No model or network call.
Writes <file>.report.md next to the result file and prints it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from fra.chat_eval import load_conversations, recompute, render_report

ROOT = Path(__file__).parent


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("result", type=Path)
    parser.add_argument("--runs", type=Path, default=ROOT.parent / "runs", help="folder holding the run folders")
    parser.add_argument("--cases", type=Path, default=ROOT / "chat_cases.toml")
    args = parser.parse_args(argv)

    doc = json.loads(args.result.read_text(encoding="utf-8"))
    conversations, digest = load_conversations(args.cases)
    if doc.get("cases_sha256") and doc["cases_sha256"] != digest:
        print(f"Warning: the cases file changed since this evaluation (recorded {doc['cases_sha256'][:12]}, "
              f"now {digest[:12]}); verdicts are recomputed against the current expectations.", file=sys.stderr)
    report = render_report(doc, conversations, recompute(doc, conversations, args.runs))
    out = args.result.with_suffix(".report.md")
    out.write_text(report, encoding="utf-8")
    print(report)
    print(f"Saved to {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
