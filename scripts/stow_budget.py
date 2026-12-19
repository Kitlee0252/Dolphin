#!/usr/bin/env python3
"""Startup-memory accounting for the dolphin-stow skill.

Usage:
  stow_budget.py report --data DIR
  stow_budget.py due --data DIR

The startup memory is what Dolphin reads on every wake: captain.md, grants.md
and learnings.md in DIR, counted against the budget in DIR/startup-memory-budget
(one positive integer and one newline). projects.md is read on every wake too and
is watched for growth, but not counted, as in FirstMate. The estimate is the
conservative local ceil(UTF-8 bytes / 3), not provider-exact accounting.

report  prints the accounting; exit 0, or exit 2 when the budget or a memory
        file is unusable. An absent or malformed budget is an error, never a default.
due     the periodic check: exit 0 and print the findings when a stow pass is due
        (over budget, a file grew by more than GROWTH_TOKENS since its baseline, or
        the accounting failed); exit 1 when nothing is due. Each finding is reported
        once: a reported file's baseline moves to its size, and an overrun is
        reported again only after the total came back within budget.
        State lives in DIR/stow-growth.json.
Platform-neutral: no platform commands here.
"""
import json
import re
import sys
from pathlib import Path

COUNTED = ["captain.md", "grants.md", "learnings.md"]
WATCHED = ["projects.md"]
BUDGET_FILE = "startup-memory-budget"
STATE_FILE = "stow-growth.json"
GROWTH_TOKENS = 250


class BudgetError(Exception):
    pass


def read_budget(data):
    path = data / BUDGET_FILE
    if path.is_symlink() or not path.is_file():
        raise BudgetError("invalid data/%s - absent or not a regular file" % BUDGET_FILE)
    text = path.read_text(encoding="utf-8")
    if not re.fullmatch(r"[1-9][0-9]*\n", text):
        raise BudgetError("invalid data/%s - must be one positive integer followed by one newline" % BUDGET_FILE)
    return int(text)


def measure(data, name):
    """Return (bytes, estimated tokens, status) for one memory file."""
    path = data / name
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise BudgetError("data/%s is not a regular file" % name)
    if not path.exists():
        return 0, 0, "absent"
    size = len(path.read_bytes())
    return size, -(-size // 3), "present"


def account(data):
    budget = read_budget(data)
    counted = {name: measure(data, name) for name in COUNTED}
    watched = {name: measure(data, name) for name in WATCHED}
    total = sum(tokens for _, tokens, _ in counted.values())
    return budget, counted, watched, total


def report(data):
    try:
        budget, counted, watched, total = account(data)
    except BudgetError as error:
        print("startup-memory-budget: %s" % error, file=sys.stderr)
        return 2
    print("estimator=ceil(UTF-8 bytes / 3) conservative-local-estimate")
    print("effective_budget_tokens=%d" % budget)
    for name, (size, tokens, status) in counted.items():
        print("file=data/%s bytes=%d estimated_tokens=%d status=%s" % (name, size, tokens, status))
    print("total_estimated_tokens=%d" % total)
    print("budget_status=%s" % ("within-budget" if total <= budget else "over-budget"))
    for name, (size, tokens, status) in watched.items():
        print("watched=data/%s bytes=%d estimated_tokens=%d status=%s" % (name, size, tokens, status))
    return 0


def due(data):
    try:
        budget, counted, watched, total = account(data)
    except BudgetError as error:
        print("stow due: startup-memory-budget: %s" % error)
        return 0
    state_path = data / STATE_FILE
    try:
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        baseline = dict(state.get("baseline", {}))
        overrun_reported = bool(state.get("overrun_reported", False))
    except (ValueError, AttributeError) as error:
        print("stow due: data/%s is unreadable (%s)" % (STATE_FILE, error))
        return 0

    findings = []
    for name, (_, tokens, status) in {**counted, **watched}.items():
        if status == "absent":
            continue
        base = baseline.get(name)
        if base is not None and tokens - base > GROWTH_TOKENS:
            findings.append("data/%s grew by %d estimated tokens to %d" % (name, tokens - base, tokens))
        if base is None or tokens - base > GROWTH_TOKENS or tokens < base:
            baseline[name] = tokens
    if total > budget:
        if not overrun_reported:
            findings.append("startup memory is over-budget: %d of %d estimated tokens" % (total, budget))
        overrun_reported = True
    else:
        overrun_reported = False

    # Report before saving, so a failed save can repeat a finding but never swallow one.
    for finding in findings:
        print("stow due: " + finding)
    try:
        state_path.write_text(json.dumps({"baseline": baseline, "overrun_reported": overrun_reported},
                                         indent=1, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as error:
        print("stow due: could not save data/%s (%s)" % (STATE_FILE, error))
        return 0
    if findings:
        return 0
    print("stow not due: %d of %d estimated tokens, no material growth" % (total, budget))
    return 1


def main(argv):
    if len(argv) != 3 or argv[0] not in ("report", "due") or argv[1] != "--data":
        print("usage: stow_budget.py report|due --data DIR", file=sys.stderr)
        return 2
    data = Path(argv[2])
    return report(data) if argv[0] == "report" else due(data)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
