#!/usr/bin/env python3
"""Put one of Dolphin's standing files into a context that starts without it.

SessionStart hook (matcher "startup|clear|compact" on Claude Code and Codex;
flat SessionStart handler with --agy on Antigravity), one entry per file:
restore_standing.py [--agy] <file in data/>. A resumed or forked chat carries its
history, so no match. Installed to <bot home>/.claude/hooks/; the bot home is two
levels up.

Claude Code replaces a hook output over 10,000 characters with a short preview that
Claude is not asked to open, so a file that does not fit is cut here, and says so first.
Codex cuts at about 2,500 tokens unless the handler says otherwise; .codex/hooks.json
sets additionalContextLimit 0, so the cap here is the only one there too.
Antigravity expects strict protojson injectSteps on stdout (--agy).
"""
import json
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parents[2]
CAP = 10000


def length(text):
    """Characters as Claude Code counts them: UTF-16 code units."""
    return len(text.encode("utf-16-le")) // 2


def restored(name):
    path = HOME / "data" / name
    header = "常备文件 data/%s（%s）：\n" % (name, path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        return header + "读取失败（%s），内容没有放进来：先查明原因，不要当它是空的。\n" % type(error).__name__
    if length(header + text) <= CAP:
        return header + text
    header += "这个文件超出单条钩子上限，下面没有放全：行动前先把 %s 读完，并告诉船长它需要瘦身。\n" % path
    room = CAP - length(header)
    return header + text.encode("utf-16-le")[:room * 2].decode("utf-16-le", errors="ignore")


def main(argv):
    agy = False
    if argv and argv[0] == "--agy":
        agy = True
        argv = argv[1:]
    if len(argv) != 1:
        print("usage: restore_standing.py [--agy] <file in data/>", file=sys.stderr)
        return 2
    text = restored(argv[0])
    if agy:
        payload = {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}
        sys.stdout.buffer.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
