# Working on the Dolphin repo

This repo is Dolphin itself: its rules, procedures and guard, installed into a platform by an adapter.
Read VISION.md first; every change must align with it, and its closing "aligns / should be resisted" pair is the acceptance test.

## Rules

- VISION.md changes need the captain's explicit approval of that exact sentence.
- Every change gets an explicit VISION check before it is committed, reported to the captain: the VISION lines it serves, any line it strains or could be read against, and the verdict. A conflict is never made silently: quote the exact VISION line, say how the change goes against it, and stop for the captain's decision.
- Never put the captain's private data in this repo: no real preferences, grants, project registry, briefs, names, emails or secrets. Examples use invented or already public content. `/data/` is gitignored and the tests check it.
- `core/` and `scripts/` stay platform-neutral: no platform commands there. Platform specifics live in `adapters/<platform>/`.
- Captain-facing text (SOUL, skills, README) is Simplified Chinese; code, tests, commits and briefs are English.
- Anything that must always happen is enforced by the guard and covered by a behavior test, not left to an agent remembering a rule.
- Keep SOUL and skills short: every installed line costs context on every turn. Add a rule only where its absence would make Dolphin act wrongly.
- No agent co-author trailers on commits.

## Coding principles

- TDD: write failing tests first, then code.
- YAGNI: build only what is asked.
- KISS: simplest direct code; plain if-else over patterns.
- Naming is design: if no precise name fits, the thing should not exist.
- Fail fast: raise errors immediately; no silent failures.
- Test behavior, not implementation: public entry points, observable output, normal/edge/error cases.
- Prove with command output: every claim cites the command and its result.
- High cohesion, low coupling; one function, one job.

## Verify

- `tests/run.sh` must pass.
- After a change that touches what gets installed: `adapters/orca/install.sh --home <scratch bot home>` then `--check`.

## Workflow

Every change reaches `main` through a pull request; nothing is committed or pushed to `main` directly.

1. Branch from the latest `origin/main`, one branch per change, named for the change.
2. TDD, then Verify (above); fix until it passes.
3. Write the VISION check (see Rules).
4. Push the branch and open a PR into `main`. The description holds: what and why, the VISION check, and each verify command with its output.
5. Merge only on the captain's word for that PR, with squash; then delete the branch, update the local `main`, and reinstall into the bot home if installed files changed (`--check` must report in sync).
