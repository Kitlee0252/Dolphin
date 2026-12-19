"""Behavior tests for the Dolphin repo, through public entry points only.

Run: tests/run.sh   (or: python3 -I -m unittest discover -s tests)
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INSTALL = REPO / "adapters" / "orca" / "install.sh"
BRIEF_CHECK = REPO / "scripts" / "brief_check.py"

CODING_BLOCK = "Coding principles:\n- TDD: write failing tests first, then code.\n"

GOOD_SHIP = """# Fix the checkout button

Item: #12

## Captain's intent

2026-12-19 船长："结账按钮点了没反应，修一下"

## Dolphin spec

Kind: ship
Project: example-site
Goal: The checkout button opens the payment page again.
Deliverable: A PR with the fix and a regression test.
Done means: The e2e test for checkout passes on the PR head.
Delivery: direct-PR
Autonomy: Choose the fix; ask before touching payment provider settings.
Boundaries: No merge, no production data, no real payments.

Coding principles:
- TDD: write failing tests first, then code.

## Report

- Report with evidence.
"""


def run(args, stdin=None, env=None):
    return subprocess.run(args, input=stdin, capture_output=True, text=True, env=env)


def brief_check(text, *extra):
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as handle:
        handle.write(text)
        path = handle.name
    try:
        return run(["python3", "-I", str(BRIEF_CHECK), path, *extra])
    finally:
        os.unlink(path)


class BriefCheckTest(unittest.TestCase):
    def test_complete_ship_brief_passes(self):
        result = brief_check(GOOD_SHIP, "--item", "12")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("brief ok", result.stdout)

    def test_template_itself_fails(self):
        template = (REPO / "core/skills/dolphin-dispatch/brief-template.md").read_text(encoding="utf-8")
        result = brief_check(template)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Item", result.stdout)

    def test_missing_captain_intent_fails(self):
        text = GOOD_SHIP.replace("2026-12-19 船长：\"结账按钮点了没反应，修一下\"", "")
        result = brief_check(text)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Captain's intent", result.stdout)

    def test_scout_cannot_deliver_a_pr(self):
        text = GOOD_SHIP.replace("Kind: ship", "Kind: scout")
        result = brief_check(text)
        self.assertEqual(result.returncode, 1)
        self.assertIn("not allowed for Kind 'scout'", result.stdout)

    def test_item_mismatch_fails(self):
        result = brief_check(GOOD_SHIP, "--item", "13")
        self.assertEqual(result.returncode, 1)
        self.assertIn("item #12", result.stdout)

    def test_code_ship_must_carry_coding_block(self):
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as handle:
            handle.write("Coding principles:\n- KISS: simplest direct code.\n")
            block = handle.name
        try:
            result = brief_check(GOOD_SHIP, "--coding-block", block)
        finally:
            os.unlink(block)
        self.assertEqual(result.returncode, 1)
        self.assertIn("coding principles", result.stdout)

    def test_missing_spec_field_fails(self):
        text = GOOD_SHIP.replace("Boundaries: No merge, no production data, no real payments.\n", "")
        result = brief_check(text)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Boundaries", result.stdout)


class InstalledHomeCase(unittest.TestCase):
    """A fresh fake Orca bot home with Dolphin installed into it."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = (self.tmp / "bot").resolve()
        self.home.mkdir()
        (self.home / "bot.json").write_text('{"name": "test"}\n', encoding="utf-8")
        (self.home / "AGENTS.md").write_text("orca owned\n", encoding="utf-8")
        (self.home / ".claude").mkdir()
        self.install()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def install(self, *extra):
        result = run(["bash", str(INSTALL), "--home", str(self.home), *extra])
        return result

    def guard(self, mode, event):
        return run(["python3", "-I", str(self.home / ".claude/hooks/guard.py"), mode],
                   stdin=json.dumps(event, ensure_ascii=False))

    def decision(self, tool, tool_input):
        result = self.guard("pre-tool", {"tool_name": tool, "tool_input": tool_input, "cwd": str(self.home)})
        self.assertEqual(result.returncode, 0, result.stderr)
        if not result.stdout.strip():
            return "allow", ""
        output = json.loads(result.stdout)["hookSpecificOutput"]
        return output["permissionDecision"], output["permissionDecisionReason"]


