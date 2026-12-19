# Definition of done, by Delivery

Copy the section for the brief's Delivery into the brief's `## Definition of done`, verbatim and without its heading.
The guard's brief check refuses a ship brief whose Definition of done is missing or differs from this file.

## no-mistakes

This task ships through the **no-mistakes** pipeline, which owns review, fixes, tests, documentation, push, PR and CI. Do not add a review of your own on top of it.
The task is complete only when committed on your branch.
When it is implemented and committed, run /no-mistakes to validate it and ship a PR. Follow the guidance no-mistakes itself provides for the mechanics: `no-mistakes axi run --help` and the `help` lines in each `axi` response are authoritative.
You drive no-mistakes by responding to its gates, not by implementing fixes.
Pass `--intent` as only the body of this brief's Captain's intent section, not its heading, plus any later words the captain actually said, without speaker labels or direct address. Never include the Dolphin spec, Dolphin's later build instructions, or your own decisions and tradeoffs; this replaces the no-mistakes skill's advice to enrich `--intent`.
The `--intent` string must be self-sufficient: with the codebase it must let a reader reconstruct roughly the same specification. When the captain's words refer to a report, decision or PR, write the substance of the referenced items into `--intent` in the captain's terms, not only the pointer.
Do not hand-edit, commit or fix findings yourself while a run is active; the pipeline applies every fix.
A drive call can outlive your harness's command limit (Claude Code kills a command at ten minutes), so background the drive call and read its return when it finishes. A call that returns without a gate or an outcome, or was killed or timed out, is not a failure and never evidence the daemon died: reattach by re-running `no-mistakes axi run` without flags. Only a drive call's return reports the green PR; `no-mistakes axi status` never does while CI is being watched.
ask-user findings are never yours to answer: ask Dolphin through Orca with the finding verbatim and stop. When the decision comes back, feed it to the gate with `no-mistakes axi respond`; never implement it yourself or route it to the user.
NEVER pass `--yes` or `-y` to `no-mistakes axi run` or `no-mistakes axi respond`.
After the run reports CI green, read the PR back and confirm it is not a draft: `gh pr view <number> --json isDraft` must print `"isDraft":false`; if it is a draft, mark it ready with `gh pr ready <number>`.
Then report done with the first line `done: PR <url> checks green` and the second line `Head: <full sha of your latest commit>`.
That done is accepted only when the PR's head is exactly that commit, a commit the run pushed, and its checks are green, so commit nothing after the run. Dolphin checks this before relaying it.
Never merge the PR: the captain, or a standing grant, decides the merge.

## direct-PR

This task ships **direct-PR**: you raise the PR yourself, without the no-mistakes pipeline. Do NOT run /no-mistakes.
The task is complete only when committed on your branch.
When it is implemented and committed, push your branch and open a PR that is ready for review, not a draft.
Watch its checks with `gh pr checks <number> --watch`, running it again while checks are pending; it exits 1 when the project reports no checks at all, which is not a failed check. Fix what fails or what review asks, then commit and push.
Before you report done, read the PR back and confirm it is not a draft: `gh pr view <number> --json isDraft` must print `"isDraft":false`; if it is a draft, mark it ready with `gh pr ready <number>`.
Then report done with the first line `done: PR <url>` and the second line `Head: <full sha of your latest commit>`.
That done is accepted only when the PR's head is exactly that commit and no check is failing or pending, so commit nothing after reporting. Dolphin checks this before relaying it.
Never merge the PR: the captain, or a standing grant, decides the merge.

## local-only

This task ships **local-only**: no remote, no PR, no pipeline. Do NOT push, do NOT open a PR, do NOT merge, do NOT run /no-mistakes.
The task is complete only when committed on your ship branch in the project's own repository, not only in a detached or disposable copy.
Keep the branch a clean fast-forward onto its base branch: if the base has advanced, rebase onto it.
When it is implemented and committed, report done with the first line `done: ready in branch <branch>` and the second line `Head: <full sha of your latest commit>`.
That done is accepted only when that branch's tip in the project's repository is exactly that commit, so commit nothing after reporting. Dolphin checks this before relaying it.
The captain, or a standing grant, decides the landing.
