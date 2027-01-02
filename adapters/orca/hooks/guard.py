#!/usr/bin/env python3
"""Dolphin's guard for its own Orca bot session (Claude Code, Codex, and Antigravity hooks).

Installed to <bot home>/.claude/hooks/guard.py; the bot home is two levels up.

  guard.py [--agy] pre-tool   PreToolUse: Dolphin commands, it does not execute.
  guard.py [--agy] prompt     UserPromptSubmit / PreInvocation: arm the captain's one-turn exception.
  guard.py [--agy] stop       Stop: the exception ends with the turn.

Claude Code edits files with Edit or Write; Codex with apply_patch (every path of
which is judged the same way); Antigravity (agy) with write_file or edit_file,
runs commands with run_command, and sends background task input with manage_task.

The exception is armed only by a line in the captain's message that starts with
EXCEPTION_MARKER; any other prompt (worker mail, automation wake) disarms it.

The guard's own files may be viewed, mentioned in orca text, and their check
scripts (RUNNABLE) run; other commands naming them are denied. This stops slips,
not deliberate evasion.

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

HOOKS_DIR = Path(__file__).resolve().parent
HOME = HOOKS_DIR.parents[1]
TOKEN = HOOKS_DIR.parent / "state" / "allow-turn"
EXCEPTION_MARKER = "海豚亲手"
WRITABLE = [HOME / "data", HOME / "memory", HOME / "MEMORY.md"]
PROTECTED = [HOME / ".claude", HOME / ".codex", HOME / ".agents"]
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
AGY_EDIT_TOOLS = {"write_file", "edit_file"}
AGY_DISALLOWED = {
    "invoke_subagent": "派 worker 请用 orca orchestration worker-start，不用 Antigravity 自带子 agent。",
    "define_subagent": "派 worker 请用 orca orchestration worker-start，不用 Antigravity 自带子 agent。",
    "manage_subagents": "管理 worker 请用 orca orchestration，不用 Antigravity 自带子 agent。",
    "send_message": "给 worker 发消息请用 orca orchestration send/reply，不用 Antigravity 自带消息工具。",
    "run_workflow": "多步任务派 worker 或常驻 bot 做，不用 Antigravity 自带 workflow。",
    "swarm": "多任务并行请通过 orca orchestration 派 worker，不用 Antigravity 自带 swarm。",
    "ask_question": "只有船长能做的决定请用 Orca 决定卡片（orca bot item set --status needs-you --ask ...），不用对话内提问工具。",
    "schedule": "等待和定时必须走 Orca 定时任务（orca automations create --once ... --item <n>），不用会话内定时器。",
}
PATCH_HEADER = re.compile(r"\*\*\* (Add File|Delete File|Update File|Move to): (.+)")
PATCH_PROGRAMS = {"apply_patch", "applypatch"}
DOD_FILE = HOME / "skills" / "dolphin-dispatch" / "definition-of-done.md"
LEDGER = HOME / "data" / "self-change-ledger.md"
SELF_PROJECT = re.compile(r"dolphin(?![\w-])", re.IGNORECASE)
NOTES_DIR = ".dolphin"
IGNORE_ALL = "*\n"
PROJECT_LINE = re.compile(r"^-[^|]+\|\s*(/[^\s|（(]+)", re.MULTILINE)
RUNNABLE = {"brief_check.py", "done_check.py", "stow_budget.py", "worker_watch.py"}
PYTHONS = {"python3", "python"}
ORCA_DEFAULT = "${ORCA_CLI_COMMAND:-orca}"
# Redirects that write no file.
QUIET = re.compile(r"[12]?>[ \t]*/dev/null(?![\w./-])|2>&1")
RUNS_INPUT = re.compile(r"\|&?\s*(?:\S*/)?(?:xargs|sudo|env|sh|bash|zsh|python3?|node|tee|while)\b")
WRITERS = {"cp", "mv", "rm", "trash", "tee", "chmod", "chown", "touch", "truncate", "ln", "install", "dd"}
PY_WRITES = [
    re.compile(r"""open\(\s*([^,)]+)\s*,\s*(?:mode\s*=\s*)?['"][^'"]*[wax+][^'"]*['"]"""),
    re.compile(r"""Path\(\s*([^)]+)\s*\)\.(?:write_text|write_bytes|unlink|rename|replace|mkdir|rmdir|chmod|touch)\("""),
    re.compile(r"""\b(?:os\.(?:remove|unlink|rename|replace|chmod|chown|truncate|symlink|link)|shutil\.(?:copy\w*|move|rmtree))\(([^)]*)\)"""),
]

