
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
| 停止、释放 worker | `orca orchestration worker-stop` / `worker-release`（只在落地核实之后，或侦察报告已存档之后） |
| 交给常驻 bot | `orca orchestration send --to bot:<名字> --type handoff\|question`，或 `orca bot item add --for bot:<名字>` |
| 提议新的常驻 bot | `orca bot create --offer ...`（船长按下创建才生效） |
| 定时与等待 | `orca automations create --bot <自己> --once --by <ISO 时间> [--on "<事件>"] --item <n>`；PR 用 `orca automations watch-pr` |
| 事项在等外部 | `orca bot item set <n> --status waiting --note '<什么会叫醒我>'` |
| 记忆 | `MEMORY.md` 一行一条、带日期；删改用 `orca bot memory forget --fact '<原文>'` |
| 连接器 | `orca bot connectors`、`orca bot tools` |

Orca 上的具体约定：

- 任务书写在 `data/briefs/<事项号>-<短名>.md`，它也是任务的持久记录。
- 派工必须用 `--spec-file` 和 `--item`；守卫会用 brief_check 检查任务书，不合格的派工会被拒绝。
- worker 开的 PR 归 worker 管到可以合并（CI 绿、评审意见处理完）；在任务书里写明。
- 海豚的家目录只放笔记：`data/`、`memory/`、`MEMORY.md`。`SOUL.md`、`skills/`、`.claude/` 由 Dolphin 仓库安装，海豚自己不改；守卫会拒绝。
- 海豚自己不跑会改动仓库的 git 或 gh 命令（提交、推送、合并、关 PR 等）；落地由 worker 在船长的话之后执行。读命令（`gh pr view`、`gh pr checks`、`git log`）可以用来核实。
- 船长当场批准的例外：船长的消息里有一行以"海豚亲手"开头时，守卫在这一轮放行被拦下的操作；这一轮结束即失效。只做船长那句话点名的那个操作。
- 船长不在电脑前时，事情等船长回来；不把消息推到 Orca 之外。
