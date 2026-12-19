#!/usr/bin/env python3
"""Check a worker's done claim against the live forge and repo, read-only.

A worker's word is never the evidence: these checks read the PR or the branch
itself and test the exact commit the worker named.

Usage:
  done_check.py pr URL --head SHA [--checks required|optional]
      ready for the merge decision: PR open, not a draft, its head is SHA,
      no check failing or pending; with 'required' (the default) at least one check.
  done_check.py branch REPO BRANCH --head SHA
      local-only ready: BRANCH's tip in REPO is SHA.
  done_check.py landed 'PR URL' | 'SHA on BRANCH in REPO'
      landed: the PR is merged, or SHA is on BRANCH in REPO.

Exit 0 and print one 'ok: ...' line when the claim holds; exit 1 and print one
problem per line otherwise. A failed read is a failure, never a pass.
Platform-neutral: only git and the GitHub CLI (gh).
"""
import json
import re
import subprocess
import sys

PR_URL = re.compile(r"^https://\S+/pull/\d+$")
LANDED_COMMIT = re.compile(r"^([0-9a-fA-F]{7,40}) on (\S+) in (.+)$")
GREEN = {"SUCCESS", "NEUTRAL", "SKIPPED"}


def run(args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, "", str(error)
    return result.returncode, result.stdout, result.stderr


def same_commit(actual, claimed):
    claimed = claimed.lower()
    return len(claimed) >= 7 and actual.lower().startswith(claimed)


def read_pr(url):
    """Return (pr, problem): the PR's state from the forge, or why it could not be read."""
    code, out, err = run(["gh", "pr", "view", url, "--json", "url,state,isDraft,headRefOid,statusCheckRollup"])
    if code != 0:
        return None, "could not read %s with gh: %s" % (url, (err or out).strip() or "exit %d" % code)
    try:
        return json.loads(out), None
    except ValueError:
        return None, "gh returned unreadable output for %s" % url


def check_states(rollup):
    """Sort the PR's checks into failing and pending names."""
    failing, pending = [], []
    for check in rollup:
        if "conclusion" in check or check.get("__typename") == "CheckRun":
            name = check.get("name") or "?"
            if check.get("status") != "COMPLETED":
                pending.append(name)
            elif check.get("conclusion") not in GREEN:
                failing.append(name)
        else:
            name = check.get("context") or "?"
            state = check.get("state")
            if state in ("PENDING", "EXPECTED"):
                pending.append(name)
            elif state != "SUCCESS":
                failing.append(name)
    return failing, pending


def check_pr(url, head, checks="required"):
    pr, problem = read_pr(url)
    if problem:
        return [problem], ""
    problems = []
    if pr.get("state") != "OPEN":
        problems.append("PR is %s, not OPEN" % pr.get("state"))
    if pr.get("isDraft") is not False:
        problems.append("PR is a draft")
    actual = pr.get("headRefOid") or ""
    if not same_commit(actual, head):
        problems.append("PR head is %s, not the claimed head %s" % (actual[:12] or "unknown", head))
    rollup = pr.get("statusCheckRollup") or []
    failing, pending = check_states(rollup)
    if failing:
        problems.append("failing checks: %s" % ", ".join(failing))
    if pending:
        problems.append("pending checks: %s" % ", ".join(pending))
    if not rollup and checks == "required":
        problems.append("no checks reported on the PR")
    return problems, "PR %s open, not a draft, head %s, %d checks green" % (url, actual[:12], len(rollup))


def check_branch(repo, branch, head):
    code, out, err = run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", "refs/heads/%s^{commit}" % branch])
    if code != 0:
        return ["branch %s not found in %s %s" % (branch, repo, err.strip())], ""
    tip = out.strip()
    if not same_commit(tip, head):
        return ["branch %s tip is %s, not the claimed head %s" % (branch, tip[:12], head)], ""
    return [], "branch %s in %s has tip %s" % (branch, repo, tip[:12])


def check_landed(claim):
    claim = claim.strip()
    if PR_URL.match(claim):
        pr, problem = read_pr(claim)
        if problem:
            return [problem], ""
        if pr.get("state") != "MERGED":
            return ["PR %s is %s, not MERGED" % (claim, pr.get("state"))], ""
        return [], "PR %s is merged" % claim
    match = LANDED_COMMIT.match(claim)
    if not match:
        return ["cannot read the landing claim '%s': use 'PR URL' or 'SHA on BRANCH in REPO'" % claim], ""
    sha, branch, repo = match.groups()
    code, _, err = run(["git", "-C", repo.strip(), "merge-base", "--is-ancestor", sha, "refs/heads/%s" % branch])
    if code == 1:
        return ["commit %s is not on %s in %s" % (sha, branch, repo)], ""
    if code != 0:
        return ["could not check commit %s on %s in %s: %s" % (sha, branch, repo, err.strip())], ""
    return [], "commit %s is on %s in %s" % (sha, branch, repo)


def option(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 < len(args):
            value = args[i + 1]
            del args[i:i + 2]
            return value
    return default


def main(argv):
    args = list(argv)
    usage = "usage: done_check.py pr URL --head SHA [--checks required|optional] | branch REPO BRANCH --head SHA | landed CLAIM"
    if not args:
        print(usage)
        return 2
    mode = args.pop(0)
    head = option(args, "--head")
    checks = option(args, "--checks", "required")
    if mode == "pr" and len(args) == 1 and head and checks in ("required", "optional"):
        problems, summary = check_pr(args[0], head, checks)
    elif mode == "branch" and len(args) == 2 and head:
        problems, summary = check_branch(args[0], args[1], head)
    elif mode == "landed" and len(args) == 1:
        problems, summary = check_landed(args[0])
    else:
        print(usage)
        return 2
    if problems:
        for problem in problems:
            print(problem)
        return 1
    print("ok: " + summary)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
