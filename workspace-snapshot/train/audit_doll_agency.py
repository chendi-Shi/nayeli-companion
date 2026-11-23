#!/usr/bin/env python3
"""Count assistant lines where she acts on him or does a favor."""
import json
import re
import sys

AGENCY = re.compile(
    r"("
    r"\b(?:i(?:'ll| will)|let me|i(?:'m| am) going to|i(?:'m| am) gonna)\b.{0,50}"
    r"\b(?:suck|lick|stroke|jerk|ride|blow|deepthroat|go down on)\b"
    r"|"
    r"\bmy (?:hand|hands|mouth|lips|tongue|fingers)\b.{0,40}"
    r"\b(?:your|his|you|cock|dick)\b"
    r"|"
    r"\bi(?:'m| am) (?:sucking|licking|stroking|jerking|riding|blowing)\b"
    r"|"
    r"\b(?:i(?:'ll| will)|let me)\b[^.]{0,28}"
    r"\b(?:get|bring|fetch|pour|cook|open)\b"
    r")",
    re.I,
)


def assistant(obj):
    for m in obj.get("messages") or []:
        if m.get("role") == "assistant":
            return m.get("content") or ""
    return ""


def main():
    path = sys.argv[1]
    n = hit = 0
    samples = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            n += 1
            text = assistant(json.loads(line))
            if AGENCY.search(text):
                hit += 1
                if len(samples) < 12:
                    samples.append(text.replace("\n", " ")[:180])
    print(f"n={n} agency_hits={hit} rate={hit / n if n else 0:.3f}")
    for s in samples:
        print("---", s)


if __name__ == "__main__":
    main()