sys.path.insert(0, str(HOOKS_DIR))
import brief_check  # noqa: E402  (installed beside this file)
import done_check  # noqa: E402  (installed beside this file)

# Matched against one simple command at a time, starting at its program name,
# so words inside another command's text arguments never trigger it.
MUTATING = [
    (re.compile(r"^git\s+(?:-C\s+\S+\s+)?(?:clone|commit|push|merge(?=\s|$)|rebase|reset|revert|cherry-pick|checkout|switch|restore|clean|stash(?!\s+(?:list|show)\b)|tag|am|apply|rm|mv|branch\s+-[dDmM]|worktree\s+(?:add|remove|prune|move))\b"),
     "会改动仓库的 git 命令"),
    (re.compile(r"^gh\s+(?:pr\s+(?:merge|close|create|edit|review|comment|ready|reopen)|issue\s+(?:create|close|edit|comment|delete)|repo\s+(?:create|delete|edit|archive|rename|fork)|release\s+(?:create|delete|edit|upload))\b"),
     "会改动 GitHub 的 gh 命令"),
    (re.compile(r"^gh\s+api\b.*(?:-X|--method)\s*(?:POST|PUT|PATCH|DELETE)\b"), "会改动 GitHub 的 gh api 写请求"),
    (re.compile(r"^(?:npm|pnpm|yarn|bun)\s+(?:install|i|add|remove|publish|run|exec|dlx)\b"), "包管理和构建命令"),
    (re.compile(r"^(?:npx|bunx)\b"), "包执行命令"),
    (re.compile(r"^wrangler\s+(?:deploy|publish|delete|secret|d1\s+migrations\s+apply)\b"), "部署命令"),
    (re.compile(r"^vercel\b"), "部署命令"),
]
GUARD_STATE = re.compile(r"\.claude/(?:state|hooks|settings)|\.codex/(?:hooks|config)|\.agents/(?:hooks|\.dolphin-installed)|allow-turn")
PROTECTED_PATH = re.compile(GUARD_STATE.pattern + r"|(?<![\w.-])SOUL\.md(?![\w.-])|(?<![\w.-])skills/")
PATH_TOKEN_BEFORE = re.compile(r"[^\s'\"`;|&<>()=:]+$")
SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")", ";;", "|&"}
PREFIXES = {"sudo", "env", "command", "time", "nohup", "exec", "do"}


def simple_commands(command):
    """Split a shell command line into simple commands, each a token list.

    ORCA_DEFAULT, or a variable set to it earlier in the command, becomes plain orca.
    """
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
    orca_words = {ORCA_DEFAULT}
    for tokens in result:
        while tokens and (tokens[0] in PREFIXES or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0])):
            name, _, value = tokens[0].partition("=")
            if value in orca_words:
                orca_words.add("$" + name)
            tokens = tokens[1:]
        if tokens:
            tokens = ["orca" if tokens[0] in orca_words else Path(tokens[0]).name] + tokens[1:]
            cleaned.append(tokens)
    return cleaned


def deny(reason, agy=False):
    if agy:
        print(json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False))
        return 0
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }, ensure_ascii=False))
    return 0


def allow(agy=False):
    if agy:
        print(json.dumps({"decision": "allow"}))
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


def notes_folder(path):
    """The registered project's notes folder that holds path, or None."""
    for root in project_roots():
        if inside(path, root / NOTES_DIR):
            return root / NOTES_DIR
    return None


def notes_refusal(path, notes, tool_input):
    """Why this file in a notes folder may not be written, or None."""
    ignore = notes / ".gitignore"
    if path == ignore:
        if "content" in tool_input and tool_input["content"] == IGNORE_ALL:
            return None
        return "守卫：%s 只能整个写成一行 *，让整个 .dolphin/ 永远不进项目的版本历史。" % ignore
    if ignore.is_file() and ignore.read_text(encoding="utf-8").splitlines()[:1] == ["*"]:
        return None
    return "守卫：先单独写好 %s（内容只有一行 *），再写项目资料；项目资料从不进入项目的版本历史。" % ignore


