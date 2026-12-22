#!/usr/bin/env python3
"""Check that a Dolphin task brief is a complete, unambiguous contract.

Usage: brief_check.py BRIEF [--item N] [--coding-block FILE] [--dod-file FILE]

A ship brief must carry, under '## Definition of done', the section of the
Definition-of-done file named after its Delivery, verbatim.

Exit 0 and print "brief ok" when the brief passes; exit 1 and print one
problem per line otherwise. Platform-neutral: no platform commands here.
"""
import re
import sys
from pathlib import Path

KINDS = {
    "ship": {"no-mistakes", "direct-PR", "local-only"},
    "scout": {"report-only"},
    "ops": {"draft-only", "send-allowed", "report-only"},
}
CODE_DELIVERIES = {"no-mistakes", "direct-PR", "local-only"}
SPEC_FIELDS = ["Kind", "Project", "Goal", "Deliverable", "Done means", "Delivery", "Autonomy", "Boundaries"]
PID_KILL_RULE = "Stop only processes you started, by PID; never run pkill or killall."


def sections(text):
    """Map each '## ' heading to the text under it."""
    found = {}
    current = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            found[current] = []
        elif current is not None:
            found[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in found.items()}


def field(spec, name):
    match = re.search(r"^" + re.escape(name) + r":[ \t]*(.*)$", spec, re.MULTILINE)
    return match.group(1).strip() if match else None


def is_placeholder(value):
    return value.startswith("<") and value.endswith(">")


def check(text, item=None, coding_block=None, dod_text=None):
    problems = []
    parts = sections(text)

    item_match = re.search(r"^Item:\s*#(\d+)\s*$", text, re.MULTILINE)
    if not item_match:
        problems.append("missing 'Item: #<n>' line")
    elif item is not None and item_match.group(1) != str(item):
        problems.append("brief is for item #%s but dispatch names item #%s" % (item_match.group(1), item))

    intent = parts.get("Captain's intent")
    if intent is None:
        problems.append("missing '## Captain's intent' section")
    elif not intent or is_placeholder(intent):
        problems.append("'## Captain's intent' is empty: quote the captain's words verbatim")

    spec = parts.get("Dolphin spec")
    if spec is None:
        problems.append("missing '## Dolphin spec' section")
        spec = ""
    values = {}
    for name in SPEC_FIELDS:
        value = field(spec, name)
        if spec and (value is None or not value or is_placeholder(value)):
            problems.append("'%s:' is missing or still a placeholder" % name)
        values[name] = value or ""

    kind = values["Kind"]
    delivery = values["Delivery"]
    if kind and not is_placeholder(kind):
        if kind not in KINDS:
            problems.append("Kind must be one of %s, got '%s'" % (", ".join(sorted(KINDS)), kind))
        elif delivery and not is_placeholder(delivery) and delivery not in KINDS[kind]:
            problems.append(
                "Delivery '%s' is not allowed for Kind '%s' (allowed: %s)"
                % (delivery, kind, ", ".join(sorted(KINDS[kind])))
            )

    if "Report" not in parts:
        problems.append("missing '## Report' section")

    if PID_KILL_RULE not in text:
        problems.append("missing process-stop rule verbatim: %s" % PID_KILL_RULE)

    if kind == "ship" and delivery in CODE_DELIVERIES and coding_block:
        if coding_block.strip() not in text:
            problems.append("ship brief with code delivery must carry the coding principles block verbatim")

    if kind == "ship" and delivery in CODE_DELIVERIES and dod_text is not None:
        expected = sections(dod_text).get(delivery)
        actual = parts.get("Definition of done")
        if expected is None:
            problems.append("the Definition-of-done file has no section for Delivery '%s'" % delivery)
        elif actual != expected:
            problems.append("'## Definition of done' must be the %s section of the Definition-of-done file, verbatim" % delivery)

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("<") and stripped.endswith(">") and not stripped.startswith("<!--"):
            problems.append("template placeholder left in brief: %s" % stripped[:80])
            break

    return problems


def main(argv):
    args = list(argv)
    item = None
    coding_block = None
    dod_text = None
    if "--item" in args:
        i = args.index("--item")
        item = args[i + 1].lstrip("#")
        del args[i:i + 2]
    if "--coding-block" in args:
        i = args.index("--coding-block")
        block_path = Path(args[i + 1])
        del args[i:i + 2]
        if block_path.is_file():
            coding_block = block_path.read_text(encoding="utf-8")
    if "--dod-file" in args:
        i = args.index("--dod-file")
        dod_path = Path(args[i + 1])
        del args[i:i + 2]
        if not dod_path.is_file():
            print("Definition-of-done file not found: %s" % dod_path)
            return 1
        dod_text = dod_path.read_text(encoding="utf-8")
    if len(args) != 1:
        print("usage: brief_check.py BRIEF [--item N] [--coding-block FILE] [--dod-file FILE]")
        return 2
    path = Path(args[0])
    if not path.is_file():
        print("brief not found: %s" % path)
        return 1
    problems = check(path.read_text(encoding="utf-8"), item=item, coding_block=coding_block, dod_text=dod_text)
    if problems:
        for problem in problems:
            print(problem)
        return 1
    print("brief ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
