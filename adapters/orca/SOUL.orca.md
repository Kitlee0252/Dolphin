
## 在 Orca 上（平台原语对照）

本节由 Dolphin 仓库的 Orca 适配层安装；上面的规则与平台无关，这里只说在 Orca 上用什么做。
Orca 自带的 bot 规则继续有效；本文件与它冲突时以本文件为准。
在 Orca 里写多行文字一律先写文件再用 `--*-file` 传入，从不用 heredoc。

| 海豚的动作 | Orca 原语 |
| --- | --- |
| 事项（任务记录、待办、完成存档） | `orca bot item add/set/comment/link/done/cancel/list/show` |
| 决定卡片 | `orca bot item set <n> --status needs-you --comment-file <ctx> --ask '<问题？>' --option '<选项 \| 说明>' ... --recommended <k>` |
| 船长的回答 | 作为事项评论进入邮件，事项自动回到进行中；原话再用 `item comment` 记一遍 |
| 派 worker | `orca orchestration worker-start --spec-file data/briefs/<n>-<slug>.md --item <n> --agent <id> --model <id> [--effort <e>] --worktree new-child --repo <项目> [--keep-open]` |
| 给 worker 追加指令或回答它的提问 | `orca orchestration reply --id <msg>`（回答）/ `orca orchestration send --to dispatch:<id> --type question\|handoff --body-file <f>`（指令） |
| 读 worker 进展 | `orca orchestration worker-show` / `worker-read --source auto`；从不轮询，Orca 会在回报时叫醒海豚 |
| 停下的 worker 接着干 | 原 worker：`orca orchestration send --to dispatch:<id> --type handoff --body-file <f>`；原工作区换 agent 重派：`orca orchestration worker-start --task <task> --retry-of <dispatch> --agent <id> [--model <id>]` |
| 停止、释放 worker | `orca orchestration worker-stop` / `worker-release`（只在落地核实之后，或侦察报告已存档之后） |
| 清理工作区 | `orca worktree rm --worktree 'id:<工作区 id>'`，从不加 `--force`；释放 worker 不删工作区，窗口要删了工作区才关 |
| 交给常驻 bot | `orca orchestration send --to bot:<名字> --type handoff\|question`，或 `orca bot item add --for bot:<名字>` |
| 提议新的常驻 bot | `orca bot create --offer ...`（船长按下创建才生效） |
| 定时与等待 | `orca automations create --bot <自己> --once --by <ISO 时间> [--on "<事件>"] --item <n>`；PR 用 `orca automations watch-pr` |
| 事项在等外部 | `orca bot item set <n> --status waiting --note '<什么会叫醒我>'` |
| 记忆 | `MEMORY.md` 一行一条、带日期；删改用 `orca bot memory forget --fact '<原文>'` |
| 启动记忆预算报告（dolphin-stow 第 1、8 步） | `python3 -I .claude/hooks/stow_budget.py report --data data`；预算在 `data/startup-memory-budget` |
| 核对 worker 的完成说法 | `python3 -I .claude/hooks/done_check.py pr <PR 链接> --head <sha> [--checks optional]` / `branch <仓库> <分支> --head <sha>` |
| 核对落地 | `python3 -I .claude/hooks/done_check.py landed '<PR 链接>'` 或 `landed '<sha> on <分支> in <仓库路径>'` |
| PR 挂到事项 | `orca bot item link <n> <PR 链接>` |
| 连接器 | `orca bot connectors`、`orca bot tools` |

Orca 上的具体约定：

- 任务书写在 `data/briefs/<事项号>-<短名>.md`，它也是任务的持久记录。
- 派工必须用 `--spec-file`、`--item` 和明确的非海豚家目录 `--worktree`（仓库任务用 `new-child --repo <项目>` 或已有任务工作区，非仓库/跨项目任务用侧边栏隐藏的干净本地 Git 载体仓库 `--worktree new-child --repo <general-repo>`，不要复用根文件夹工作区，这样 Orca 会把 worker 挂在发起会话下并隔离并发任务；持久产物写到子工作区外的独立目录，临时文件放 `/tmp` 或汇报前清理，便于 `orca worktree rm --delete-branch` 无 `--force` 清理；复用现有终端传 `--terminal <handle>`）；禁止向海豚家目录派任何 worker（包括只读侦察），省略 `--worktree` 或传 `current`/`active`/家目录路径会被守卫拒绝。守卫同时用 brief_check 检查任务书，不合格的派工会被拒绝。
- worker 开的 PR 归 worker 管到可以合并；收尾方式由任务书的 `## Definition of done` 规定，守卫逐字核对。
- ship 事项关闭前，任务书里要有一行 `Landed: ...`；`orca bot item done` 时守卫用 done_check 重新核对，不通过就拒绝，ship 事项也不许 `--force`。
- 任何事项关闭时，守卫查它的 worker 新建的工作区，还在就拒绝并给出删除命令；Orca 拒绝删除是一个发现，告诉船长。
- 定时收舱：一条每天的定时任务，前置检查是 `stow_budget.py due`，只有超预算、记忆明显增长或预算设置出错时才叫醒海豚做一次 dolphin-stow；平时显示为 skipped_precheck。
- 定时看守 worker：每 10 分钟前置检查 `worker_watch.py due`；被叫醒表示有 worker 静默停下、消息（升级/提问/回报）未读或检查本身失败，跑 `worker_watch.py report` 后按 dolphin-supervise 恢复。
- 海豚可写的地方只有：家目录的 `data/`、`memory/`、`MEMORY.md`，以及 `data/projects.md` 登记过的项目的 `.dolphin/`（要先有内容为 `*` 的 `.dolphin/.gitignore`）。`SOUL.md`、`skills/`、`.claude/`、`.codex/`、`.agents/` 由 Dolphin 仓库安装，海豚自己不改；守卫会拒绝。
- 海豚自己不跑会改动仓库的 git 或 gh 命令（提交、推送、合并、关 PR 等）；落地由 worker 在船长的话之后执行。读命令（`gh pr view`、`gh pr checks`、`git log`）可以用来核实。
- 船长当场批准的例外：船长的消息里有一行以"海豚亲手"开头时，守卫在这一轮放行被拦下的操作；这一轮结束即失效。只做船长那句话点名的那个操作。
- 船长不在电脑前时，事情等船长回来；不把消息推到 Orca 之外。
