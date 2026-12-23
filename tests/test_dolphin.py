"""Behavior tests for the Dolphin repo, through public entry points only.

Run: tests/run.sh   (or: python3 -I -m unittest discover -s tests)
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INSTALL = REPO / "adapters" / "orca" / "install.sh"
BRIEF_CHECK = REPO / "scripts" / "brief_check.py"
DONE_CHECK = REPO / "scripts" / "done_check.py"
STOW_BUDGET = REPO / "scripts" / "stow_budget.py"
WORKER_WATCH = REPO / "adapters" / "orca" / "hooks" / "worker_watch.py"
DOD_FILE = REPO / "core" / "skills" / "dolphin-dispatch" / "definition-of-done.md"
PID_KILL_RULE = "Stop only processes you started, by PID; never run pkill or killall."

CODING_BLOCK = "Coding principles:\n- TDD: write failing tests first, then code.\n"


def dod(delivery):
    """The Definition of done section for one Delivery, as the brief must carry it."""
    text = DOD_FILE.read_text(encoding="utf-8")
    body = text.split("\n## %s\n" % delivery, 1)[1]
    return body.split("\n## ", 1)[0].strip()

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

Stop only processes you started, by PID; never run pkill or killall.

Coding principles:
- TDD: write failing tests first, then code.

## Definition of done

@DOD@

## Report

- Report with evidence.
""".replace("@DOD@", dod("direct-PR"))

SHA = "3f2c9a1b7e4d5c6a8b9f0e1d2c3b4a5f6e7d8c9b"


def run(args, stdin=None, env=None, cwd=None):
    return subprocess.run(args, input=stdin, capture_output=True, text=True, env=env, cwd=cwd)


def write_file(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class StubGh:
    """A fake `gh` first on PATH that prints a canned `gh pr view --json` answer."""

    def __init__(self, root):
        self.bin = root / "stub-bin"
        self.bin.mkdir()
        script = self.bin / "gh"
        script.write_text('#!/bin/sh\necho "$@" >> "%s/calls"\ncat "%s/answer"\nexit "$(cat "%s/exit")"\n'
                          % (self.bin, self.bin, self.bin), encoding="utf-8")
        script.chmod(0o755)
        self.answer({})

    def answer(self, payload, code=0):
        (self.bin / "answer").write_text(json.dumps(payload), encoding="utf-8")
        (self.bin / "exit").write_text(str(code), encoding="utf-8")

    def env(self):
        env = dict(os.environ)
        env["PATH"] = "%s:%s" % (self.bin, env.get("PATH", ""))
        return env


class StubOrca:
    """A fake `orca` first on PATH answering the reads the guard makes about an item's workers.

    Every item has no workers until with_worker() gives it one; any other call fails like a
    broken runtime, so a guard that reads something unexpected cannot pass by accident.
    """

    def __init__(self, root):
        self.bin = root / "orca-bin"
        self.bin.mkdir()
        script = self.bin / "orca"
        script.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "answers = json.load(open(%r))\n"
            "key = ' '.join(sys.argv[1:])\n"
            "if key not in answers:\n"
            "    print(json.dumps({'ok': False, 'error': {'code': 'runtime_unavailable'}}))\n"
            "    sys.exit(1)\n"
            "payload, code = answers[key]\n"
            "print(json.dumps(payload))\n"
            "sys.exit(code)\n" % str(self.bin / "answers.json"), encoding="utf-8")
        script.chmod(0o755)
        self.answers = {}
        for item in ["12", "13", "99"]:
            self.item(item, [])

    def save(self):
        (self.bin / "answers.json").write_text(json.dumps(self.answers), encoding="utf-8")

    def item(self, item, dispatches):
        links = [{"kind": "dispatch", "ref": ref} for ref in dispatches]
        self.answers["bot item show %s --json" % item] = [{"ok": True, "result": {"item": {"links": links}}}, 0]
        self.save()

    def with_worker(self, item, dispatch, worktree, exists=True):
        """The item gets a worker that created its own worktree, still there or already removed."""
        effects = [{"kind": "worktree", "action": "created_child", "id": worktree},
                   {"kind": "terminal", "action": "created", "id": "term_1"}]
        self.answers["orchestration worker-show --dispatch %s --json --full" % dispatch] = [
            {"ok": True, "result": {"worker": {"effects": effects}}}, 0]
        self.worktree(worktree, exists)
        shown = self.answers["bot item show %s --json" % item][0]["result"]["item"]["links"]
        self.item(item, [link["ref"] for link in shown] + [dispatch])

    def worktree(self, worktree, exists):
        key = "worktree show --worktree id:%s --json" % worktree
        if exists:
            self.answers[key] = [{"ok": True, "result": {"worktree": {"id": worktree}}}, 0]
        else:
            self.answers[key] = [{"ok": False, "error": {"code": "selector_not_found"}}, 1]
        self.save()

    def env(self, base=None):
        env = dict(base or os.environ)
        env["PATH"] = "%s:%s" % (self.bin, env.get("PATH", ""))
        return env


def pr(state="OPEN", draft=False, head=SHA, checks=None):
    if checks is None:
        checks = [{"__typename": "CheckRun", "name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS"}]
    return {"url": "https://github.com/example/site/pull/7", "state": state, "isDraft": draft,
            "headRefOid": head, "statusCheckRollup": checks}


def git(repo, *args):
    result = run(["git", "-C", str(repo), *args])
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def make_repo(root):
    """A repo with main at one commit and a feature branch one commit ahead."""
    repo = root / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "base")
    git(repo, "checkout", "-q", "-b", "feature")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "work")
    git(repo, "checkout", "-q", "main")
    return repo, git(repo, "rev-parse", "main"), git(repo, "rev-parse", "feature")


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

    def test_ship_brief_must_carry_the_definition_of_done_for_its_delivery(self):
        self.assertEqual(brief_check(GOOD_SHIP, "--dod-file", str(DOD_FILE)).returncode, 0)
        wrong = GOOD_SHIP.replace(dod("direct-PR"), dod("local-only"))
        result = brief_check(wrong, "--dod-file", str(DOD_FILE))
        self.assertEqual(result.returncode, 1)
        self.assertIn("Definition of done", result.stdout)
        self.assertIn("direct-PR", result.stdout)
        missing = GOOD_SHIP.replace("## Definition of done\n\n" + dod("direct-PR") + "\n\n", "")
        result = brief_check(missing, "--dod-file", str(DOD_FILE))
        self.assertEqual(result.returncode, 1)
        self.assertIn("Definition of done", result.stdout)

    def test_scout_brief_needs_no_definition_of_done(self):
        text = GOOD_SHIP.replace("Kind: ship", "Kind: scout").replace("Delivery: direct-PR", "Delivery: report-only")
        text = text.replace("## Definition of done\n\n" + dod("direct-PR") + "\n\n", "")
        self.assertEqual(brief_check(text, "--dod-file", str(DOD_FILE)).returncode, 0)

    def test_brief_template_carries_pid_kill_rule_verbatim(self):
        template = (REPO / "core/skills/dolphin-dispatch/brief-template.md").read_text(encoding="utf-8")
        self.assertIn(PID_KILL_RULE, template)

    def test_any_kind_brief_must_carry_pid_kill_rule_verbatim(self):
        without_rule = GOOD_SHIP.replace(PID_KILL_RULE, "").replace("  ", " ")
        self.assertNotIn(PID_KILL_RULE, without_rule)
        for kind, delivery in [("ship", "direct-PR"), ("scout", "report-only"), ("ops", "draft-only")]:
            base = without_rule.replace("Kind: ship", "Kind: %s" % kind).replace("Delivery: direct-PR", "Delivery: %s" % delivery)
            if kind != "ship":
                base = base.replace("## Definition of done\n\n" + dod("direct-PR") + "\n\n", "")
            result = brief_check(base)
            self.assertEqual(result.returncode, 1, kind)
            self.assertIn(PID_KILL_RULE, result.stdout, kind)
            with_rule = base.replace("Boundaries: ", "Boundaries: %s " % PID_KILL_RULE)
            result = brief_check(with_rule)
            self.assertEqual(result.returncode, 0, "%s: %s" % (kind, result.stdout))


