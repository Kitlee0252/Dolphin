# Dolphin（海豚）

船长的大副：默认指挥入口和唯一汇报出口。海豚把船长说一次的意图，变成被分派、被监督、带证据的工作，自己从不动手干活。

北极星是 [VISION.md](VISION.md)；这个仓库的一切都从它推出来。

## 这个仓库是什么

一个与平台无关、可整体迁移的项目：海豚的规则、流程和机制都在这里，以船长能读能改的文字写成，再安装到当前平台。

| 位置 | 内容 | 与平台的关系 |
| --- | --- | --- |
| `VISION.md` | 北极星：接受什么、抵制什么 | 无关 |
| `core/SOUL.md` | 海豚的操作约定：依据、三类决定、关口、生命周期、硬规则 | 无关 |
| `core/skills/dolphin-*/` | 按需加载的流程：派工（含各交付方式的完成定义）、监督、验收、决定、守约、记录、收舱整理、改进自己 | 无关 |
| `core/data-skeleton/` | 私人资料的格式骨架（不含任何私人内容） | 无关 |
| `scripts/brief_check.py` | 任务书检查：一份任务书是不是完整的约定 | 无关 |
| `scripts/done_check.py` | 完成核对：worker 说的 PR、提交、落地是否属实（只读 git 和 gh） | 无关 |
| `scripts/stow_budget.py` | 启动记忆预算：报告估算用量；判断今天要不要收舱 | 无关 |
| `adapters/orca/` | Orca 适配层：原语对照、守卫钩子、安装脚本 | Orca 专用 |
| `tests/` | 行为测试 | — |

船长的私人资料从不进入任何仓库的版本历史：通用的偏好、授权、红线、项目登记和任务书在海豚自己的家里（Orca 上是 `~/.orca/bots/<海豚>/data/`）；只关于某个项目的资料在那个项目目录的 `.dolphin/` 里，由其中只有一行 `*` 的 `.gitignore` 挡在版本历史之外，海豚的家里只留索引。

## 安装到 Orca

```sh
adapters/orca/install.sh                 # 默认装进 ~/.orca/bots/bot
adapters/orca/install.sh --home <目录>    # 指定 bot 家目录
adapters/orca/install.sh --check          # 只检查家目录是否和仓库一致
```

安装是单向的：仓库 → 家目录。

- 覆盖：`SOUL.md`、`skills/dolphin-*/`、`.claude/hooks/`、`.claude/settings.json`、`.codex/hooks.json`、`.codex/config.toml`、`.agents/hooks.json`。
- 只在缺失时创建，从不覆盖：`data/`（包括启动记忆预算 `data/startup-memory-budget`，默认 7500）。
- 从不碰：Orca 自己的 `AGENTS.md`、`CLAUDE.md`、`bot.json`、`.agents/skills`，以及 `MEMORY.md`、`memory/`、`.claude/settings.local.json`。

安装的设置只作用于海豚自己的会话：关掉 Claude Code 自动记忆（只留 Orca 的 `MEMORY.md`）、内置技能，以及 `Agent`、`AskUserQuestion`、`ScheduleWakeup`、`ReportFindings`、`ListAgents` 这几个工具。

只属于你个人的开关写在家目录的 `.claude/settings.local.json`，重装不覆盖，`--check` 也不当漂移。例如让自己的技能只能用 `/名字` 调用、断开用不到的 MCP 服务器和 claude.ai 连接器（删掉对应那一项即恢复，新开对话生效）：

```json
{
  "skillOverrides": { "my-skill": "user-invocable-only" },
  "deniedMcpServers": [{ "serverName": "example-server" }]
}
```

装完后在海豚的 Home Chat 里开新对话，它才会重新读 SOUL.md。

bot 的显示名在 Orca 界面里改；从不改家目录的文件夹名，否则 Orca 和钩子都找不到它。

第一次安装后，建一条每天的收舱定时任务（只在需要时才真正运行）：

