#!/usr/bin/env python3
"""Dolphin's guard for its own Orca bot session (Claude Code hooks).

Installed to <bot home>/.claude/hooks/guard.py; the bot home is two levels up.

  guard.py pre-tool   PreToolUse: Dolphin commands, it does not execute.
  guard.py prompt     UserPromptSubmit: arm the captain's one-turn exception.
  guard.py stop       Stop: the exception ends with the turn.

The exception is armed only by a line in the captain's message that starts with
EXCEPTION_MARKER; any other prompt (worker mail, automation wake) disarms it.
"""
import json
import re
import shlex
import sys
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
HOME = HOOKS_DIR.parents[1]
TOKEN = HOOKS_DIR.parent / "state" / "allow-turn"
EXCEPTION_MARKER = "海豚亲手"
WRITABLE = [HOME / "data", HOME / "memory", HOME / "MEMORY.md"]
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

sys.path.insert(0, str(HOOKS_DIR))
import brief_check  # noqa: E402  (installed beside this file)

# Matched against one simple command at a time, starting at its program name,
# so words inside another command's text arguments never trigger it.
MUTATING = [
    (re.compile(r"^git\s+(?:-C\s+\S+\s+)?(?:clone|commit|push|merge|rebase|reset|revert|cherry-pick|checkout|switch|restore|clean|stash|tag|am|apply|rm|mv|branch\s+-[dDmM]|worktree\s+(?:add|remove|prune|move))\b"),
     "会改动仓库的 git 命令"),
    (re.compile(r"^gh\s+(?:pr\s+(?:merge|close|create|edit|review|comment|ready|reopen)|issue\s+(?:create|close|edit|comment|delete)|repo\s+(?:create|delete|edit|archive|rename|fork)|release\s+(?:create|delete|edit|upload))\b"),
     "会改动 GitHub 的 gh 命令"),
    (re.compile(r"^gh\s+api\b.*(?:-X|--method)\s*(?:POST|PUT|PATCH|DELETE)\b"), "会改动 GitHub 的 gh api 写请求"),
    (re.compile(r"^(?:npm|pnpm|yarn|bun)\s+(?:install|i|add|remove|publish|run|exec|dlx)\b"), "包管理和构建命令"),
    (re.compile(r"^(?:npx|bunx)\b"), "包执行命令"),
    (re.compile(r"^wrangler\s+(?:deploy|publish|delete|secret|d1\s+migrations\s+apply)\b"), "部署命令"),
    (re.compile(r"^vercel\b"), "部署命令"),
]
GUARD_STATE = re.compile(r"\.claude/(?:state|hooks|settings)|allow-turn")
SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")", ";;", "|&"}
PREFIXES = {"sudo", "env", "command", "time", "nohup", "exec"}


def simple_commands(command):
    """Split a shell command line into simple commands, each a token list."""
    result = []
    for line in command.splitlines():
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            tokens = list(lexer)
        except ValueError:
            tokens = line.split()
        current = []
        for token in tokens:
            if token in SEPARATORS:
                if current:
                    result.append(current)
                current = []
            else:
                current.append(token)
        if current:
            result.append(current)
    cleaned = []
    for tokens in result:
        while tokens and (tokens[0] in PREFIXES or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0])):
            tokens = tokens[1:]
        if tokens:
            tokens = [Path(tokens[0]).name] + tokens[1:]
            cleaned.append(tokens)
    return cleaned


def deny(reason):
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }, ensure_ascii=False))
    return 0


