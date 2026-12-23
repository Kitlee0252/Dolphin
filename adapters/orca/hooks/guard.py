#!/usr/bin/env python3
"""Dolphin's guard for its own Orca bot session (Claude Code hooks).

Installed to <bot home>/.claude/hooks/guard.py; the bot home is two levels up.

  guard.py pre-tool   PreToolUse: Dolphin commands, it does not execute.
  guard.py prompt     UserPromptSubmit: arm the captain's one-turn exception.
  guard.py stop       Stop: the exception ends with the turn.

The exception is armed only by a line in the captain's message that starts with
EXCEPTION_MARKER; any other prompt (worker mail, automation wake) disarms it.

A Bash command that names the guard's own files (GUARD_STATE), other than as
the script of a plain check script run, is split at ; && || | and newlines. Each part that names them must be read with certainty as
viewing (VIEWERS, grep, sed -n <range>p, sort without an output option), a run
of a read-only check script installed beside this file (RUNNABLE), or an orca
command that carries the names only as text (ORCA_TEXT); so must every command
its output is piped to, as a viewer. Other parts are left to the other rules.
The whole command is denied when its boundaries cannot be told (subshells,
heredocs, backticks, braces, comments, &), or when another part could change
what a part does or is unknowable (alias, eval, source, assignments, compound
commands, cd into .claude, a program run by its file path). The captain's exception does not change this.

Project notes live in <project>/.dolphin/ for each project in data/projects.md.
They are writable only while .dolphin/.gitignore ignores everything ("*"), so
they never enter the project's history.
"""
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

HOOKS_DIR = Path(__file__).resolve().parent
HOME = HOOKS_DIR.parents[1]
TOKEN = HOOKS_DIR.parent / "state" / "allow-turn"
EXCEPTION_MARKER = "海豚亲手"
WRITABLE = [HOME / "data", HOME / "memory", HOME / "MEMORY.md"]
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
DOD_FILE = HOME / "skills" / "dolphin-dispatch" / "definition-of-done.md"
LEDGER = HOME / "data" / "self-change-ledger.md"
SELF_PROJECT = re.compile(r"dolphin(?![\w-])", re.IGNORECASE)
NOTES_DIR = ".dolphin"
IGNORE_ALL = "*\n"
PROJECT_LINE = re.compile(r"^-[^|]+\|\s*(/[^\s|（(]+)", re.MULTILINE)
RUNNABLE = {"brief_check.py", "done_check.py", "stow_budget.py", "worker_watch.py"}
PYTHONS = {"python3", "python"}
# `python3 [-I] <script>.py` standing where a command starts.
SCRIPT_RUN = re.compile(
    r"(?P<lead>(?:^|[;|&(\n])[ \t]*(?:[A-Za-z_]\w*=[^\s;|&]*[ \t]+)*)"
    r"(?P<python>python3?)(?:[ \t]+-I)?[ \t]+(?P<quote>[\"']?)(?P<script>[^\s\"';|&<>()]+\.py)(?P=quote)(?![^\s;|&<>()])")

sys.path.insert(0, str(HOOKS_DIR))
import brief_check  # noqa: E402  (installed beside this file)
import done_check  # noqa: E402  (installed beside this file)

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