```sh
H=~/.orca/bots/bot
orca automations create --name 'Dolphin stow' --bot <海豚的名字> --trigger daily --time 09:00 \
  --runs-in new --agent claude --results-to none \
  --precheck "python3 -I $H/.claude/hooks/stow_budget.py due --data $H/data" \
  --prompt '定时检查报告 stow due：按 dolphin-stow 做一次完整整理，回执写在新建的整理事项上。'
```

再建一条每 10 分钟的 worker 看守定时任务（不用模型，在协调 worker 的对话里建；只在 worker 静默停下、消息未读或检查本身失败时叫醒海豚）：

```sh
H=~/.orca/bots/bot
orca automations create --name 'Dolphin worker watch' --bot <海豚的名字> --trigger '*/10 * * * *' \
  --runs-in chat --results-to chat \
  --precheck "python3 -I $H/.claude/hooks/worker_watch.py due" \
  --prompt '定时检查报告 worker watch due：运行 python3 -I .claude/hooks/worker_watch.py report 看清详情，再按 dolphin-supervise 处理；查看后如果没有需要处理的事项，只回复 NO_REPLY。'
```

## 让 bot 跑在 Codex 上

同一次安装就够：`.codex/hooks.json` 运行的就是装在 `.claude/hooks/` 里的那几个脚本。装完要做一次信任，否则 Codex **不出声地跳过钩子**，这时既没有守卫，也没有常备文件：

1. 在 bot 家目录里运行 `codex`，选择信任这个文件夹（项目级的钩子和设置只在受信任的文件夹里生效）。
2. 输入 `/hooks`，把列出的每一条钩子都设为信任。
3. 确认：`/hooks` 里 `SessionStart`、`PreToolUse`、`UserPromptSubmit`、`Stop` 下的钩子都显示为已信任；之后开一个新对话，问它常备文件里写了什么，不用读文件就应答得上。

信任跟着钩子定义走：安装脚本提示钩子是新的或改过的，就重做第 2、3 步。

和 Claude Code 上不一样的地方：

- 改文件用 `apply_patch`，守卫逐个判断 patch 里增、改、删、移到的每个路径，有一个不许就整个拒绝。从 shell 里运行 `apply_patch` 一律拒绝。
- Claude Code 上关掉的东西，这里由 `.codex/config.toml` 关掉对应的：记忆、子 agent、内置技能、对话内提问。
- 一轮因断线或服务器错误中断时，Codex 没有可接的钩子，**要等人来续**。
- 往一个已经开着的交互式 shell 里继续打字，Codex 不过钩子，守卫看不到。

上面两条定时任务里，第一条的 `--agent claude` 换成 `--agent codex`；第二条在对话里运行，不带 `--agent`，照抄即可。

## 让 bot 跑在 Antigravity（agy）上

同一次安装就够：`.agents/hooks.json` 运行的就是装在 `.claude/hooks/` 里的那几个脚本，不需要手动信任钩子，新开对话即生效。

和 Claude Code 上不一样的地方：

- 改文件用 `write_file` / `edit_file`，跑命令用 `run_command`（发给后台任务的 `manage_task` `send_input` 也由守卫检查），规则和保护范围相同，并保护 `.agents/`。
- Antigravity CLI 没有工作区级的 `settings.json` 来隐藏工具或关掉内置技能；和海豚职责冲突的内置工具（`invoke_subagent`、`define_subagent`、`manage_subagents`、`send_message`、`run_workflow`、`swarm`、`ask_question`、`schedule`）由 `PreToolUse` 守卫直接拒绝。
- `SessionStart` 在新开对话时把 4 个常备文件放进上下文；压缩对话后 Antigravity 不重跑 `SessionStart`，海豚按 `SOUL.md` 约定在缺文件时现读。
- 一轮因断线或服务器错误中断时，Antigravity 没有 `StopFailure` 异步续接钩子，**要等人来续**。

上面两条定时任务里，第一条的 `--agent claude` 换成 `--agent antigravity`；第二条在对话里运行，不带 `--agent`，照抄即可。