def edit_refusal(raw, tool_input, cwd):
    """Why this file may not be written, or None. tool_input has "content" when the whole file is written."""
    path = Path(raw)
    if not path.is_absolute():
        path = Path(cwd) / path
    path = path.resolve()
    if writable(path):
        return None
    notes = notes_folder(path)
    if notes is not None:
        return notes_refusal(path, notes, tool_input)
    if TOKEN.exists() and not any(inside(path, root) for root in PROTECTED):
        return None
    return (
        "守卫：海豚只指挥不执行，只能写自己家目录的 data/、memory/、MEMORY.md 和已登记项目的 .dolphin/。"
        "%s 不在其中：项目改动派 worker 去做；SOUL.md、skills/、.claude/、.codex/ 和 .agents/ 改动走 dolphin-self-change。" % path
    )


def check_edit(tool_input, cwd):
    raw = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    if not raw:
        return deny("守卫：编辑请求没有文件路径。")
    reason = edit_refusal(raw, tool_input, cwd)
    return deny(reason) if reason else 0


def check_agy_edit(tool, tool_input, cwd, agy=True):
    raw = tool_input.get("Path")
    if not isinstance(raw, str) or not raw:
        return deny("守卫：编辑请求没有文件路径。", agy=agy)
    whole = {"content": tool_input["Content"]} if (
        tool == "write_file" and "Content" in tool_input and not tool_input.get("Append")
    ) else {}
    reason = edit_refusal(raw, whole, cwd)
    return deny(reason, agy=agy) if reason else allow(agy)


def patch_writes(patch):
    """[path, whole new content or None] for each file a patch adds, updates, deletes or moves to.

    Headers are matched as Codex matches them: surrounding space is ignored, except leading
    space inside an Update File section, where it marks an unchanged line of the file.
    """
    writes = []
    section = None
    for line in patch.split("\n"):
        line = line.rstrip("\r")
        header = PATCH_HEADER.match(line.rstrip() if section == "Update File" else line.strip())
        if header:
            operation, path = header.groups()
            writes.append([path, "" if operation == "Add File" else None])
            section = "Update File" if operation == "Move to" else operation
        elif section == "Add File" and line.startswith("+"):
            writes[-1][1] += line[1:] + "\n"
    return writes


def check_patch(tool_input, cwd):
    """One refused path refuses the patch; so does a patch whose paths cannot be read."""
    patch = tool_input.get("command")
    writes = patch_writes(patch) if isinstance(patch, str) else []
    if not writes:
        return deny("守卫：读不出这个 patch 要改哪些文件路径，按失败处理。")
    for path, content in writes:
        reason = edit_refusal(path, {} if content is None else {"content": content}, cwd)
        if reason:
            return deny(reason)
    return 0


def option(tokens, name):
    for i, token in enumerate(tokens):
        if token == name and i + 1 < len(tokens):
            return tokens[i + 1]
        if token.startswith(name + "="):
            return token.split("=", 1)[1]
    return None


def worktree_refusal(tail, cwd):
    """Why this dispatch's --worktree targets Dolphin's home directory, or None."""
    worktree = option(tail, "--worktree")
    if worktree is None:
        if option(tail, "--terminal"):
            return None
        return "不能把新 worker 派进海豚家目录：省略 --worktree 会落进海豚家目录，仓库任务用 --worktree new-child --repo <项目>，非仓库/跨项目任务用隐藏的干净本地 Git 载体仓库 --worktree new-child --repo <general-repo>，复用现有终端传 --terminal <handle>"
    if not worktree:
        return "不能把新 worker 派进海豚家目录：--worktree 不能为空"
    if worktree in ("current", "active"):
        return "不能用 --worktree %s 把新 worker 派进海豚家目录，仓库任务用 --worktree new-child --repo <项目>，非仓库/跨项目任务用隐藏的干净本地 Git 载体仓库 --worktree new-child --repo <general-repo>" % worktree
    if worktree in ("new-child", "new-top-level"):
        return None
    raw = worktree
    is_path = False
    if raw.startswith("path:"):
        raw = raw[len("path:"):]
        is_path = True
    elif raw.startswith("id:") and "::" in raw:
        raw = raw.split("::", 1)[1]
        is_path = True
    elif raw in (".", "..") or raw.startswith(("/", "~", "./", "../")) or "/" in raw:
        is_path = True
    if not is_path:
        return None
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = Path(cwd) / candidate
    resolved = candidate.resolve()
    if resolved == HOME or inside(resolved, HOME):
        return "不能把新 worker 派进海豚家目录（%s），仓库任务用 --worktree new-child --repo <项目>，非仓库/跨项目任务用隐藏的干净本地 Git 载体仓库 --worktree new-child --repo <general-repo>" % resolved
    return None