class InstallTest(InstalledHomeCase):
    def test_install_renders_soul_skills_hooks_and_data(self):
        soul = (self.home / "SOUL.md").read_text(encoding="utf-8")
        self.assertTrue(soul.startswith("海豚（Dolphin）是船长的大副"))
        self.assertIn("## 在 Orca 上", soul)
        for name in ["dolphin-dispatch", "dolphin-supervise", "dolphin-verify", "dolphin-decide",
                     "dolphin-commitments", "dolphin-records", "dolphin-self-change"]:
            self.assertTrue((self.home / "skills" / name / "SKILL.md").is_file(), name)
        settings = json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8"))
        command = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        self.assertIn(str(self.home / ".claude/hooks/guard.py"), command)
        for name in ["captain.md", "grants.md", "projects.md", "coding-principles.md"]:
            self.assertTrue((self.home / "data" / name).is_file(), name)
        self.assertTrue((self.home / "data/briefs").is_dir())
        self.assertEqual((self.home / "AGENTS.md").read_text(encoding="utf-8"), "orca owned\n")

    def test_check_reports_sync_then_drift(self):
        self.assertEqual(self.install("--check").returncode, 0)
        (self.home / "SOUL.md").write_text("edited by hand\n", encoding="utf-8")
        result = self.install("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("drift: SOUL.md", result.stdout)

    def test_reinstall_never_overwrites_private_data(self):
        (self.home / "data/captain.md").write_text("船长的私人偏好\n", encoding="utf-8")
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual((self.home / "data/captain.md").read_text(encoding="utf-8"), "船长的私人偏好\n")

    def test_reinstall_removes_stale_dolphin_skill_only(self):
        (self.home / "skills/dolphin-old").mkdir()
        (self.home / "skills/dolphin-old/SKILL.md").write_text("old\n", encoding="utf-8")
        (self.home / "skills/other-skill").mkdir()
        self.assertEqual(self.install("--check").returncode, 1)
        self.assertEqual(self.install().returncode, 0)
        self.assertFalse((self.home / "skills/dolphin-old").exists())
        self.assertTrue((self.home / "skills/other-skill").exists())

    def test_refuses_foreign_claude_settings(self):
        other = self.tmp / "other"
        (other / ".claude").mkdir(parents=True)
        (other / "bot.json").write_text("{}\n", encoding="utf-8")
        (other / ".claude/settings.json").write_text("{}\n", encoding="utf-8")
        result = run(["bash", str(INSTALL), "--home", str(other)])
        self.assertEqual(result.returncode, 1)
        self.assertIn("not installed by Dolphin", result.stderr)

    def test_refuses_a_folder_that_is_not_a_bot_home(self):
        result = run(["bash", str(INSTALL), "--home", str(self.tmp)])
        self.assertEqual(result.returncode, 1)
        self.assertIn("not an Orca bot home", result.stderr)


class GuardTest(InstalledHomeCase):
    def write_brief(self, text, name="12-fix.md"):
        path = self.home / "data/briefs" / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_writes_inside_data_and_memory_are_allowed(self):
        self.assertEqual(self.decision("Write", {"file_path": str(self.home / "data/notes.md")})[0], "allow")
        self.assertEqual(self.decision("Edit", {"file_path": str(self.home / "MEMORY.md")})[0], "allow")
        self.assertEqual(self.decision("Write", {"file_path": "memory/topic.md"})[0], "allow")

    def test_project_edits_are_denied(self):
        decision, reason = self.decision("Edit", {"file_path": "/tmp/some-project/src/app.ts"})
        self.assertEqual(decision, "deny")
        self.assertIn("派 worker", reason)

    def test_self_edits_are_denied(self):
        for target in ["SOUL.md", "skills/dolphin-dispatch/SKILL.md", ".claude/settings.json"]:
            self.assertEqual(self.decision("Write", {"file_path": str(self.home / target)})[0], "deny", target)

    def test_path_escape_is_denied(self):
        decision, _ = self.decision("Write", {"file_path": str(self.home / "data/../SOUL.md")})
        self.assertEqual(decision, "deny")

    def test_mutating_git_and_gh_are_denied_reads_allowed(self):
        for command in ["git commit -m x", "cd /tmp/p && git push", "gh pr merge 5 --squash",
                        "pnpm install", "git -C /tmp/p reset --hard", "FOO=1 npx wrangler deploy"]:
            self.assertEqual(self.decision("Bash", {"command": command})[0], "deny", command)
        for command in ["git log --oneline", "gh pr view 5 --json state", "gh pr checks 5",
                        "orca bot item comment 3 --text '已派 worker 去 git commit 和 gh pr merge'"]:
            self.assertEqual(self.decision("Bash", {"command": command})[0], "allow", command)

    def test_dispatch_requires_item_and_checked_brief_file(self):
        brief = self.write_brief(GOOD_SHIP)
        good = "orca orchestration worker-start --spec-file %s --item 12 --agent claude --worktree new-child --repo x" % brief
        self.assertEqual(self.decision("Bash", {"command": good})[0], "allow")
        no_item = "orca orchestration worker-start --spec-file %s --agent claude" % brief
        decision, reason = self.decision("Bash", {"command": no_item})
        self.assertEqual(decision, "deny")
        self.assertIn("--item", reason)
        inline = "orca orchestration worker-start --spec 'do it' --item 12 --agent claude"
        self.assertEqual(self.decision("Bash", {"command": inline})[0], "deny")
        bad = self.write_brief(GOOD_SHIP.replace("Kind: ship", "Kind: scout"), "12-bad.md")
        decision, reason = self.decision("Bash", {"command": "orca orchestration worker-start --spec-file %s --item 12 --agent claude" % bad})
        self.assertEqual(decision, "deny")
        self.assertIn("scout", reason)

    def test_dispatch_enforces_captain_coding_block(self):
        (self.home / "data/coding-principles.md").write_text("Coding principles:\n- KISS: simplest direct code.\n", encoding="utf-8")
        brief = self.write_brief(GOOD_SHIP)
        decision, reason = self.decision("Bash", {"command": "orca orchestration worker-start --spec-file %s --item 12 --agent claude" % brief})
        self.assertEqual(decision, "deny")
        self.assertIn("coding principles", reason)
        (self.home / "data/coding-principles.md").write_text(CODING_BLOCK, encoding="utf-8")
        decision, _ = self.decision("Bash", {"command": "orca orchestration worker-start --spec-file %s --item 12 --agent claude" % brief})
        self.assertEqual(decision, "allow")

    def test_retry_of_existing_task_is_allowed(self):
        command = "orca orchestration worker-start --task task_1 --retry-of dispatch_1 --agent claude"
        self.assertEqual(self.decision("Bash", {"command": command})[0], "allow")

    def test_once_wait_must_belong_to_an_item(self):
        command = "orca automations create --name w --bot 海豚 --once --by 2026-12-20T09:00:00+08:00 --prompt x"
        self.assertEqual(self.decision("Bash", {"command": command})[0], "deny")
        self.assertEqual(self.decision("Bash", {"command": command + " --item 4"})[0], "allow")

    def test_guard_state_cannot_be_touched_from_bash(self):
        command = "touch %s" % (self.home / ".claude/state/allow-turn")
        self.assertEqual(self.decision("Bash", {"command": command})[0], "deny")

    def test_captain_exception_lasts_one_turn(self):
        target = {"file_path": "/tmp/some-project/notes.txt"}
        self.assertEqual(self.decision("Write", target)[0], "deny")
        self.guard("prompt", {"prompt": "海豚亲手：把 /tmp/some-project/notes.txt 第一行改成 hello"})
        self.assertEqual(self.decision("Write", target)[0], "allow")
        self.assertEqual(self.decision("Bash", {"command": "git commit -m x"})[0], "allow")
        self.assertEqual(self.decision("Write", {"file_path": str(self.home / ".claude/settings.json")})[0], "deny")
        self.guard("stop", {})
        self.assertEqual(self.decision("Write", target)[0], "deny")

    def test_exception_not_armed_by_other_prompts(self):
        self.guard("prompt", {"prompt": "海豚亲手：改一下"})
        self.guard("prompt", {"prompt": "worker 回报：完成了，请看 PR"})
        self.assertEqual(self.decision("Write", {"file_path": "/tmp/x.txt"})[0], "deny")
        self.guard("prompt", {"prompt": "船长说可以让海豚亲手做"})
        self.assertEqual(self.decision("Write", {"file_path": "/tmp/x.txt"})[0], "deny")

    def test_unreadable_hook_input_fails_closed(self):
        result = run(["python3", "-I", str(self.home / ".claude/hooks/guard.py"), "pre-tool"], stdin="not json")
        self.assertIn('"deny"', result.stdout)


class RepoHygieneTest(unittest.TestCase):
    def test_private_data_never_tracked(self):
        ignore = (REPO / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("/data/", ignore)
        tracked = run(["git", "-C", str(REPO), "ls-files"]).stdout.splitlines()
        self.assertFalse([path for path in tracked if path.startswith("data/")], tracked)

    def test_skeleton_holds_no_private_content(self):
        for path in (REPO / "core/data-skeleton").iterdir():
            text = path.read_text(encoding="utf-8")
            for line in text.splitlines():
                stripped = line.strip()
                if stripped and not stripped.startswith(("#", "<!--")) and "-->" not in stripped and not line.startswith("     "):
                    self.fail("%s has content outside headings and comments: %s" % (path.name, line))


if __name__ == "__main__":
    unittest.main()