## 机制强制的部分

新开、清空和压缩后的对话里，`data/captain.md`、`data/grants.md`、`data/learnings.md`、`data/projects.md` 由 `adapters/orca/hooks/restore_standing.py` 放进上下文（续上旧对话时历史里已有，不再放）；读不到会明说，单个文件超出钩子的 10,000 字符上限时只放开头并明说要读全文。

必须每次都发生的事不靠海豚记得，由 `adapters/orca/hooks/guard.py` 在海豚自己的会话里强制：

- 海豚只能写自己家目录的 `data/`、`memory/`、`MEMORY.md`，以及已登记项目的 `.dolphin/`（先要有只含 `*` 的 `.dolphin/.gitignore`）；项目文件、`SOUL.md`、`skills/`、`.claude/`、`.codex/`、`.agents/` 一律拒绝。
- 海豚不亲手跑会改动仓库或线上的命令（git 提交推送合并、gh 改动、包管理、部署）；读命令照常。
- 派 worker 必须挂事项、用任务书文件，任务书要通过 `brief_check`；ship 代码任务书必须原样带上船长的编码原则，以及与交付方式对应的完成定义（`definition-of-done.md` 的那一节）。
- ship 事项关闭（`orca bot item done`）前，任务书里的 `Landed:` 行要通过 `done_check landed`；ship 事项不许强制关闭。改动海豚自己的（任务书写 `Project: Dolphin`），还要先在 `data/self-change-ledger.md` 的"已改"里记上这个事项号。
- 任何事项关闭前，它的 worker 新建的工作区都要已经删掉（`orca worktree rm`，窗口随之关闭）；读不到 worker 记录按失败处理。强制删除工作区（`--force`）要船长的话。
- 海豚可以运行装在 `.claude/hooks/` 里的核对脚本（brief_check、done_check、stow_budget、worker_watch），也可以查看守卫和设置文件（包括 `.codex/` 和 `.agents/` 里的）、在 orca 的文字参数里提到它们的路径，但不能改它们或守卫的任何文件。这一条只拦明显的误操作，不防刻意绕过。
- 一次性等待必须挂在事项上。
- 船长当场的例外：船长消息里有一行以"海豚亲手"开头，这一轮放行；一轮结束即失效，守卫自己的文件始终不放行。

守卫是兜底，不是全部：Bash 命令无法被穷举，判断仍然靠 SOUL 和技能。

中断后自动续上：Orca 自己会在额度恢复时续上额度用完的 chat（设置"额度用完后自动继续"，默认开），也会自动续额度用完的 worker、出错的 worker 续一次；但 chat 的一轮因断线或服务器错误失败时，Orca 等人来续。这一块由 `adapters/orca/hooks/resume_after_error.py`（Claude Code 的 StopFailure 钩子，照 FirstMate 的做法）补上：把海豚叫醒、从断点继续；连续出错时每 5 分钟最多叫醒一次，但从不丢掉；额度用完交给 Orca，登录、计费、请求错误这类要人处理的不续。Codex 和 Antigravity 上没有这个钩子，断线或服务器错误中断的那一轮等人来续。Orca 上报的 worker 停下由 dolphin-supervise 技能处理。

## 改动海豚

1. 在这个仓库里改（规则、技能、守卫、测试），`tests/run.sh` 全部通过。
2. 运行 `adapters/orca/install.sh`，再 `--check` 确认一致。
3. VISION.md 的改动需要船长对那一句话的批准。

## 迁移到别的平台

`core/`、`scripts/` 和 `VISION.md` 不用改。新建 `adapters/<平台>/`：

1. 一张原语对照表（事项、决定卡片、派工、回报、等待、记忆、连接器分别用什么），追加在 SOUL 后面。
2. 把守卫的规则接到那个平台的钩子或权限机制上。
3. 一个安装脚本，规则同上：单向、覆盖受管文件、从不覆盖 `data/`。
4. 把旧平台家目录里的 `data/` 整体搬过去。