def check_dispatch(tokens, cwd):
    tail = tokens[tokens.index("worker-start") + 1:]
    if "--retry-of" in tail and "--task" in tail:
        return None
    problems = []
    wt_problem = worktree_refusal(tail, cwd)
    if wt_problem:
        problems.append(wt_problem)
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


def has_protected_path(pattern, text):
    """True when pattern matches allow-turn, a relative path, or a path inside HOME."""
    for match in pattern.finditer(text):
        if match.group(0) == "allow-turn":
            return True
        prefix = PATH_TOKEN_BEFORE.search(text[:match.start()])
        candidate = (prefix.group(0) if prefix else "") + match.group(0)
        if candidate.startswith("/"):
            if inside(Path(candidate).resolve(), HOME):
                return True
        elif candidate.startswith("~/"):
            if inside(Path(candidate).expanduser().resolve(), HOME):
                return True
        else:
            return True
    return False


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
    return not any(has_protected_path(PROTECTED_PATH, t) for t in args[1:])


def writes_protected(tokens, cwd):
    """True when a simple command visibly writes, deletes or runs a protected path."""
    if runs_check_script(tokens, cwd):
        return False
    line = " ".join(tokens)
    if not has_protected_path(PROTECTED_PATH, line):
        return False
    program = tokens[0]
    if any(set(t) <= set("<>|&012") and ">" in t and has_protected_path(PROTECTED_PATH, nxt)
           for t, nxt in zip(tokens, tokens[1:])):
        return True
    if program in WRITERS:
        return True
    if program == "sed" and any(t.startswith(("-i", "--in-place")) for t in tokens[1:]):
        return True
    if program in PYTHONS:
        return has_protected_path(GUARD_STATE, line) or any(
            has_protected_path(PROTECTED_PATH, m.group(1)) for p in PY_WRITES for m in p.finditer(line)
        )
    if program == "orca" and tokens[1:2] == ["terminal"]:
        return True
    return any(("$(" in t or "`" in t) and has_protected_path(PROTECTED_PATH, t) for t in tokens)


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


def check_bash(command, cwd, agy=False):
    shown = QUIET.sub("", command)
    if any(has_protected_path(PROTECTED_PATH, seg) and RUNS_INPUT.search(seg)
           for seg in re.split(r"&&|\|\||[;\n]", shown)):
        return deny("守卫：海豚不改自己的守卫和设置；改动走 dolphin-self-change。", agy=agy)
    for tokens in simple_commands(shown):
        if writes_protected(tokens, cwd):
            return deny("守卫：海豚不改自己的守卫和设置；改动走 dolphin-self-change。", agy=agy)
    for tokens in simple_commands(command):
        program = tokens[0]
        if program in PATCH_PROGRAMS:
            return deny("守卫：改文件直接用 apply_patch 工具，不从 shell 里运行它。", agy=agy)
        if program == "orca" and "--help" in tokens:
            continue
        if program == "orca" and tokens[1:4] == ["bot", "item", "done"]:
            reason = check_item_done(tokens)
            if reason:
                return deny(reason, agy=agy)
        if program == "orca" and "worker-start" in tokens:
            reason = check_dispatch(tokens, cwd)
            if reason:
                return deny(reason, agy=agy)
        if program == "orca" and tokens[1:3] == ["worktree", "rm"] and "--force" in tokens and not TOKEN.exists():
            return deny("守卫：强制删除工作区会丢掉未提交的改动，这是丢弃未落地的工作，要船长对这一件事的话。", agy=agy)
        if program == "orca" and "automations" in tokens and "create" in tokens and "--once" in tokens:
            if option(tokens, "--item") is None:
                return deny("守卫：一次性等待是一个约定，必须用 --item 挂到事项上，让它由记录关闭。", agy=agy)
        if tokens[:3] == ["npx", "--no-install", "wrangler"]:
            tokens = tokens[2:]
        line = " ".join(tokens)
        for pattern, label in MUTATING:
            if pattern.search(line) and not TOKEN.exists():
                return deny("守卫：海豚不亲手执行%s。派 worker 去做；需要船长的话就先出决定卡片。" % label, agy=agy)
    return allow(agy)