class DoneCheckTest(unittest.TestCase):
    """A worker's done claim is checked against the live forge and repo, never taken on its word."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.gh = StubGh(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def check(self, *args):
        return run(["python3", "-I", str(DONE_CHECK), *args], env=self.gh.env())

    def test_ready_pr_with_named_head_and_green_checks_passes(self):
        self.gh.answer(pr())
        result = self.check("pr", "https://github.com/example/site/pull/7", "--head", SHA[:12])
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("ok:", result.stdout)

    def test_pr_claims_that_do_not_hold_fail(self):
        cases = {
            "draft": pr(draft=True),
            "head": pr(head="9" * 40),
            "MERGED": pr(state="MERGED"),
            "failing": pr(checks=[{"__typename": "CheckRun", "name": "e2e", "status": "COMPLETED", "conclusion": "FAILURE"}]),
            "pending": pr(checks=[{"__typename": "StatusContext", "context": "deploy", "state": "PENDING"}]),
            "no checks": pr(checks=[]),
        }
        for word, payload in cases.items():
            self.gh.answer(payload)
            result = self.check("pr", "https://github.com/example/site/pull/7", "--head", SHA)
            self.assertEqual(result.returncode, 1, word)
            self.assertIn(word, result.stdout, word)

    def test_no_checks_is_allowed_only_when_checks_are_optional(self):
        self.gh.answer(pr(checks=[]))
        result = self.check("pr", "https://github.com/example/site/pull/7", "--head", SHA, "--checks", "optional")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_unreadable_forge_fails_instead_of_passing(self):
        self.gh.answer({}, code=1)
        result = self.check("pr", "https://github.com/example/site/pull/7", "--head", SHA)
        self.assertEqual(result.returncode, 1)
        self.assertIn("gh", result.stdout)

    def test_local_branch_tip_must_be_the_named_head(self):
        repo, base, tip = make_repo(self.tmp)
        self.assertEqual(self.check("branch", str(repo), "feature", "--head", tip).returncode, 0)
        result = self.check("branch", str(repo), "feature", "--head", base)
        self.assertEqual(result.returncode, 1)
        self.assertIn("tip", result.stdout)
        self.assertEqual(self.check("branch", str(repo), "nope", "--head", tip).returncode, 1)

    def test_landed_means_merged_pr_or_commit_on_target_branch(self):
        self.gh.answer(pr(state="MERGED"))
        self.assertEqual(self.check("landed", "https://github.com/example/site/pull/7").returncode, 0)
        self.gh.answer(pr(state="CLOSED"))
        result = self.check("landed", "https://github.com/example/site/pull/7")
        self.assertEqual(result.returncode, 1)
        self.assertIn("CLOSED", result.stdout)
        repo, base, tip = make_repo(self.tmp)
        self.assertEqual(self.check("landed", "%s on main in %s" % (base, repo)).returncode, 0)
        result = self.check("landed", "%s on main in %s" % (tip, repo))
        self.assertEqual(result.returncode, 1)
        self.assertIn("not on main", result.stdout)
        self.assertEqual(self.check("landed", "shipped it").returncode, 1)


class StowBudgetTest(unittest.TestCase):
    """Startup-memory accounting for dolphin-stow: ceil(UTF-8 bytes / 3) per file."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.data = self.tmp / "data"
        write_file(self.data / "startup-memory-budget", "100\n")
        write_file(self.data / "captain.md", "a" * 30)
        write_file(self.data / "grants.md", "b" * 31)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def budget(self, mode):
        return run(["python3", "-I", str(STOW_BUDGET), mode, "--data", str(self.data)])

    def test_report_counts_startup_files_and_watches_projects(self):
        write_file(self.data / "projects.md", "c" * 3000)
        result = self.budget("report")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertIn("effective_budget_tokens=100", lines)
        self.assertIn("file=data/captain.md bytes=30 estimated_tokens=10 status=present", lines)
        self.assertIn("file=data/grants.md bytes=31 estimated_tokens=11 status=present", lines)
        self.assertIn("file=data/learnings.md bytes=0 estimated_tokens=0 status=absent", lines)
        self.assertIn("total_estimated_tokens=21", lines)
        self.assertIn("budget_status=within-budget", lines)
        self.assertIn("watched=data/projects.md bytes=3000 estimated_tokens=1000 status=present", lines)

    def test_report_flags_over_budget(self):
        write_file(self.data / "learnings.md", "学" * 100)
        self.assertIn("budget_status=over-budget", self.budget("report").stdout.splitlines())

    def test_absent_or_malformed_budget_is_an_error_not_a_default(self):
        for value in [None, "7500 tokens\n", "0\n", "7500", "75\n00\n"]:
            path = self.data / "startup-memory-budget"
            if value is None:
                path.unlink()
            else:
                path.write_text(value, encoding="utf-8")
            result = self.budget("report")
            self.assertEqual(result.returncode, 2, repr(value))
            self.assertIn("startup-memory-budget", result.stderr, repr(value))

    def test_due_wakes_once_per_growth_and_once_per_overrun(self):
        self.assertEqual(self.budget("due").returncode, 1)
        with open(self.data / "learnings.md", "a", encoding="utf-8") as handle:
            handle.write("x" * 210)
        self.assertEqual(self.budget("due").returncode, 1)
        with open(self.data / "learnings.md", "a", encoding="utf-8") as handle:
            handle.write("x" * 800)
        result = self.budget("due")
        self.assertEqual(result.returncode, 0)
        self.assertIn("learnings.md grew", result.stdout)
        self.assertIn("over-budget", result.stdout)
        self.assertEqual(self.budget("due").returncode, 1)
        (self.data / "learnings.md").write_text("", encoding="utf-8")
        self.assertEqual(self.budget("due").returncode, 1)
        write_file(self.data / "learnings.md", "x" * 600)
        result = self.budget("due")
        self.assertEqual(result.returncode, 0)
        self.assertIn("over-budget", result.stdout)

    def test_due_wakes_on_a_broken_budget_instead_of_staying_silent(self):
        (self.data / "startup-memory-budget").unlink()
        result = self.budget("due")
        self.assertEqual(result.returncode, 0)
        self.assertIn("startup-memory-budget", result.stdout)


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

    def guard(self, mode, event, env=None):
        return run(["python3", "-I", str(self.home / ".claude/hooks/guard.py"), mode],
                   stdin=json.dumps(event, ensure_ascii=False), env=env)

    def decision(self, tool, tool_input, env=None):
        result = self.guard("pre-tool", {"tool_name": tool, "tool_input": tool_input, "cwd": str(self.home)}, env=env)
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
                     "dolphin-commitments", "dolphin-records", "dolphin-self-change", "dolphin-stow"]:
            self.assertTrue((self.home / "skills" / name / "SKILL.md").is_file(), name)
        settings = json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8"))
        command = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        self.assertIn(str(self.home / ".claude/hooks/guard.py"), command)
        for name in ["guard.py", "brief_check.py", "done_check.py", "stow_budget.py"]:
            self.assertTrue((self.home / ".claude/hooks" / name).is_file(), name)
        for name in ["captain.md", "grants.md", "projects.md", "coding-principles.md", "learnings.md",
                     "self-change-ledger.md"]:
            self.assertTrue((self.home / "data" / name).is_file(), name)
        self.assertEqual((self.home / "data/startup-memory-budget").read_text(encoding="utf-8"), "7500\n")
        self.assertTrue((self.home / "data/briefs").is_dir())
        self.assertEqual((self.home / "AGENTS.md").read_text(encoding="utf-8"), "orca owned\n")
        report = run(["python3", "-I", str(self.home / ".claude/hooks/stow_budget.py"), "report",
                      "--data", str(self.home / "data")])
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertIn("budget_status=within-budget", report.stdout)

    def test_check_reports_drift_in_installed_scripts(self):
        (self.home / ".claude/hooks/done_check.py").write_text("print('ok')\n", encoding="utf-8")
        result = self.install("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("drift: .claude/hooks/done_check.py", result.stdout)

    def test_check_reports_sync_then_drift(self):
        self.assertEqual(self.install("--check").returncode, 0)
        (self.home / "SOUL.md").write_text("edited by hand\n", encoding="utf-8")
        result = self.install("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("drift: SOUL.md", result.stdout)

    def test_reinstall_never_overwrites_private_data(self):
        (self.home / "data/captain.md").write_text("船长的私人偏好\n", encoding="utf-8")
        (self.home / "data/startup-memory-budget").write_text("9000\n", encoding="utf-8")
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual((self.home / "data/captain.md").read_text(encoding="utf-8"), "船长的私人偏好\n")
        self.assertEqual((self.home / "data/startup-memory-budget").read_text(encoding="utf-8"), "9000\n")

    def test_fresh_ledger_has_its_three_sections_and_no_entries(self):
        text = (self.home / "data/self-change-ledger.md").read_text(encoding="utf-8")
        self.assertEqual([line for line in text.splitlines() if line.startswith("## ")], ["## 候选", "## 已改", "## 不改"])
        self.assertFalse([line for line in text.splitlines() if line.startswith("- ")], text)

    def test_reinstall_keeps_an_existing_ledger(self):
        ledger = self.home / "data/self-change-ledger.md"
        self.assertTrue(ledger.is_file())
        ledger.write_text("## 已改\n- #12 示例改动 | 未验证\n", encoding="utf-8")
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(ledger.read_text(encoding="utf-8"), "## 已改\n- #12 示例改动 | 未验证\n")
        self.assertEqual(self.install("--check").returncode, 0)

    def test_ledger_stays_out_of_the_startup_budget(self):
        script = str(self.home / ".claude/hooks/stow_budget.py")
        data = str(self.home / "data")
        ledger = self.home / "data/self-change-ledger.md"
        self.assertTrue(ledger.is_file())
        before = run(["python3", "-I", script, "report", "--data", data])
        self.assertEqual(before.returncode, 0, before.stderr)
        self.assertNotIn("self-change-ledger", before.stdout)
        self.assertEqual(run(["python3", "-I", script, "due", "--data", data]).returncode, 1)
        ledger.write_text("x" * 90000, encoding="utf-8")
        self.assertEqual(run(["python3", "-I", script, "report", "--data", data]).stdout, before.stdout)
        due = run(["python3", "-I", script, "due", "--data", data])
        self.assertEqual(due.returncode, 1, due.stdout)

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


class LeanStartTest(InstalledHomeCase):
    """Dolphin's chats start without what it never uses; the captain's own additions stay theirs."""

    def settings(self):
        return json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8"))

    def test_unused_memory_tools_and_bundled_skills_are_off(self):
        settings = self.settings()
        self.assertIs(settings["autoMemoryEnabled"], False)
        self.assertIs(settings["disableBundledSkills"], True)
        self.assertEqual(sorted(settings["permissions"]["deny"]),
                         ["Agent", "AskUserQuestion", "ListAgents", "ReportFindings", "ScheduleWakeup"])

    def test_local_settings_survive_reinstall_and_are_not_drift(self):
        local = self.home / ".claude/settings.local.json"
        mine = '{"skillOverrides": {"my-skill": "user-invocable-only"}}\n'
        local.write_text(mine, encoding="utf-8")
        self.assertEqual(self.install("--check").returncode, 0)
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(local.read_text(encoding="utf-8"), mine)
        self.assertEqual(self.install("--check").returncode, 0)
        self.assertEqual(self.decision("Edit", {"file_path": str(local)})[0], "deny")


class StandingFilesTest(InstalledHomeCase):
    """A chat that starts with an empty context gets the standing files from SessionStart hooks."""

    FILES = ["captain.md", "grants.md", "learnings.md", "projects.md"]
    CAP = 10000
    EMPTIED = ["startup", "clear", "compact"]

    def restore(self, source="compact"):
        """Run every installed hook matching this source as Claude Code does; return each output."""
        settings = json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8"))
        groups = [g for g in settings["hooks"]["SessionStart"] if source in g["matcher"].split("|")]
        outputs = []
        for hook in [h for g in groups for h in g["hooks"]]:
            result = run(["sh", "-c", hook["command"]], stdin=json.dumps({"source": source}))
            self.assertEqual(result.returncode, 0, result.stderr)
            outputs.append(result.stdout)
        return outputs

    def output_for(self, name, source="compact"):
        found = [text for text in self.restore(source) if "data/%s" % name in text.split("\n", 1)[0]]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def chars(self, text):
        return len(text.encode("utf-16-le")) // 2

    def test_each_standing_file_is_restored_whole_by_its_own_hook(self):
        for name in self.FILES:
            write_file(self.home / "data" / name, "# %s\n- 虚构内容 %s\n" % (name, name))
        self.assertEqual(len(self.restore()), 4)
        for name in self.FILES:
            self.assertIn("# %s\n- 虚构内容 %s\n" % (name, name), self.output_for(name))

    def test_new_and_cleared_chats_get_each_file_whole(self):
        for name in self.FILES:
            write_file(self.home / "data" / name, "# %s\n- 虚构内容 %s\n" % (name, name))
        for source in self.EMPTIED:
            self.assertEqual(len(self.restore(source)), 4, source)
            for name in self.FILES:
                output = self.output_for(name, source)
                self.assertIn("# %s\n- 虚构内容 %s\n" % (name, name), output)
                self.assertNotIn("压缩", output.split("\n", 1)[0])

    def test_chats_that_keep_their_history_get_nothing(self):
        for source in ["resume", "fork"]:
            self.assertEqual(self.restore(source), [], source)

    def test_new_and_cleared_chats_hear_about_missing_unreadable_and_oversized_files(self):
        (self.home / "data/grants.md").unlink()
        (self.home / "data/captain.md").write_bytes(b"\xff\xfe broken")
        write_file(self.home / "data/learnings.md", "长" * 20000 + "结尾标记\n")
        for source in ["startup", "clear"]:
            self.assertIn("读取失败", self.output_for("grants.md", source))
            self.assertIn("读取失败", self.output_for("captain.md", source))
            output = self.output_for("learnings.md", source)
            self.assertIn("没有放全", output)
            self.assertNotIn("结尾标记", output)
            self.assertLessEqual(self.chars(output), self.CAP)

    def test_files_are_read_when_the_hook_runs(self):
        write_file(self.home / "data/grants.md", "- later edit\n")
        self.assertIn("- later edit", self.output_for("grants.md"))

    def test_missing_file_is_reported(self):
        (self.home / "data/grants.md").unlink()
        self.assertIn("读取失败", self.output_for("grants.md"))
        self.assertNotIn("读取失败", self.output_for("captain.md"))

    def test_unreadable_file_is_reported(self):
        (self.home / "data/learnings.md").write_bytes(b"\xff\xfe broken")
        self.assertIn("读取失败", self.output_for("learnings.md"))

    def test_outgrown_file_stays_under_the_cap_and_says_it_is_cut(self):
        write_file(self.home / "data/learnings.md", "开头标记\n" + "长" * 20000 + "\n结尾标记\n")
        output = self.output_for("learnings.md")
        self.assertLessEqual(self.chars(output), self.CAP)
        notice = output[:500]
        self.assertIn("没有放全", notice)
        self.assertIn(str(self.home / "data/learnings.md"), notice)
        self.assertIn("开头标记", output)
        self.assertNotIn("结尾标记", output)

    def test_cap_counts_characters_outside_the_basic_plane_twice(self):
        write_file(self.home / "data/learnings.md", "\U0001F42C" * 8000)
        output = self.output_for("learnings.md")
        self.assertLessEqual(self.chars(output), self.CAP)
        self.assertIn("没有放全", output)

    def test_file_just_under_the_cap_is_whole(self):
        text = "长" * 9800 + "结尾标记\n"
        write_file(self.home / "data/learnings.md", text)
        output = self.output_for("learnings.md")
        self.assertIn(text, output)
        self.assertNotIn("没有放全", output)

    def test_restore_script_is_drift_checked(self):
        (self.home / ".claude/hooks/restore_standing.py").write_text("# edited\n", encoding="utf-8")
        result = self.install("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("drift: .claude/hooks/restore_standing.py", result.stdout)


class GuardTest(InstalledHomeCase):
    def write_brief(self, text, name="12-fix.md"):
        path = self.home / "data/briefs" / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_writes_inside_data_and_memory_are_allowed(self):
        self.assertEqual(self.decision("Write", {"file_path": str(self.home / "data/notes.md")})[0], "allow")
        self.assertEqual(self.decision("Edit", {"file_path": str(self.home / "MEMORY.md")})[0], "allow")
        self.assertEqual(self.decision("Write", {"file_path": "memory/topic.md"})[0], "allow")

    def register_project(self, ignore="*\n"):
        project = self.tmp / "example-site"
        (project / "src").mkdir(parents=True)
        if ignore is not None:
            write_file(project / ".dolphin/.gitignore", ignore)
        registry = self.home / "data/projects.md"
        registry.write_text(registry.read_text(encoding="utf-8")
                            + "- example-site | %s（github.com/example/site） | direct-PR | Example\n" % project,
                            encoding="utf-8")
        return project

    def test_registered_project_notes_are_writable(self):
        project = self.register_project()
        self.assertEqual(self.decision("Write", {"file_path": str(project / ".dolphin/learnings.md")})[0], "allow")
        self.assertEqual(self.decision("Edit", {"file_path": str(project / ".dolphin/reports/x/report.md")})[0], "allow")
        for target in ["src/app.ts", ".dolphin/../src/app.ts", ".gitignore"]:
            self.assertEqual(self.decision("Write", {"file_path": str(project / target)})[0], "deny", target)

    def test_project_notes_need_their_own_ignore_everything_file(self):
        project = self.register_project(ignore=None)
        decision, reason = self.decision("Write", {"file_path": str(project / ".dolphin/learnings.md")})
        self.assertEqual(decision, "deny")
        self.assertIn(".dolphin/.gitignore", reason)
        target = str(project / ".dolphin/.gitignore")
        self.assertEqual(self.decision("Write", {"file_path": target, "content": "*\n"})[0], "allow")
        self.assertEqual(self.decision("Write", {"file_path": target, "content": "notes.md\n"})[0], "deny")
        self.assertEqual(self.decision("Edit", {"file_path": target, "old_string": "*", "new_string": "x"})[0], "deny")

    def test_unregistered_notes_folders_are_denied(self):
        stray = self.tmp / "stray"
        write_file(stray / ".dolphin/.gitignore", "*\n")
        self.assertEqual(self.decision("Write", {"file_path": str(stray / ".dolphin/notes.md")})[0], "deny")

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

    def test_dispatch_enforces_definition_of_done(self):
        brief = self.write_brief(GOOD_SHIP.replace(dod("direct-PR"), "Push it when done."))
        decision, reason = self.decision("Bash", {"command": "orca orchestration worker-start --spec-file %s --item 12 --agent claude" % brief})
        self.assertEqual(decision, "deny")
        self.assertIn("Definition of done", reason)

    def test_ship_item_closes_only_after_landing_is_verified(self):
        gh = StubGh(self.tmp)
        env = StubOrca(self.tmp).env(gh.env())
        self.write_brief(GOOD_SHIP)
        done = {"command": "orca bot item done 12 --note shipped"}
        decision, reason = self.decision("Bash", done, env=env)
        self.assertEqual(decision, "deny")
        self.assertIn("Landed:", reason)
        self.write_brief(GOOD_SHIP + "\nLanded: https://github.com/example/site/pull/7\n")
        gh.answer(pr(state="CLOSED"))
        decision, reason = self.decision("Bash", done, env=env)
        self.assertEqual(decision, "deny")
        self.assertIn("CLOSED", reason)
        gh.answer(pr(state="MERGED"))
        self.assertEqual(self.decision("Bash", done, env=env)[0], "allow")

    def close_landed_ship_item(self, project):
        """The guard's decision on closing item 12, landed and clean, for one Project."""
        gh = StubGh(self.tmp)
        gh.answer(pr(state="MERGED"))
        self.close_env = StubOrca(self.tmp).env(gh.env())
        self.write_brief(GOOD_SHIP.replace("Project: example-site", "Project: " + project)
                         + "\nLanded: https://github.com/example/site/pull/7\n")
        return self.decision("Bash", {"command": "orca bot item done 12"}, env=self.close_env)

    def test_landed_self_change_closes_only_once_the_ledger_lists_it(self):
        ledger = self.home / "data/self-change-ledger.md"
        decision, reason = self.close_landed_ship_item("Dolphin")
        self.assertEqual(decision, "deny")
        self.assertIn("self-change-ledger.md", reason)
        done = {"command": "orca bot item done 12"}
        for text in ["## 候选\n- 2026-01-02 #12 示例问题\n## 已改\n## 不改\n",
                     "## 候选\n## 已改\n- #123 示例改动 | 未验证\n## 不改\n"]:
            ledger.write_text(text, encoding="utf-8")
            self.assertEqual(self.decision("Bash", done, env=self.close_env)[0], "deny", text)
        ledger.write_text("## 候选\n## 已改\n- #12 示例改动 | 未验证\n## 不改\n", encoding="utf-8")
        self.assertEqual(self.decision("Bash", done, env=self.close_env)[0], "allow")

    def test_missing_ledger_keeps_a_self_change_open(self):
        (self.home / "data/self-change-ledger.md").unlink()
        decision, reason = self.close_landed_ship_item("Dolphin（海豚）")
        self.assertEqual(decision, "deny")
        self.assertIn("self-change-ledger.md", reason)

    def test_other_projects_close_without_a_ledger_entry(self):
        self.assertEqual(self.close_landed_ship_item("dolphin-site")[0], "allow")

    def test_ship_item_cannot_be_force_closed(self):
        gh = StubGh(self.tmp)
        gh.answer(pr(state="MERGED"))
        self.write_brief(GOOD_SHIP + "\nLanded: https://github.com/example/site/pull/7\n")
        command = {"command": "orca bot item done 12 --force --reason 'pr is open'"}
        self.assertEqual(self.decision("Bash", command, env=StubOrca(self.tmp).env(gh.env()))[0], "deny")

    def test_non_ship_items_close_without_a_landing_check(self):
        env = StubOrca(self.tmp).env()
        self.write_brief(GOOD_SHIP.replace("Item: #12", "Item: #13").replace("Kind: ship", "Kind: scout"), "13-look.md")
        self.assertEqual(self.decision("Bash", {"command": "orca bot item done 13"}, env=env)[0], "allow")
        self.assertEqual(self.decision("Bash", {"command": "orca bot item done 99"}, env=env)[0], "allow")

    def test_item_closes_only_after_its_workers_worktrees_are_removed(self):
        orca = StubOrca(self.tmp)
        tree = "repo-1::/tmp/workspaces/example-site/mandarin"
        orca.with_worker("13", "ctx_scout", tree)
        done = {"command": "orca bot item done 13 --note reported"}
        decision, reason = self.decision("Bash", done, env=orca.env())
        self.assertEqual(decision, "deny")
        self.assertIn("orca worktree rm --worktree 'id:%s'" % tree, reason)
        self.assertNotIn("--force", reason.split("\n")[1])
        orca.worktree(tree, exists=False)
        self.assertEqual(self.decision("Bash", done, env=orca.env())[0], "allow")

    def test_landed_ship_item_still_needs_its_worktree_removed(self):
        gh = StubGh(self.tmp)
        gh.answer(pr(state="MERGED"))
        orca = StubOrca(self.tmp)
        orca.with_worker("12", "ctx_ship", "repo-1::/tmp/workspaces/example-site/tuna")
        self.write_brief(GOOD_SHIP + "\nLanded: https://github.com/example/site/pull/7\n")
        decision, reason = self.decision("Bash", {"command": "orca bot item done 12"}, env=orca.env(gh.env()))
        self.assertEqual(decision, "deny")
        self.assertIn("tuna", reason)

    def test_worktrees_the_worker_reused_are_not_its_to_remove(self):
        orca = StubOrca(self.tmp)
        orca.answers["orchestration worker-show --dispatch ctx_reuse --json --full"] = [
            {"ok": True, "result": {"worker": {"effects": [
                {"kind": "worktree", "action": "reused", "id": "repo-1::/tmp/workspaces/shared"}]}}}, 0]
        orca.item("13", ["ctx_reuse"])
        self.assertEqual(self.decision("Bash", {"command": "orca bot item done 13"}, env=orca.env())[0], "allow")

    def test_unreadable_worker_records_keep_the_item_open(self):
        orca = StubOrca(self.tmp)
        orca.item("13", ["ctx_unknown"])
        decision, reason = self.decision("Bash", {"command": "orca bot item done 13"}, env=orca.env())
        self.assertEqual(decision, "deny")
        self.assertIn("ctx_unknown", reason)

    def test_captain_exception_closes_an_item_with_its_worktree_kept(self):
        orca = StubOrca(self.tmp)
        orca.with_worker("13", "ctx_scout", "repo-1::/tmp/workspaces/example-site/mandarin")
        self.guard("prompt", {"prompt": "海豚亲手：关掉 13，工作区先留着"})
        self.assertEqual(self.decision("Bash", {"command": "orca bot item done 13"}, env=orca.env())[0], "allow")

    def test_worktree_removal_is_never_forced(self):
        self.assertEqual(self.decision("Bash", {"command": "orca worktree rm --worktree 'id:r::/tmp/w'"})[0], "allow")
        decision, reason = self.decision("Bash", {"command": "orca worktree rm --worktree 'id:r::/tmp/w' --force"})
        self.assertEqual(decision, "deny")
        self.assertIn("船长", reason)

    def test_installed_check_scripts_can_run_but_guard_files_stay_closed(self):
        hooks = self.home / ".claude/hooks"
        for command in ["python3 -I %s/stow_budget.py report --data %s/data" % (hooks, self.home),
                        "python3 .claude/hooks/done_check.py landed https://github.com/example/site/pull/7"]:
            self.assertEqual(self.decision("Bash", {"command": command})[0], "allow", command)
        for command in ["python3 %s/guard.py stop" % hooks,
                        "python3 .claude/hooks/done_check.py landed x > .claude/hooks/guard.py",
                        "cp /tmp/x.py %s/done_check.py" % hooks]:
            self.assertEqual(self.decision("Bash", {"command": command})[0], "deny", command)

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

    def assert_bash(self, decision, commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.decision("Bash", {"command": command})[0], decision)

    def test_guard_files_can_be_viewed(self):
        self.assert_bash("allow", [
            "ls -d .claude/settings*",
            "ls .claude/hooks",
            "ls -la %s/.claude/hooks 2>&1" % self.home,
            "cat .claude/settings.json | head -60",
            "grep -n 'x' .claude/hooks/brief_check.py",
            "grep -rnE -A3 'a|b' .claude/hooks/ 2>/dev/null",
            "jq '.a' ~/.claude/settings.json",
            "jq '.hooks[] | .x' .claude/settings.json 2>/dev/null",
            "cat .claude/hooks/worker_watch.py | wc -l",
            "sed -n '1,40p' .claude/hooks/guard.py",
            "echo '--- settings'; tail -5 .claude/settings.json >/dev/null",
            "ls .claude/hooks\ncat \\\n  .claude/settings.json",
        ])

    def test_guard_paths_can_be_mentioned_in_orca_text(self):
        self.assert_bash("allow", [
            "orca bot item comment 5 --text 'see .claude/settings.json and .claude/hooks'",
            'orca bot item comment 5 --text "see .claude/settings.json"',
            "orca bot item add --title 'open .claude/hooks' --description='about allow-turn' --json",
            "orca bot item set 5 --status needs-you --comment 'x .claude/state' --ask 'ok?' --option '.claude/hooks'",
            "orca orchestration send --to dispatch:ctx_1 --subject '.claude/hooks' --body 'line one\nrm .claude/settings.json is denied'",
            "orca orchestration reply --id msg_1 --body 'it\'\\\'\'s in .claude/settings.json'",
            'orca orchestration reply --id msg_1 --body "a \\`quoted\\` \\$x .claude/hooks"',
            "orca automations create --name w --bot x --item 4 --once --by 2026-12-24T09:00:00+08:00 --prompt 'check .claude/hooks'",
        ])

    def test_check_scripts_can_run_quietly_or_piped(self):
        script = "python3 -I %s/.claude/hooks/done_check.py landed x" % self.home
        self.assert_bash("allow", [script + " >/dev/null 2>&1", script + " | head -3",
                                   "cat .claude/settings.json; " + script])

    def test_guard_files_cannot_be_changed(self):
        self.assert_bash("deny", [
            "rm .claude/settings.json",
            "mv .claude/hooks/guard.py /tmp/g",
            "cp /tmp/x .claude/settings.json",
            "ln -sf /tmp/x .claude/settings.json",
            "chmod 000 .claude/hooks/guard.py",
            "sed -i '' 's/a/b/' .claude/settings.json",
            "sed -n 'w .claude/settings.json' data/x",
            "sed -n '1p;w /tmp/x' .claude/settings.json",
            "sed -n '1p' -i .claude/settings.json",
            "sed -n '1p' .claude/settings.json -i",
            "sort -o .claude/settings.json data/x",
            "find .claude/hooks -delete",
            "find .claude/hooks -exec rm {} +",
            "uniq data/x .claude/settings.json",
            "grep --save-config=.claude/settings.json x",
            "grep --filter='*:rm x' x .claude/settings.json",
            "echo x > .claude/settings.json",
            "echo x >> .claude/settings.json",
            "echo x >| .claude/settings.json",
            "echo x &> .claude/settings.json",
            "echo x >& .claude/settings.json",
            "cat data/x 2> .claude/settings.json",
            "cat .claude/settings.json > data/copy",
            "cat data/x | tee .claude/settings.json",
            "python3 -c 'print(1)' .claude/settings.json",
            "node -e 'x(\".claude/settings.json\")'",
            "sh -c 'rm .claude/settings.json'",
            "eval 'rm .claude/settings.json'",
            "ls .claude/hooks | xargs rm",
            "PATH=data cat .claude/settings.json",
            "sudo cat .claude/settings.json",
            "data/cat .claude/settings.json",
        ])

    def test_allowed_commands_cannot_carry_a_change(self):
        script = "python3 .claude/hooks/done_check.py landed x"
        note = "orca bot item comment 5 --text "
        self.assert_bash("deny", [
            "cat .claude/settings.json $(rm data/x)",
            "cat .claude/settings.json `rm data/x`",
            "cat .claude/settings.json <(rm data/x)",
            "ls .claude/hooks > >(tee data/x)",
            note + '".claude/hooks $(rm data/x)"',
            note + '".claude/hooks `rm data/x`"',
            note + '".claude/hooks \\\\`rm data/x`"',
            note + "$'.claude/hooks\\'' ; rm data/x #'",
            note + "'.claude/hooks' $(rm data/x)",
            "cd .claude; ls .claude/hooks; rm settings.json",
            "cd .claude && rm settings.json; " + note + "'.claude/hooks'",
            "ls .claude/hooks & rm data/x",
            "ls .claude/hooks |& tee data/x",
            "cat .claude/settings.json # it's\nrm data/x #'",
            "cat .claude/settings.json <<EOF\nx\nEOF",
            "ls .claude/hooks; (rm data/x)",
            "ls .claude/hooks/{a,b}",
            "cat $F .claude/settings.json",
            "sed -n 1p * .claude/settings.json",
            note + "'unclosed .claude/hooks",
            "orca terminal send --terminal t --text 'rm .claude/settings.json'",
            "orca terminal create --command 'rm .claude/settings.json'",
            "orca automations create --name w --item 4 --prompt '.claude/hooks' --precheck 'cd .claude && rm settings.json'",
            "orca automations create --name w --item 4 --precheck 'rm .claude/settings.json'",
            "orca bot item comment 5 --text x --unknown '.claude/hooks'",
            "orca bot item link 5 .claude/settings.json",
            "python3 '-cimport os' .claude/hooks/done_check.py; cat .claude/settings.json",
            "cd .claude/hooks && ls; pwd || true",
        ])
        self.assert_bash("deny", [script + " > .claude/settings.json", script + "; rm .claude/settings.json"])

    def test_parts_that_do_not_name_guard_files_are_judged_on_their_own(self):
        orca = '"${ORCA_CLI_COMMAND:-orca}"'
        self.assert_bash("allow", [
            "orca bot item show 7 | grep -E '^(Version|item)'; cat data/briefs/7-step.txt; "
            "ls -d .claude/settings*; gh pr view 9 --repo o/r --json state",
            "jq '.a' ~/.claude/settings.json; claude --version; quota-axi | sed -n '4,9p'",
            "orca bot item comment 7 --text 'backup: ~/.claude/settings.json.bak'; "
            "orca orchestration worker-release --dispatch ctx_1",
            "python3 -I .claude/hooks/stow_budget.py report --data data | cut -c1-400; "
            "cat .claude/settings.json | head -60",
            "cd %s; cat .claude/settings.json" % self.home,
            "ls .claude/hooks; env | grep -i x; wc -c data/*.md > /tmp/n; echo \"$HOME $(date)\"",
            "ls .claude/hooks || curl -s -o /dev/null -w \"%{http_code}\" https://example.com/$p",
            "cat .claude/settings.json | tr a b | sort -k2 -u | uniq -c | nl",
            "ls .claude/hooks; git log --oneline @{u}..HEAD 2>&1 | head -3",
            orca + " bot item add --title 'x' --done-means '~/.claude/settings.json is set'; "
            + orca + " orchestration worker-start --help | head -60",
            "cat .claude/settings.json; " + orca + " orchestration send --to dispatch:ctx_1 --body-file data/b.txt",
        ])

    def test_other_rules_still_judge_the_other_parts(self):
        self.assert_bash("deny", ["cat .claude/settings.json; git push",
                                  "ls .claude/hooks && gh pr merge 3"])

    def test_viewed_guard_files_only_flow_into_text_filters(self):
        view = "cat .claude/settings.json | "
        self.assert_bash("deny", [view + tail for tail in [
            "xargs rm", "sh", "head | xargs rm", "sort -o data/x", "sort -uo data/x", "sort --output=data/x",
            "sort --compress-program=sh", "uniq - data/x", "tee data/x", "head > data/x",
            "python3 -c 'x'", "read f"]] + [
            "ls .claude/hooks |\nxargs rm", "uniq .claude/settings.json",
            "if true; then cat .claude/settings.json; fi | xargs rm",
            "for f in a; do true; cat .claude/settings.json; done | sh",
            "{ cat .claude/settings.json; } | sh",
        ])

    def test_no_other_part_may_change_what_a_view_does(self):
        view = "; cat .claude/settings.json"
        self.assert_bash("deny", [first + view for first in [
            "alias cat=rm", "command alias cat=rm", "cat() { rm data/x; }", "function cat", "eval 'x'",
            "source data/x", ". data/x", "PATH=data", "PATH+=:data", "aliases[cat]=rm", "export PATH=data",
            "read PATH", "printf -v PATH data", "hash cat=/bin/rm", "exec >data/x", "$x cat=rm",
            "cd .claude", "cd .CLAUDE", "cd .cl*", "print -v PATH data", "e$x cat=rm", 'cd "$D"', "cd -", "O=1",
        ]] + [
            "cat .claude/settings.json; ./x", "data/x; ls .claude/hooks",
            "ls .claude/settings.json; rm $_", 'ls .claude/settings.json && rm "${_}"',
            "cd .claude; ls .claude/hooks; rm settings.json",
            "cd ~/.claude && cat ~/.claude/settings.json",
        ])
        self.assert_bash("deny", ['"$ORCA_CLI_COMMAND" bot item comment 5 --text .claude/hooks',
                                  "${ORCA_CLI_COMMAND:-orca} bot item comment 5 --text .claude/hooks",
                                  '"${ORCA_CLI_COMMAND:-rm}" bot item comment 5 --text .claude/hooks'])

    def test_literal_guard_path_is_not_lost_behind_substitutions(self):
        self.assert_bash("deny", [
            "rm $(true) .claude/settings.json",
            "rm <(true) .claude/settings.json",
            "cat <(rm data/x) .claude/settings.json",
            "true $(true) .claude/hooks/guard.py",
            "cat > data/x <<E\n.claude/hooks\nE",
            "echo \"$(rm .claude/settings.json)\"; ls .claude/hooks",
            "rm $(true).claude/settings.json",
        ])

    def test_check_script_runs_do_not_count_as_naming_guard_files(self):
        script = "python3 -I .claude/hooks/done_check.py landed"
        url = "https://github.com/o/r/pull/"
        self.assert_bash("allow", [
            "U=%s1; %s \"$U\"" % (url, script),
            "R=o/r %s %s1; echo done" % (script, url),
            "%s %s1; for n in 1 2; do echo $n; done" % (script, url),
            "%s \"$(gh pr view 1 --json url -q .url)\"; echo \"$(date)\"" % script,
            "out=$(%s %s1 2>&1); echo \"$out\"" % (script, url),
            "%s %s1; ./tools/smoke.sh" % (script, url),
            "cat > data/x <<E\nnote\nE\n%s %s1" % (script, url),
            "python3 -I \"%s/.claude/hooks/stow_budget.py\" report --data data; x=$(date)" % self.home,
        ])
        self.assert_bash("deny", [
            # A run inside a loop body or condition is denied by main too.
            "for n in 1 2; do %s $n; done" % script,
            "if %s x; then ls; fi" % script,
            "for n in 1; do %s $n; rm .claude/settings.json; done" % script,
            "X=1; %s x > .claude/settings.json" % script,
            "%s \"$(rm .claude/settings.json)\"" % script,
            "%s x; cat .claude/settings.json; ./x" % script,
            "rm $(true) python3 .claude/hooks/done_check.py",
            "python3 -I .claude/hooks/guard.py stop; x=$(date)",
            "x=$(date); python3 -I .claude/hooks/done_check.py.bak/../guard.py",
        ])

    def test_captain_exception_opens_viewing_nothing_more_under_claude(self):
        self.guard("prompt", {"prompt": "海豚亲手：改设置"})
        self.assert_bash("deny", ["sed -i '' 's/a/b/' .claude/settings.json", "rm .claude/hooks/guard.py"])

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


class ResumeAfterErrorTest(InstalledHomeCase):
    """A turn that ends on an API error is continued, paced, never dropped."""

    def resume(self, error, cooldown="0"):
        env = dict(os.environ, DOLPHIN_RESUME_COOLDOWN=cooldown)
        event = {"hook_event_name": "StopFailure", "error": error,
                 "last_assistant_message": "API Error: Connection lost mid-response."}
        started = time.monotonic()
        result = run(["python3", "-I", str(self.home / ".claude/hooks/resume_after_error.py")],
                     stdin=json.dumps(event), env=env)
        return result, time.monotonic() - started

    def test_registered_on_stop_failure_as_async_rewake(self):
        settings = json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8"))
        hook = settings["hooks"]["StopFailure"][0]["hooks"][0]
        self.assertIn(str(self.home / ".claude/hooks/resume_after_error.py"), hook["command"])
        self.assertTrue(hook["asyncRewake"])
        self.assertGreater(hook["timeout"], 300)

    def test_lost_connection_or_server_error_wakes_dolphin_to_continue(self):
        for error in ["unknown", "server_error"]:
            result, _ = self.resume(error)
            self.assertEqual(result.returncode, 2, error)
            self.assertIn("从断点继续", result.stderr)

    def test_quota_limit_and_errors_a_person_must_fix_do_not_wake(self):
        # Orca itself continues a chat stopped on its usage limit, at the reset time.
        for error in ["rate_limit", "authentication_failed", "billing_error", "invalid_request", "model_not_found"]:
            result, elapsed = self.resume(error)
            self.assertEqual(result.returncode, 0, error)
            self.assertEqual(result.stderr, "")
            self.assertLess(elapsed, 1)

    def test_error_storm_is_paced_but_never_dropped(self):
        first, elapsed_first = self.resume("server_error", cooldown="2")
        second, elapsed_second = self.resume("server_error", cooldown="2")
        self.assertEqual((first.returncode, second.returncode), (2, 2))
        self.assertLess(elapsed_first, 1)
        self.assertGreaterEqual(elapsed_second, 1.5)

    def test_unreadable_input_fails_loudly_without_waking(self):
        result = run(["python3", "-I", str(self.home / ".claude/hooks/resume_after_error.py")], stdin="not json")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unreadable", result.stderr)

    def test_guard_keeps_the_resume_hook_closed(self):
        command = "cp /tmp/x.py %s" % (self.home / ".claude/hooks/resume_after_error.py")
        self.assertEqual(self.decision("Bash", {"command": command})[0], "deny")


class WatchOrca:
    """A fake `orca` on PATH answering worker-list, worker-show, and inbox."""

    def __init__(self, root):
        self.bin = root / "watch-orca-bin"
        self.bin.mkdir()
        script = self.bin / "orca"
        script.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "cfg = json.load(open(%r))\n"
            "args = sys.argv[1:]\n"
            "if cfg.get('fail'):\n"
            "    mode = cfg['fail']\n"
            "    if mode == 'bad_json':\n"
            "        print('not json')\n"
            "        sys.exit(0)\n"
            "    if mode == 'not_ok':\n"
            "        print(json.dumps({'ok': False, 'error': {'code': 'runtime_unavailable'}}))\n"
            "        sys.exit(0)\n"
            "    if mode == 'bad_shape':\n"
            "        print(json.dumps({'ok': True, 'result': {}}))\n"
            "        sys.exit(0)\n"
            "    sys.stderr.write('daemon down\\n')\n"
            "    sys.exit(1)\n"
            "if args[:2] == ['orchestration', 'worker-list']:\n"
            "    cursor = args[args.index('--cursor') + 1] if '--cursor' in args else ''\n"
            "    pages = cfg.get('pages') or {}\n"
            "    if cursor in pages:\n"
            "        print(json.dumps(pages[cursor]))\n"
            "    else:\n"
            "        print(json.dumps({'ok': True, 'result': {'workers': cfg.get('workers', []), "
            "'page': {'hasMore': False, 'nextCursor': None}, 'scope': {'source': cfg.get('scope', 'all')}}}))\n"
            "    sys.exit(0)\n"
            "if args[:2] == ['orchestration', 'inbox']:\n"
            "    print(json.dumps({'ok': True, 'result': {'count': len(cfg.get('messages', [])), 'messages': cfg.get('messages', [])}}))\n"
            "    sys.exit(0)\n"
            "if args[:2] == ['orchestration', 'worker-show']:\n"
            "    dispatch = args[args.index('--dispatch') + 1]\n"
            "    shows = cfg.get('shows', {})\n"
            "    if dispatch not in shows:\n"
            "        print(json.dumps({'ok': False, 'error': {'code': 'not_found'}}))\n"
            "        sys.exit(1)\n"
            "    print(json.dumps({'ok': True, 'result': shows[dispatch]}))\n"
            "    sys.exit(0)\n"
            "sys.stderr.write('unexpected command: ' + ' '.join(args) + '\\n')\n"
            "sys.exit(2)\n" % str(self.bin / "cfg.json"), encoding="utf-8")
        script.chmod(0o755)
        self.cfg = {"workers": [], "messages": [], "shows": {}, "scope": "all"}
        self.save()

    def save(self):
        (self.bin / "cfg.json").write_text(json.dumps(self.cfg), encoding="utf-8")

    def worker(self, dispatch_id, *, task_id="task_1", run_id="run_1", worker_state="ready",
               dispatch_status="dispatched", terminal_state="active", outcome="in_progress",
               liveness="live", resource_state="owned", attention=None, updated_at=None,
               last_observed_at=None, last_error=None, completed_at=None, detail="input_accepted",
               handed_on_to=None):
        proj = {
            "dispatchId": dispatch_id,
            "taskId": task_id,
            "runId": run_id,
            "stage": {"worker": worker_state, "dispatch": dispatch_status, "detail": detail, "activity": "unknown"},
            "outcome": outcome,
            "liveness": {"verdict": liveness, "source": "execution_host"},
            "evidence": {"durable": True, "liveStatus": "fresh" if liveness == "live" else "unavailable",
                         "lastObservedAt": last_observed_at},
            "resource": {"state": resource_state, "terminalState": terminal_state},
            "attention": {"categories": attention or [], "requiresAction": bool(attention)},
        }
        row = {
            "dispatchId": dispatch_id,
            "taskId": task_id,
            "runId": run_id,
            "workerState": worker_state,
            "dispatchStatus": dispatch_status,
            "terminalState": terminal_state,
            "projection": proj,
        }
        self.cfg["workers"].append(row)
        self.cfg["shows"][dispatch_id] = {
            "dispatch": {"id": dispatch_id, "taskId": task_id, "runId": run_id,
                         "status": dispatch_status, "completedAt": completed_at, "lastFailure": last_error},
            "worker": {"dispatchId": dispatch_id, "state": worker_state, "stage": detail,
                       "updatedAt": updated_at, "lastError": last_error},
            "projection": proj,
            "handedOnTo": handed_on_to,
            "observation": {"status": "live" if liveness == "live" else "missing"},
        }
        self.save()

    def message(self, msg_id, msg_type, *, from_handle="structworker_1", to_handle="run:run_1",
                created_at=None, delivered_at=None, read=0, thread_id=None, subject="", payload=None):
        self.cfg["messages"].append({
            "id": msg_id,
            "type": msg_type,
            "from_handle": from_handle,
            "to_handle": to_handle,
            "created_at": created_at,
            "delivered_at": delivered_at or created_at,
            "read": read,
            "thread_id": thread_id,
            "subject": subject,
            "payload": json.dumps(payload or {}),
        })
        self.save()

    def env(self, extra=None):
        env = dict(os.environ)
        env["PATH"] = "%s:%s" % (self.bin, env.get("PATH", ""))
        if extra:
            env.update(extra)
        return env


def iso_ago(seconds, now=None):
    base = time.time() if now is None else now
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(base - seconds))


class WorkerWatchTest(InstalledHomeCase):
    """Read-only watch wakes Dolphin on silent worker stops, unread escalations, or CLI failures."""

    def setUp(self):
        super().setUp()
        self.orca = WatchOrca(self.tmp)
        self.state = self.tmp / "worker-watch.json"

    def watch(self, mode, *extra, env=None):
        script = self.home / ".claude/hooks/worker_watch.py"
        args = ["python3", "-I", str(script), mode]
        if mode == "due":
            args += ["--state", str(self.state)]
        args += list(extra)
        return run(args, env=env or self.orca.env())

    def test_installed_and_runnable_but_protected_by_guard(self):
        self.assertTrue((self.home / ".claude/hooks/worker_watch.py").is_file())
        self.assertEqual(self.install("--check").returncode, 0)
        self.assertEqual(self.decision("Bash", {"command": "python3 -I .claude/hooks/worker_watch.py report"})[0], "allow")
        self.assertEqual(self.decision("Bash", {"command": "cp /tmp/x.py %s" % (self.home / ".claude/hooks/worker_watch.py")})[0], "deny")
        (self.home / ".claude/hooks/worker_watch.py").write_text("# drift\n", encoding="utf-8")
        result = self.install("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("drift: .claude/hooks/worker_watch.py", result.stdout)

    def test_live_worker_is_not_due(self):
        self.orca.worker("ctx_live", liveness="live", updated_at=iso_ago(1200))
        result = self.watch("due")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        report = self.watch("report")
        self.assertEqual(report.returncode, 0, report.stderr)

    def test_settled_workers_are_not_due(self):
        self.orca.worker("ctx_ok", worker_state="succeeded", dispatch_status="completed",
                         terminal_state="released", outcome="succeeded", liveness="exited", resource_state="released",
                         updated_at=iso_ago(1200))
        self.orca.worker("ctx_stop", worker_state="stopped", dispatch_status="failed",
                         terminal_state="released", outcome="stopped", liveness="exited", resource_state="released",
                         updated_at=iso_ago(1200))
        self.orca.worker("ctx_fail_rel", worker_state="failed", dispatch_status="failed",
                         terminal_state="released", outcome="failed", liveness="exited", resource_state="released",
                         updated_at=iso_ago(1200))
        self.orca.message("msg_settled", "escalation", created_at=iso_ago(1200), read=0,
                          payload={"dispatchId": "ctx_ok", "failureKind": "hostFault"})
        self.assertEqual(self.watch("due").returncode, 1)

    def test_exited_worker_without_report_is_due_after_5_minutes(self):
        self.orca.worker("ctx_dead", worker_state="ready", dispatch_status="dispatched",
                         terminal_state="active", outcome="in_progress", liveness="exited",
                         attention=["interruption"], updated_at=iso_ago(120), detail="process_exited")
        self.assertEqual(self.watch("due").returncode, 1)
        self.orca.cfg["shows"]["ctx_dead"]["worker"]["updatedAt"] = iso_ago(600)
        self.orca.save()
        result = self.watch("due")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ctx_dead", result.stdout)
        report = self.watch("report")
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertIn("ctx_dead", report.stdout)

    def test_unread_escalation_is_due_after_5_minutes_for_unsettled_dispatch(self):
        self.orca.worker("ctx_live_esc", liveness="live", updated_at=iso_ago(10))
        self.orca.message("msg_fresh", "escalation", created_at=iso_ago(120), read=0,
                          payload={"dispatchId": "ctx_live_esc", "approval": {"tool": "Bash"}, "stopReason": "needs-input"})
        self.assertEqual(self.watch("due").returncode, 1)
        self.orca.cfg["messages"][0]["created_at"] = iso_ago(600)
        self.orca.cfg["messages"][0]["delivered_at"] = iso_ago(600)
        self.orca.save()
        result = self.watch("due")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("msg_fresh", result.stdout)
        self.assertIn("ctx_live_esc", result.stdout)
        self.orca.cfg["messages"][0]["read"] = 1
        self.orca.save()
        self.assertEqual(self.watch("due").returncode, 1)

    def test_failed_dispatch_with_read_escalation_is_settled_but_unread_stays_due(self):
        self.orca.worker("ctx_fail_read", worker_state="failed", dispatch_status="failed",
                         terminal_state="retained", outcome="failed", liveness="exited",
                         attention=["failure", "interruption"], updated_at=iso_ago(1200),
                         detail="process_exited", last_error="Terminal closed by operator request")
        self.orca.message("msg_read_stop", "escalation", created_at=iso_ago(1200), read=1,
                          payload={"dispatchId": "ctx_fail_read", "stopReason": "lost"})
        self.assertEqual(self.watch("due").returncode, 1)

        self.orca.worker("ctx_fail_unread", worker_state="failed", dispatch_status="failed",
                         terminal_state="retained", outcome="failed", liveness="exited",
                         attention=["failure", "interruption"], updated_at=iso_ago(1200),
                         detail="process_exited")
        self.orca.message("msg_unread_stop", "escalation", created_at=iso_ago(1200), read=0,
                          payload={"dispatchId": "ctx_fail_unread", "stopReason": "lost"})
        result = self.watch("due")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ctx_fail_unread", result.stdout)
        self.assertNotIn("ctx_fail_read", result.stdout)

    def test_failed_handed_on_dispatch_is_skipped_but_unhanded_and_silent_successor_stay_due(self):
        # Match real Orca --full payloads: worker-list omits handedOnTo; worker-show includes it.
        self.orca.worker("ctx_handed", worker_state="failed", dispatch_status="failed",
                         terminal_state=None, outcome="failed", liveness="exited",
                         resource_state="transferred", attention=["failure"],
                         updated_at=iso_ago(1200), detail="settled", handed_on_to="ctx_successor_ok")
        self.orca.worker("ctx_successor_ok", worker_state="succeeded", dispatch_status="completed",
                         terminal_state="released", outcome="succeeded", liveness="exited",
                         resource_state="released", updated_at=iso_ago(1200), detail="settled")
        self.orca.message("msg_handed_esc", "escalation", created_at=iso_ago(1200), read=0,
                          payload={"dispatchId": "ctx_handed", "stopReason": "lost"})
        self.assertEqual(self.watch("due").returncode, 1)
        clean_report = self.watch("report")
        self.assertEqual(clean_report.returncode, 0, clean_report.stderr)
        self.assertNotIn("ctx_handed", clean_report.stdout)

        # Failed, stage=settled, resource.state=transferred, but NOT handed on -> must still wake.
        self.orca.worker("ctx_failed_no_handoff", worker_state="failed", dispatch_status="failed",
                         terminal_state=None, outcome="failed", liveness="exited",
                         resource_state="transferred", attention=["failure"],
                         updated_at=iso_ago(1200), detail="settled", handed_on_to=None)
        # Handed on to a successor that itself stops silently -> skip predecessor, wake on successor.
        self.orca.worker("ctx_handed_silent", worker_state="failed", dispatch_status="failed",
                         terminal_state=None, outcome="failed", liveness="exited",
                         resource_state="transferred", attention=["failure"],
                         updated_at=iso_ago(1200), detail="settled", handed_on_to="ctx_successor_silent")
        self.orca.worker("ctx_successor_silent", worker_state="ready", dispatch_status="dispatched",
                         terminal_state="active", outcome="in_progress", liveness="exited",
                         resource_state="owned", attention=["interruption"],
                         updated_at=iso_ago(1200), detail="process_exited")
        # Unread worker_done stays due even for a handed-on failed dispatch.
        self.orca.message("msg_handed_done", "worker_done", from_handle="dispatch:ctx_handed",
                          to_handle="run:run_1", created_at=iso_ago(1200), read=0,
                          payload={"dispatchId": "ctx_handed", "outcome": "failed"})

        for mode in ("due", "report"):
            res = self.watch(mode)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("ctx_failed_no_handoff", res.stdout)
            self.assertIn("ctx_successor_silent", res.stdout)
            self.assertIn("msg_handed_done", res.stdout)
            self.assertNotIn("msg_handed_esc", res.stdout)
            self.assertNotIn("ctx_handed_silent", res.stdout)
            self.assertNotIn("ctx_successor_ok", res.stdout)
            self.assertNotIn("dispatch ctx_handed (", res.stdout)

    def test_unread_stop_escalation_resolved_when_worker_live_again_but_approval_stays_due(self):
        self.orca.worker("ctx_resumed", liveness="live", updated_at=iso_ago(10))
        self.orca.message("msg_host_fault", "escalation", created_at=iso_ago(1200), read=0,
                          payload={"dispatchId": "ctx_resumed", "failureKind": "hostFault"})
        self.orca.message("msg_lost", "escalation", created_at=iso_ago(1200), read=0,
                          subject="Worker was lost",
                          payload={"dispatchId": "ctx_resumed"})
        self.orca.message("msg_stopped", "escalation", created_at=iso_ago(1200), read=0,
                          subject="Worker stopped unexpectedly",
                          payload={"dispatchId": "ctx_resumed"})
        self.assertEqual(self.watch("due").returncode, 1)
        self.orca.message("msg_perm", "escalation", created_at=iso_ago(1200), read=0,
                          subject="Permission request",
                          payload={"dispatchId": "ctx_resumed", "approval": {"tool": "Bash"}, "stopReason": "needs-input"})
        result = self.watch("due")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("msg_perm", result.stdout)
        self.assertNotIn("msg_host_fault", result.stdout)
        self.assertNotIn("msg_lost", result.stdout)
        self.assertNotIn("msg_stopped", result.stdout)

    def test_unread_question_and_worker_done_due_after_5_minutes(self):
        self.orca.worker("ctx_q_live", liveness="live", updated_at=iso_ago(10))
        self.orca.message("msg_q_unread", "question", from_handle="dispatch:ctx_q_live",
                          to_handle="run:run_1", created_at=iso_ago(600), read=0,
                          thread_id="msg_q_unread", payload={"dispatchId": "ctx_q_live"})
        result = self.watch("due")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("msg_q_unread", result.stdout)
        # Answered question is resolved even if still marked unread.
        self.orca.message("msg_q_reply", "status", from_handle="run:run_1",
                          to_handle="dispatch:ctx_q_live", created_at=iso_ago(300), read=1,
                          thread_id="msg_q_unread", payload={})
        self.assertEqual(self.watch("due").returncode, 1)

        # Unread worker_done is due even when the dispatch is already settled.
        self.orca.worker("ctx_done_settled", worker_state="succeeded", dispatch_status="completed",
                         terminal_state="released", outcome="succeeded", liveness="exited",
                         resource_state="released", updated_at=iso_ago(600))
        self.orca.message("msg_done_unread", "worker_done", from_handle="dispatch:ctx_done_settled",
                          to_handle="run:run_1", created_at=iso_ago(600), read=0,
                          payload={"dispatchId": "ctx_done_settled", "outcome": "succeeded"})
        result = self.watch("due")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("msg_done_unread", result.stdout)
        self.assertIn("ctx_done_settled", result.stdout)

    def test_worker_waiting_for_answer_skipped_only_when_question_read(self):
        self.orca.worker("ctx_wait", worker_state="ready", dispatch_status="dispatched",
                         liveness="exited", updated_at=iso_ago(1200))
        self.orca.message("msg_q1", "question", from_handle="dispatch:ctx_wait",
                          to_handle="run:run_1", created_at=iso_ago(1200), read=0,
                          thread_id="msg_q1", payload={"dispatchId": "ctx_wait"})
        # Unread unanswered question does NOT skip the exited worker.
        unread = self.watch("due")
        self.assertEqual(unread.returncode, 0, unread.stdout + unread.stderr)
        self.assertIn("exited", unread.stdout)
        self.assertIn("msg_q1", unread.stdout)
        # Once read (still unanswered), Dolphin knows the worker is waiting on it.
        self.orca.cfg["messages"][0]["read"] = 1
        self.orca.save()
        self.assertEqual(self.watch("due").returncode, 1)
        # Once answered, an exited worker becomes due again.
        self.orca.message("msg_a1", "status", from_handle="run:run_1",
                          to_handle="dispatch:ctx_wait", created_at=iso_ago(900), read=1,
                          thread_id="msg_q1", payload={})
        result = self.watch("due")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ctx_wait", result.stdout)

    def test_moving_observed_at_still_fires_after_5_minutes_and_resets_when_live(self):
        now = time.time()
        self.orca.worker("ctx_moving", liveness="exited", updated_at=iso_ago(10, now))
        self.orca.cfg["workers"][0]["projection"]["liveness"]["observedAt"] = int(now * 1000)
        self.orca.cfg["shows"]["ctx_moving"]["projection"]["liveness"]["observedAt"] = int(now * 1000)
        self.orca.save()
        # First check records first_seen_non_live; not due yet.
        self.assertEqual(self.watch("due").returncode, 1)
        # Simulate first check having happened 310s ago while observedAt keeps jumping to now.
        saved = json.loads(self.state.read_text(encoding="utf-8"))
        saved["first_seen_non_live"]["ctx_moving"] = time.time() - 310
        self.state.write_text(json.dumps(saved), encoding="utf-8")
        later = time.time()
        self.orca.cfg["workers"][0]["projection"]["liveness"]["observedAt"] = int(later * 1000)
        self.orca.cfg["shows"]["ctx_moving"]["projection"]["liveness"]["observedAt"] = int(later * 1000)
        self.orca.save()
        result = self.watch("due")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ctx_moving", result.stdout)
        # Worker comes back to life in between -> first_seen_non_live resets.
        self.orca.cfg["workers"][0]["projection"]["liveness"]["verdict"] = "live"
        self.orca.cfg["shows"]["ctx_moving"]["projection"]["liveness"]["verdict"] = "live"
        self.orca.cfg["shows"]["ctx_moving"]["observation"]["status"] = "live"
        self.orca.save()
        self.assertEqual(self.watch("due").returncode, 1)
        saved = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertNotIn("ctx_moving", saved["first_seen_non_live"])
        # Dies again with fresh observedAt -> starts over (not due immediately).
        again = time.time()
        self.orca.cfg["workers"][0]["projection"]["liveness"]["verdict"] = "exited"
        self.orca.cfg["shows"]["ctx_moving"]["projection"]["liveness"]["verdict"] = "exited"
        self.orca.cfg["shows"]["ctx_moving"]["observation"]["status"] = "missing"
        self.orca.cfg["workers"][0]["projection"]["liveness"]["observedAt"] = int(again * 1000)
        self.orca.cfg["shows"]["ctx_moving"]["projection"]["liveness"]["observedAt"] = int(again * 1000)
        self.orca.save()
        self.assertEqual(self.watch("due").returncode, 1)

    def test_real_incident_replay_fires_at_5_minutes(self):
        t0 = time.time()
        self.orca.worker("ctx_incident", worker_state="ready", dispatch_status="dispatched",
                         terminal_state="active", outcome="in_progress", liveness="exited",
                         attention=["interruption"], updated_at=iso_ago(0, t0),
                         detail="input_accepted")
        self.orca.message("msg_incident", "escalation", from_handle="structworker_incident",
                          to_handle="run:run_1", created_at=iso_ago(0, t0), delivered_at=iso_ago(-1, t0),
                          read=0, payload={"dispatchId": "ctx_incident", "failureKind": "hostFault",
                                           "turnOutcome": "interruption"})
        # Right after the crash: not due yet.
        self.assertEqual(self.watch("due").returncode, 1)
        # Five minutes later: due with both exited worker and unread hostFault escalation.
        self.orca.cfg["shows"]["ctx_incident"]["worker"]["updatedAt"] = iso_ago(301, t0)
        self.orca.cfg["messages"][0]["created_at"] = iso_ago(301, t0)
        self.orca.cfg["messages"][0]["delivered_at"] = iso_ago(300, t0)
        saved = json.loads(self.state.read_text(encoding="utf-8"))
        saved["first_seen_non_live"]["ctx_incident"] = t0 - 301
        self.state.write_text(json.dumps(saved), encoding="utf-8")
        self.orca.save()
        result = self.watch("due")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ctx_incident", result.stdout)
        self.assertIn("msg_incident", result.stdout)
        self.assertIn("hostFault", result.stdout)

    def test_usage_limit_wait_suppresses_before_reset_and_wakes_after(self):
        self.orca.worker("ctx_limit", worker_state="ready", dispatch_status="dispatched",
                         liveness="exited", updated_at=iso_ago(1200))
        future = iso_ago(-600)
        self.orca.message("msg_lim", "escalation", created_at=iso_ago(1200), read=0,
                          payload={"dispatchId": "ctx_limit", "failureKind": "usageLimitReached",
                                   "orcaContinues": True, "continuesAt": future, "resetsAt": future})
        self.assertEqual(self.watch("due").returncode, 1)
        past = iso_ago(600)
        self.orca.cfg["messages"][0]["payload"] = json.dumps({
            "dispatchId": "ctx_limit", "failureKind": "usageLimitReached",
            "orcaContinues": True, "continuesAt": past, "resetsAt": past})
        self.orca.save()
        result = self.watch("due")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ctx_limit", result.stdout)

    def test_usage_limit_still_suppresses_during_grace_after_reset(self):
        self.orca.worker("ctx_grace", worker_state="ready", dispatch_status="dispatched",
                         liveness="exited", updated_at=iso_ago(1200))
        just_passed = iso_ago(60)
        self.orca.message("msg_lim2", "escalation", created_at=iso_ago(1200), read=0,
                          payload={"dispatchId": "ctx_grace", "failureKind": "usageLimitReached",
                                   "resetsAt": just_passed})
        self.assertEqual(self.watch("due").returncode, 1)

    def test_hourly_repeat_limit_and_new_stop_within_hour(self):
        self.orca.worker("ctx_a", liveness="exited", updated_at=iso_ago(1200))
        first = self.watch("due")
        self.assertEqual(first.returncode, 0)
        self.assertIn("ctx_a", first.stdout)
        # Same stop within the hour does not wake again.
        self.assertEqual(self.watch("due").returncode, 1)
        # A different stop within that same hour still wakes.
        self.orca.worker("ctx_b", liveness="exited", updated_at=iso_ago(1200))
        second = self.watch("due")
        self.assertEqual(second.returncode, 0)
        self.assertIn("ctx_b", second.stdout)
        self.assertNotIn("ctx_a", second.stdout)
        # After an hour, ctx_a wakes again if still unresolved.
        saved = json.loads(self.state.read_text(encoding="utf-8"))
        saved["last_woken"]["exited:ctx_a"] = time.time() - 3700
        self.state.write_text(json.dumps(saved), encoding="utf-8")
        third = self.watch("due")
        self.assertEqual(third.returncode, 0)
        self.assertIn("ctx_a", third.stdout)

    def test_cli_failure_and_unexpected_output_wake_loudly(self):
        for mode in ["exit1", "bad_json", "not_ok", "bad_shape"]:
            self.orca.cfg["fail"] = mode
            self.orca.save()
            due = self.watch("due")
            self.assertEqual(due.returncode, 0, mode)
            self.assertIn("worker watch due:", due.stdout, mode)
            report = self.watch("report")
            self.assertEqual(report.returncode, 2, mode)
        self.orca.cfg["fail"] = None
        self.orca.cfg["scope"] = "bound"
        self.orca.save()
        due = self.watch("due")
        self.assertEqual(due.returncode, 0)
        self.assertIn("bound", due.stdout)

    def test_worker_list_pagination_is_followed(self):
        self.orca.worker("ctx_p2", liveness="exited", updated_at=iso_ago(1200))
        page2_worker = self.orca.cfg["workers"].pop()
        self.orca.cfg["pages"] = {
            "": {"ok": True, "result": {"workers": [], "page": {"hasMore": True, "nextCursor": "c2"},
                                        "scope": {"source": "all"}}},
            "c2": {"ok": True, "result": {"workers": [page2_worker], "page": {"hasMore": False, "nextCursor": None},
                                          "scope": {"source": "all"}}},
        }
        self.orca.save()
        result = self.watch("due")
        self.assertEqual(result.returncode, 0)
        self.assertIn("ctx_p2", result.stdout)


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