# Shell syntax whose extent is certain; anything it does not match is unknown.
NAME = r"[A-Za-z_]\w*"
# A command substitution with no nesting, heredoc or comment inside.
SUBSTITUTION = r'''\$\((?:[^()'"`\\#<$]|'[^']*'|"(?:[^"\\$`]|\\.)*"|\$NAME)*\)'''.replace("NAME", NAME)
EXPANSION = r"\$%s|\$\{#?%s\}|\$[?#@*$!0-9]|%s" % (NAME, NAME, SUBSTITUTION)
EDGE_BEFORE = r"(?<![^ \t\n;|&])"
EDGE_AFTER = r"(?![^ \t\n;|&])"
SHELL_PIECE = re.compile("|".join([
    r"(?P<joined>\\\n)",
    r"(?P<blank>[ \t]+)",
    r"(?P<separator>&&|\|\||[;|\n])",
    # Output dropped or sent to another descriptor writes nothing.
    r"(?P<quiet>(?:%s[12])?>(?:&[12]|[ \t]*/dev/null)%s)" % (EDGE_BEFORE, EDGE_AFTER),
    r"(?P<redirect>(?:&>|>&|>>|>\||>|<(?![<>]))(?!\())",
    # The one expansion read as a plain word: how Dolphin is told to call orca.
    r'''(?P<orca>%s"\$\{ORCA_CLI_COMMAND:-orca\}"%s)''' % (EDGE_BEFORE, EDGE_AFTER),
    r"'(?P<single>[^']*)'",
    r'''"(?P<double>(?:[^"\\$`]|\\[\s\S]|%s|\$(?![({\[]))*)"''' % EXPANSION,
    r"(?P<expansion>%s)" % EXPANSION,
    r"\\(?P<escaped>.)",
    # Braces only as git writes @{u}; any other brace may group or expand.
    r'''(?P<bare>(?:@\{\w*\}|[^ \t\n;|&<>(){}$`'"\\])+)''',
]))
# None of these has an option that writes a file or runs a program.
VIEWERS = {"cat", "cut", "echo", "head", "jq", "ls", "nl", "pwd", "tail", "tr", "true", "wc"}
SORT_OPTION = re.compile(r"-[bdfghinrsuV]+|-[kt].*")
# Builtins that change what a later command does, and compound commands, whose
# output leaves through a later part than the one that produced it.
CHANGES_SHELL = {
    ".", "alias", "autoload", "declare", "disable", "emulate", "enable", "eval", "exec", "export",
    "float", "getopts", "hash", "integer", "let", "local", "mapfile", "read", "readarray", "readonly",
    "rehash", "set", "setopt", "shopt", "source", "trap", "typeset", "unalias", "unfunction", "unhash",
    "unset", "unsetopt", "zmodload",
    "!", "case", "coproc", "do", "done", "elif", "else", "end", "esac", "fi", "for", "foreach",
    "function", "if", "repeat", "select", "then", "until", "while",
}
ASSIGNMENT = re.compile(r"%s(?:\[[^\]]*\])?\+?=" % NAME)
LAST_ARGUMENT = re.compile(r"\$\{?_(?!\w)")
# grep may be ugrep, whose long options can write files and run programs.
GREP_OPTION = re.compile(r"-[cEFGhHiIlLnoqrRsvwxz]+|-[ABCm]\d*|-e|--|--(?:include|exclude|exclude-dir|color)(?:=.*)?")
SED_PRINT = re.compile(r"(?:\d+|\$)(?:,(?:\d+|\$))?p")
# orca commands that only record or deliver text, and the flags that hold it.
ORCA_TEXT = {
    "bot item add", "bot item set", "bot item comment", "bot item done",
    "orchestration send", "orchestration reply", "orchestration ask",
    "orchestration task-create", "orchestration task-update",
    "automations create", "automations edit", "worktree set",
}
TEXT_FLAGS = {
    "--ask", "--body", "--comment", "--description", "--display-name", "--done-means", "--name",
    "--note", "--option", "--prompt", "--question", "--reason", "--result", "--spec",
    "--subject", "--task-title", "--text", "--title",
}
PLAIN_FLAGS = {
    "--agent", "--bot", "--by", "--chat", "--day", "--dispatch-id", "--effort", "--expected-version",
    "--file", "--for", "--force", "--from", "--id", "--item", "--json", "--link", "--model", "--multi",
    "--once", "--outcome", "--priority", "--recommended", "--run", "--schedule", "--status",
    "--task-id", "--thread-id", "--time", "--timezone", "--to", "--trigger", "--type", "--worktree",
}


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


def project_roots():
    """The project folders registered in data/projects.md."""
    registry = HOME / "data" / "projects.md"
    if not registry.is_file():
        return []
    return [Path(raw).resolve() for raw in PROJECT_LINE.findall(registry.read_text(encoding="utf-8"))]