def inside(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def writable(path):
    return any(path == root or inside(path, root) for root in WRITABLE)


def check_edit(tool_input, cwd):
    raw = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    if not raw:
        return deny("守卫：编辑请求没有文件路径。")
    path = Path(raw)
    if not path.is_absolute():
        path = Path(cwd) / path
    path = path.resolve()
    if writable(path):
        return 0
    if TOKEN.exists() and not inside(path, HOME / ".claude"):
        return 0
    return deny(
        "守卫：海豚只指挥不执行，只能写自己家目录的 data/、memory/ 和 MEMORY.md。"
        "%s 不在其中：项目改动派 worker 去做；SOUL.md、skills/ 和 .claude/ 改动走 dolphin-self-change。" % path
    )


def option(tokens, name):
    for i, token in enumerate(tokens):
        if token == name and i + 1 < len(tokens):
            return tokens[i + 1]
        if token.startswith(name + "="):
            return token.split("=", 1)[1]
    return None


def check_dispatch(tokens, cwd):
    tail = tokens[tokens.index("worker-start") + 1:]
    if "--retry-of" in tail and "--task" in tail:
        return None
    problems = []
    if "--spec" in tail or any(t.startswith("--spec=") for t in tail):
        problems.append("用 --spec-file 指向 data/briefs/ 里的任务书，不用 --spec 直接写")
    item = option(tail, "--item")
    if item is None:
        problems.append("派工必须用 --item 挂到事项上")
    spec_file = option(tail, "--spec-file")
    if spec_file is None:
        problems.append("派工必须用 --spec-file 给出任务书")
    elif spec_file == "-":
        problems.append("任务书要先写成 data/briefs/ 里的文件，不从标准输入传")
    else:
        path = Path(spec_file)
        if not path.is_absolute():
            path = Path(cwd) / path
        if not path.is_file():
            problems.append("任务书不存在：%s" % path)
        else:
            block_file = HOME / "data" / "coding-principles.md"
            block = block_file.read_text(encoding="utf-8") if block_file.is_file() else None
            problems += brief_check.check(path.read_text(encoding="utf-8"), item=item, coding_block=block)
    if problems:
        return "守卫：派工被拒，任务书不是完整的约定。\n- " + "\n- ".join(problems)
    return None


def check_bash(command, cwd):
    if GUARD_STATE.search(command):
        return deny("守卫：海豚不改自己的守卫和设置；改动走 dolphin-self-change。")
    for tokens in simple_commands(command):
        program = tokens[0]
        if program == "orca" and "worker-start" in tokens:
            reason = check_dispatch(tokens, cwd)
            if reason:
                return deny(reason)
        if program == "orca" and "automations" in tokens and "create" in tokens and "--once" in tokens:
            if option(tokens, "--item") is None:
                return deny("守卫：一次性等待是一个约定，必须用 --item 挂到事项上，让它由记录关闭。")
        line = " ".join(tokens)
        for pattern, label in MUTATING:
            if pattern.search(line) and not TOKEN.exists():
                return deny("守卫：海豚不亲手执行%s。派 worker 去做；需要船长的话就先出决定卡片。" % label)
    return 0


def pre_tool(event):
    tool = event.get("tool_name", "")
    tool_input = event.get("tool_input") or {}
    cwd = event.get("cwd") or str(HOME)
    if tool in EDIT_TOOLS:
        return check_edit(tool_input, cwd)
    if tool == "Bash":
        return check_bash(tool_input.get("command", ""), cwd)
    return 0


def prompt(event):
    text = event.get("prompt") or ""
    armed = any(line.strip().startswith(EXCEPTION_MARKER) for line in text.splitlines())
    if armed:
        TOKEN.parent.mkdir(parents=True, exist_ok=True)
        TOKEN.write_text("armed by the captain's message for this turn\n", encoding="utf-8")
    elif TOKEN.exists():
        TOKEN.unlink()
    return 0


def stop(_event):
    if TOKEN.exists():
        TOKEN.unlink()
    return 0


def main(argv):
    handlers = {"pre-tool": pre_tool, "prompt": prompt, "stop": stop}
    if len(argv) != 1 or argv[0] not in handlers:
        print("usage: guard.py pre-tool|prompt|stop", file=sys.stderr)
        return 2
    try:
        event = json.load(sys.stdin)
    except ValueError as error:
        if argv[0] == "pre-tool":
            return deny("守卫：读不懂钩子输入（%s），按失败处理。" % error)
        return 0
    return handlers[argv[0]](event)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