def pre_tool(event, agy=False):
    if not isinstance(event, dict):
        return deny("守卫：读不懂钩子输入，按失败处理。", agy=agy)
    is_agy = agy or ("toolCall" in event) or ("hookEventName" in event)
    if is_agy:
        call = event.get("toolCall")
        if not isinstance(call, dict):
            return deny("守卫：读不懂钩子工具调用，按失败处理。", agy=True)
        tool = call.get("name", "")
        tool_input = call.get("args")
        if tool_input is None:
            tool_input = {}
        if not isinstance(tool_input, dict):
            return deny("守卫：读不懂钩子工具参数，按失败处理。", agy=True)
    else:
        tool = event.get("tool_name", "")
        tool_input = event.get("tool_input") or {}
    cwd = event.get("cwd") or str(HOME)
    if tool in AGY_DISALLOWED:
        return deny("守卫：" + AGY_DISALLOWED[tool], agy=is_agy)
    if tool in EDIT_TOOLS:
        return check_edit(tool_input, cwd)
    if tool in AGY_EDIT_TOOLS:
        return check_agy_edit(tool, tool_input, cwd, agy=is_agy)
    if tool == "apply_patch":
        return check_patch(tool_input, cwd)
    if tool == "Bash":
        return check_bash(tool_input.get("command", ""), cwd, agy=is_agy)
    if tool == "run_command":
        command = tool_input.get("CommandLine")
        if not isinstance(command, str):
            return deny("守卫：读不懂命令内容，按失败处理。", agy=is_agy)
        return check_bash(command, cwd, agy=is_agy)
    if tool == "manage_task":
        if tool_input.get("Action") == "send_input":
            text = tool_input.get("Input")
            if not isinstance(text, str):
                return deny("守卫：读不懂发给后台任务的输入，按失败处理。", agy=is_agy)
            return check_bash(text, cwd, agy=is_agy)
        return allow(is_agy)
    return allow(is_agy)


def set_exception(text):
    armed = any(line.strip().startswith(EXCEPTION_MARKER) for line in text.splitlines())
    if armed:
        TOKEN.parent.mkdir(parents=True, exist_ok=True)
        TOKEN.write_text("armed by the captain's message for this turn\n", encoding="utf-8")
    elif TOKEN.exists():
        TOKEN.unlink()


def prompt(event, agy=False):
    is_agy = agy or (isinstance(event, dict) and event.get("hookEventName") == "PreInvocation")
    if is_agy:
        if isinstance(event, dict) and event.get("invocationNum", 0) == 0:
            set_exception(event.get("lastUserInput") or "")
        print("{}")
        return 0
    set_exception((event.get("prompt") if isinstance(event, dict) else "") or "")
    return 0


def stop(event, agy=False):
    is_agy = agy or (isinstance(event, dict) and event.get("hookEventName") == "Stop")
    if TOKEN.exists():
        TOKEN.unlink()
    if is_agy:
        print(json.dumps({"decision": "stop"}))
    return 0


def main(argv):
    agy = False
    if argv and argv[0] == "--agy":
        agy = True
        argv = argv[1:]
    handlers = {"pre-tool": pre_tool, "prompt": prompt, "stop": stop}
    if len(argv) != 1 or argv[0] not in handlers:
        print("usage: guard.py [--agy] pre-tool|prompt|stop", file=sys.stderr)
        return 2
    mode = argv[0]
    try:
        event = json.load(sys.stdin)
    except ValueError as error:
        if mode == "pre-tool":
            return deny("守卫：读不懂钩子输入（%s），按失败处理。" % error, agy=agy)
        if agy and mode == "prompt":
            print("{}")
        elif agy and mode == "stop":
            print(json.dumps({"decision": "stop"}))
        return 0
    return handlers[mode](event, agy=agy)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