def check_project_notes(path, tool_input):
    """None when path is not in a registered project's notes folder, else a decision."""
    for root in project_roots():
        notes = root / NOTES_DIR
        if not inside(path, notes):
            continue
        ignore = notes / ".gitignore"
        if path == ignore:
            if "content" in tool_input and tool_input["content"] == IGNORE_ALL:
                return 0
            return deny("守卫：%s 只能用 Write 写成一行 *，让整个 .dolphin/ 永远不进项目的版本历史。" % ignore)
        if ignore.is_file() and ignore.read_text(encoding="utf-8").splitlines()[:1] == ["*"]:
            return 0
        return deny("守卫：先用 Write 写 %s，内容只有一行 *，再写项目资料；项目资料从不进入项目的版本历史。" % ignore)
    return None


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
    notes = check_project_notes(path, tool_input)
    if notes is not None:
        return notes
    if TOKEN.exists() and not inside(path, HOME / ".claude"):
        return 0
    return deny(
        "守卫：海豚只指挥不执行，只能写自己家目录的 data/、memory/、MEMORY.md 和已登记项目的 .dolphin/。"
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
            if DOD_FILE.is_file():
                dod_text = DOD_FILE.read_text(encoding="utf-8")
            else:
                dod_text = ""
                problems.append("Definition of done 文件缺失：%s（重新安装 Dolphin）" % DOD_FILE)
            problems += brief_check.check(path.read_text(encoding="utf-8"), item=item,
                                          coding_block=block, dod_text=dod_text)
    if problems:
        return "守卫：派工被拒，任务书不是完整的约定。\n- " + "\n- ".join(problems)
    return None


def runs_check_script(tokens, cwd):
    """True when the simple command only runs one of the RUNNABLE check scripts."""
    if tokens[0] not in PYTHONS:
        return False
    args = [t for t in tokens[1:] if not t.startswith("-")]
    if not args:
        return False
    script = Path(args[0])
    if not script.is_absolute():
        script = Path(cwd) / script
    script = script.resolve()
    if script.parent != HOOKS_DIR or script.name not in RUNNABLE:
        return False
    return not any(GUARD_STATE.search(t) for t in args[1:])


class Part(NamedTuple):
    """One command between separators, as far as it can be read."""
    words: list
    text: str
    unclear: bool  # holds an expansion, or a redirect that reads or writes a file
    piped: bool    # its output goes into the next part


def shell_parts(command):
    """The parts of a shell line, or None when their boundaries are not certain."""
    parts, words, word, unclear, start, position = [], [], None, False, 0, 0
    while position < len(command):
        piece = SHELL_PIECE.match(command, position)
        if not piece:
            return None
        before, position = position, piece.end()
        kind, text = piece.lastgroup, piece.group(piece.lastgroup)
        if kind == "joined":
            continue
        if kind in ("orca", "single", "double", "expansion", "escaped", "bare"):
            # A leading glob can expand into an option, a leading # hides the rest.
            if kind == "bare" and word is None and text[0] in "*?[#":
                return None
            if kind == "orca":
                text = "orca"
            if kind == "expansion":
                unclear = True
            if kind == "double":
                unclear = unclear or "$" in re.sub(r"\\[\s\S]", "", text)
                text = re.sub(r'\\(["\\$`])|\\\n', r"\1", text)
            word = (word or "") + text
            continue
        if word is not None:
            words.append(word)
            word = None
        if kind == "redirect":
            if not words:
                return None
            unclear = True
        if kind == "separator":
            if words:
                parts.append(Part(words, command[start:before], unclear, text == "|"))
                words, unclear = [], False
            start = position
    if word is not None:
        words.append(word)
    if words:
        parts.append(Part(words, command[start:], unclear, False))
    return parts


def changes_later_parts(part):
    """True when the part could change what another part does."""
    words = part.words
    while words and words[0] in {"builtin", "command", "nocorrect", "noglob", "time", "-"}:
        words = words[1:]
    if not words:
        return False
    if all(ASSIGNMENT.match(w) for w in words):
        return True
    while ASSIGNMENT.match(words[0]):
        words = words[1:]
    program, args = words[0], words[1:]
    if program in ("cd", "chdir", "pushd"):
        # The directory outlives the command: later names would not spell .claude.
        return part.unclear or any(a == "-" or ".claude" in a.lower() or set(a) & set("*?[") for a in args)
    if program in ("print", "printf"):
        return "-v" in args
    # An expanded command word could be any of these, and a program run by its
    # file path could be anything.
    expanded = part.unclear and "$" in program
    return expanded or "/" in program or program in CHANGES_SHELL


def only_views(words):
    program, args = words[0], words[1:]
    if program in VIEWERS:
        return True
    if program == "sort":
        return all(SORT_OPTION.fullmatch(a) for a in args if a.startswith("-"))
    if program == "uniq":
        # A second operand is an output file, so it may only read its input pipe.
        return all(a.startswith("-") for a in args)
    if program == "grep":
        return all(GREP_OPTION.fullmatch(a) for a in args if a.startswith("-"))
    if program == "sed":
        return (len(args) >= 2 and args[0] == "-n" and SED_PRINT.fullmatch(args[1]) is not None
                and not any(a.startswith("-") for a in args[2:]))
    return False


def only_mentions(words):
    """True when an orca command names the guard's files only inside its text."""
    if words[0] != "orca":
        return False
    for size in (3, 2):
        if " ".join(words[1:1 + size]) in ORCA_TEXT:
            rest = words[1 + size:]
            break
    else:
        return False
    i = 0
    while i < len(rest):
        flag, has_value, _ = rest[i].partition("=")
        if flag in TEXT_FLAGS:
            if not has_value and i + 1 < len(rest) and not rest[i + 1].startswith("--"):
                i += 1
        elif (flag.startswith("--") and flag not in PLAIN_FLAGS) or GUARD_STATE.search(rest[i]):
            return False
        i += 1
    return True


def runs_only_check_script(words, cwd):
    """True for `python3 [-I] <check script> ...`, with no flag that runs other code."""
    script = words[2:] if words[1:2] == ["-I"] else words[1:]
    return bool(script) and not script[0].startswith("-") and runs_check_script(words, cwd)


def leaves_guard_alone(command, cwd):
    """True only when no part of the command can change the guard's files by naming them."""
    parts = shell_parts(command)
    if parts is None or any(changes_later_parts(part) or LAST_ARGUMENT.search(part.text) and part.unclear
                            for part in parts):
        return False
    from_guard = False  # the part reads the output of one that names the guard's files
    for part in parts:
        names = bool(GUARD_STATE.search(part.text) or GUARD_STATE.search(" ".join(part.words)))
        if from_guard:
            if part.unclear or not only_views(part.words):
                return False
        elif names:
            if part.unclear or not (only_views(part.words) or only_mentions(part.words)
                                    or runs_only_check_script(part.words, cwd)):
                return False
        from_guard = part.piped and (names or from_guard)
    return True


def without_check_runs(command, cwd):
    """The command's text minus each check script run, whose own path changes nothing."""
    def drop(run):
        if runs_check_script([run["python"], run["script"]], cwd):
            return run["lead"]
        return run[0]
    return SCRIPT_RUN.sub(drop, command)


def names_guard_state(command, cwd):
    """True when the command names the guard's files other than to run a check script."""
    # Both readings: the text keeps a path that splitting loses behind a
    # substitution or heredoc; the split commands join one that quotes break up.
    return bool(GUARD_STATE.search(without_check_runs(command, cwd))) or any(
        GUARD_STATE.search(" ".join(tokens)) for tokens in simple_commands(command)
        if not runs_check_script(tokens, cwd))


def ship_briefs(item):
    """The ship briefs filed for one item, as their texts."""
    texts = []
    for path in sorted((HOME / "data" / "briefs").glob("%s-*.md" % item)):
        text = path.read_text(encoding="utf-8")
        if brief_check.field(brief_check.sections(text).get("Dolphin spec", ""), "Kind") == "ship":
            texts.append(text)
    return texts


def changes_dolphin(brief):
    project = brief_check.field(brief_check.sections(brief).get("Dolphin spec", ""), "Project")
    return SELF_PROJECT.match(project or "") is not None


def ledger_lists_change(item):
    """True when the ledger's section of landed self-changes names the item."""
    if not LEDGER.is_file():
        return False
    changed = brief_check.sections(LEDGER.read_text(encoding="utf-8")).get("已改", "")
    return re.search(r"#%s(?!\d)" % re.escape(item), changed) is not None


class OrcaReadError(Exception):
    pass


def orca_read(args):
    """The result of one read-only orca call; a failed read raises, never reads as empty."""
    try:
        done = subprocess.run(["orca", *args], capture_output=True, text=True, timeout=60)
        answer = json.loads(done.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise OrcaReadError("orca %s：%s" % (" ".join(args), error))
    if not answer.get("ok"):
        code = (answer.get("error") or {}).get("code", "unknown")
        raise OrcaReadError("orca %s：%s" % (" ".join(args), code), code)
    return answer["result"]


def leftover_worktrees(item):
    """The worktrees the item's workers created that Orca still has."""
    links = orca_read(["bot", "item", "show", item, "--json"])["item"]["links"]
    left = []
    for link in links:
        if link.get("kind") != "dispatch":
            continue
        worker = orca_read(["orchestration", "worker-show", "--dispatch", link["ref"], "--json", "--full"])["worker"]
        for effect in worker.get("effects") or []:
            if effect.get("kind") != "worktree" or effect.get("action") != "created_child":
                continue
            try:
                orca_read(["worktree", "show", "--worktree", "id:" + effect["id"], "--json"])
            except OrcaReadError as error:
                if error.args[1:] == ("selector_not_found",):
                    continue
                raise
            left.append(effect["id"])
    return left


def check_item_done(tokens):
    tail = tokens[tokens.index("done") + 1:]
    item = tail[0] if tail and not tail[0].startswith("-") else option(tail, "--id")
    if item is None or TOKEN.exists():
        return None
    item = item.lstrip("#")
    briefs = ship_briefs(item)
    if briefs:
        if "--force" in tail:
            return "守卫：ship 事项不强制关闭。挂着未合并 PR 或活着的 worker 时关闭等于丢弃未落地的工作，这是关口动作，要船长对这一件事的话。"
        claims = [m.group(1) for text in briefs for m in re.finditer(r"^Landed:[ \t]*(.+)$", text, re.MULTILINE)]
        if not claims:
            return ("守卫：ship 事项关闭前要先核实落地。在任务书末尾写一行 Landed: <PR 链接>，"
                    "或 Landed: <提交 sha> on <分支> in <仓库路径>；守卫会自己核对。")
        problems = done_check.check_landed(claims[-1])[0]
        if problems:
            return "守卫：落地核实没通过，事项不关闭。\n- " + "\n- ".join(problems)
        if any(changes_dolphin(text) for text in briefs) and not ledger_lists_change(item):
            return ("守卫：改动海豚自己的事项关闭前，先在 data/self-change-ledger.md 的「已改」一节记一行，"
                    "写上 #%s，标为未验证（见 dolphin-self-change）。" % item)
    try:
        left = leftover_worktrees(item)
    except OrcaReadError as error:
        return "守卫：读不到事项 %s 的 worker 工作区（%s），按失败处理，事项不关闭。" % (item, error.args[0])
    if left:
        return ("守卫：事项关闭前，先删掉它的 worker 建的工作区（窗口随之关闭）：\n"
                + "\n".join("orca worktree rm --worktree 'id:%s'" % tree for tree in left)
                + "\n不加 --force。Orca 拒绝删除（有未提交或未跟踪的改动、进程还在）是一个发现：查明原因告诉船长，不强制。")
    return None


def check_bash(command, cwd):
    if names_guard_state(command, cwd) and not leaves_guard_alone(command, cwd):
        return deny("守卫：海豚不改自己的守卫和设置；改动走 dolphin-self-change。"
                    "只查看就让提到这些路径的那一段单用 cat、ls、grep、head、tail、wc、jq 或 sed -n，"
                    "不带变量、重定向、循环，也不先 cd 进 .claude；只是在 orca 的文字参数里提到时用单引号。")
    for tokens in simple_commands(command):
        program = tokens[0]
        if program == "orca" and tokens[1:4] == ["bot", "item", "done"]:
            reason = check_item_done(tokens)
            if reason:
                return deny(reason)
        if program == "orca" and "worker-start" in tokens:
            reason = check_dispatch(tokens, cwd)
            if reason:
                return deny(reason)
        if program == "orca" and tokens[1:3] == ["worktree", "rm"] and "--force" in tokens and not TOKEN.exists():
            return deny("守卫：强制删除工作区会丢掉未提交的改动，这是丢弃未落地的工作，要船长对这一件事的话。")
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
