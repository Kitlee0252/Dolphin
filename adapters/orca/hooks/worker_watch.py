#!/usr/bin/env python3
"""Read-only watch for silent worker stops and unread coordinator escalations.

Installed to <bot home>/.claude/hooks/worker_watch.py by adapters/orca/install.sh.

Usage:
  worker_watch.py due [--state FILE]
  worker_watch.py report

Reads only Orca CLI JSON commands (orchestration worker-list, worker-show, inbox)
across all Runs, ignoring any Run bound to the calling terminal. Never modifies
anything in Orca.

due     precheck for Orca's 10-minute automation: exit 0 and print findings when
        Dolphin should wake (an unsettled dispatch has had no live process for at
        least 5 minutes, a coordinator escalation/question/worker_done is still
        unread after 5 minutes, or the Orca CLI failed or returned unexpected
        data). Exit 1 when nothing is due. Skips live workers, settled workers
        (succeeded/done, stopped, released, or failed whose stop escalations are
        all read or that Orca marks as handedOnTo another dispatch), workers
        waiting for Dolphin's answer on a read question, and workers inside a
        usage-limit wait (until continuesAt or resetsAt plus 5 minutes). A stop
        escalation is resolved once its worker is live again; an unanswered question is resolved once replied; unread worker_done is
        due even for a settled dispatch. Each stop wakes at most once per hour
        until resolved; a different stop within that hour still wakes.
report  prints every current finding (no hourly throttle): exit 0 when healthy
        or findings are printed, exit 2 when the Orca CLI fails or returns
        unexpected data.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
DEFAULT_STATE = HOOKS_DIR.parent / "state" / "worker-watch.json"
GRACE_SECONDS = 300
REPEAT_SECONDS = 3600
WORKER_PAGE_LIMIT = 100
INBOX_LIMIT = 1000
CLI_TIMEOUT = 30

ORCA_FALLBACKS = (
    "/Applications/Orca.app/Contents/Resources/bin/orca",
    "/opt/homebrew/bin/orca",
    "/usr/local/bin/orca",
)
UNBOUND_ENV_VARS = (
    "ORCA_TERMINAL_HANDLE",
    "ORCA_AGENT_SESSION_ID",
    "ORCA_AGENT_SESSION_SPAWN_TOKEN",
    "ORCA_STRUCTURED_SESSION",
)

SETTLED_WORKER_STATES = {"succeeded", "stopped", "done", "completed"}
SETTLED_DISPATCH_STATUSES = {"completed", "done", "stopped", "cancelled", "canceled"}
SETTLED_TERMINAL_STATES = {"released"}
SETTLED_OUTCOMES = {"succeeded", "stopped"}
WATCHED_MESSAGE_TYPES = {"escalation", "question", "worker_done"}
STOP_REASONS = {"lost", "errored", "stopped", "finished"}
STOP_OUTCOMES = {"interruption", "failure"}


class WatchError(Exception):
    pass


def find_orca():
    found = shutil.which("orca")
    if found:
        return found
    env_cmd = os.environ.get("ORCA_CLI_COMMAND")
    if env_cmd and os.path.isfile(env_cmd) and os.access(env_cmd, os.X_OK):
        return env_cmd
    for candidate in ORCA_FALLBACKS:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise WatchError("orca CLI not found on PATH or known locations")


def orca_read(orca_bin, args):
    env = dict(os.environ)
    for var in UNBOUND_ENV_VARS:
        env.pop(var, None)
    try:
        done = subprocess.run([orca_bin, *args], capture_output=True, text=True, timeout=CLI_TIMEOUT, env=env)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise WatchError("orca %s failed: %s" % (" ".join(args), error))
    if done.returncode != 0:
        detail = (done.stderr or done.stdout).strip().splitlines()[:1]
        raise WatchError("orca %s exited %d%s" % (" ".join(args), done.returncode,
                                                  ": " + detail[0] if detail else ""))
    try:
        payload = json.loads(done.stdout)
    except ValueError as error:
        raise WatchError("orca %s returned invalid JSON: %s" % (" ".join(args), error))
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        code = ((payload.get("error") or {}).get("code") if isinstance(payload, dict) else None) or "unknown"
        raise WatchError("orca %s returned ok!=true (code=%s)" % (" ".join(args), code))
    result = payload.get("result")
    if not isinstance(result, dict):
        raise WatchError("orca %s returned unexpected result shape" % " ".join(args))
    return result


def fetch_workers(orca_bin):
    workers = []
    seen_cursors = set()
    cursor = None
    while True:
        args = ["orchestration", "worker-list", "--json", "--full", "--limit", str(WORKER_PAGE_LIMIT)]
        if cursor:
            args += ["--cursor", cursor]
        result = orca_read(orca_bin, args)
        scope = result.get("scope") or {}
        if scope.get("source") == "bound":
            raise WatchError("worker-list returned bound scope instead of all runs")
        rows = result.get("workers")
        if not isinstance(rows, list):
            raise WatchError("worker-list returned non-list workers")
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("dispatchId"), str) or not row["dispatchId"]:
                raise WatchError("worker-list returned worker row without dispatchId")
            workers.append(row)
        page = result.get("page") or {}
        if not page.get("hasMore"):
            break
        next_cursor = page.get("nextCursor")
        if not isinstance(next_cursor, str) or not next_cursor or next_cursor in seen_cursors:
            raise WatchError("worker-list pagination returned invalid nextCursor")
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    return workers


def fetch_inbox(orca_bin):
    result = orca_read(orca_bin, ["orchestration", "inbox", "--json", "--full", "--limit", str(INBOX_LIMIT)])
    messages = result.get("messages")
    if not isinstance(messages, list) or not all(isinstance(m, dict) for m in messages):
        raise WatchError("inbox returned unexpected messages list")
    return messages


def fetch_worker(orca_bin, dispatch_id):
    return orca_read(orca_bin, ["orchestration", "worker-show", "--dispatch", dispatch_id, "--json", "--full"])


def parse_time(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) / 1000.0 if value > 1e11 else float(value)
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    elif " " in text and "T" not in text:
        text = text.replace(" ", "T", 1)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def parse_payload(message):
    raw = message.get("payload")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}
    return {}


def message_dispatch_id(message, payload=None):
    data = payload if payload is not None else parse_payload(message)
    if isinstance(data.get("dispatchId"), str) and data["dispatchId"]:
        return data["dispatchId"]
    from_handle = message.get("from_handle") or ""
    if isinstance(from_handle, str) and from_handle.startswith("dispatch:"):
        return from_handle.split(":", 1)[1]
    return None


def is_coordinator_message(message):
    to_handle = message.get("to_handle") or ""
    return isinstance(to_handle, str) and to_handle.startswith("run:")


def is_handed_on(data):
    target = data.get("handedOnTo")
    return isinstance(target, str) and bool(target.strip())


def is_settled(row, escalations=()):
    proj = row.get("projection") or {}
    stage = proj.get("stage") or {}
    resource = proj.get("resource") or {}
    worker_state = row.get("workerState") or row.get("state") or stage.get("worker")
    dispatch_status = row.get("dispatchStatus") or stage.get("dispatch")
    terminal_state = row.get("terminalState") or resource.get("terminalState")
    outcome = proj.get("outcome") or row.get("outcome")
    resource_state = resource.get("state")
    if (
        worker_state in SETTLED_WORKER_STATES
        or dispatch_status in SETTLED_DISPATCH_STATUSES
        or terminal_state in SETTLED_TERMINAL_STATES
        or outcome in SETTLED_OUTCOMES
        or resource_state == "released"
    ):
        return True
    if (worker_state == "failed" or outcome == "failed") and (
        (escalations and all(m.get("read") for m in escalations))
        or is_handed_on(row)
    ):
        return True
    return False


def is_stop_escalation(message, payload):
    if payload.get("approval") or payload.get("stopReason") == "needs-input" or payload.get("modelWait"):
        return False
    if payload.get("failureKind"):
        return True
    if payload.get("stopReason") in STOP_REASONS:
        return True
    if payload.get("turnOutcome") in STOP_OUTCOMES:
        return True
    subject = (message.get("subject") or "").lower()
    return "stopped" in subject or "lost" in subject


def liveness_verdict(row, shown=None):
    if shown:
        obs_status = (shown.get("observation") or {}).get("status")
        if obs_status == "live":
            return "live"
        verdict = ((shown.get("projection") or {}).get("liveness") or {}).get("verdict")
        if isinstance(verdict, str) and verdict:
            return verdict
    proj_liveness = (row.get("projection") or {}).get("liveness")
    if isinstance(proj_liveness, dict):
        verdict = proj_liveness.get("verdict")
        if isinstance(verdict, str) and verdict:
            return verdict
    if isinstance(row.get("liveness"), str):
        return row["liveness"]
    return "unknown"


def sort_key_time(message):
    ts = parse_time(message.get("created_at")) or parse_time(message.get("delivered_at")) or 0.0
    seq = message.get("sequence") or 0
    return (ts, seq if isinstance(seq, (int, float)) else 0)


def replied_thread_ids(messages):
    replied = set()
    for msg in messages:
        thread = msg.get("thread_id")
        if thread and msg.get("id") != thread:
            replied.add(thread)
    return replied


def waiting_for_answer(dispatch_id, messages, replied_threads):
    for msg in messages:
        if msg.get("type") != "question" or not is_coordinator_message(msg):
            continue
        if message_dispatch_id(msg) != dispatch_id:
            continue
        # Only skip when Dolphin has already read the question; unread ones still wake.
        if msg.get("read") and msg.get("id") not in replied_threads:
            return True
    return False


def usage_limit_resume_at(escalations_for_dispatch):
    if not escalations_for_dispatch:
        return None
    latest = max(escalations_for_dispatch, key=sort_key_time)
    payload = parse_payload(latest)
    if payload.get("orcaContinues") is False:
        return None
    if payload.get("failureKind") != "usageLimitReached" and not (
        payload.get("continuesAt") or payload.get("resetsAt")
    ):
        return None
    resume_ts = parse_time(payload.get("continuesAt")) or parse_time(payload.get("resetsAt"))
    return resume_ts


def non_live_since(dispatch_id, row, shown, escalations, first_seen, now):
    seen = first_seen.get(dispatch_id)
    if seen is None:
        first_seen[dispatch_id] = now
        seen = now
    else:
        seen = float(seen)
    candidates = []
    sources = [row.get("projection") or {}]
    if shown:
        sources.append(shown.get("projection") or {})
        dispatch = shown.get("dispatch") or {}
        worker = shown.get("worker") or {}
        for val in (dispatch.get("completedAt"), dispatch.get("progressUpdatedAt"),
                    dispatch.get("lastHeartbeatAt"), worker.get("updatedAt")):
            candidates.append(parse_time(val))
    for proj in sources:
        candidates.append(parse_time((proj.get("liveness") or {}).get("observedAt")))
        candidates.append(parse_time((proj.get("evidence") or {}).get("lastObservedAt")))
    for msg in escalations:
        candidates.append(parse_time(msg.get("delivered_at")))
        candidates.append(parse_time(msg.get("created_at")))
    valid = [ts for ts in candidates if ts is not None and ts <= now]
    if not valid:
        return seen
    # Never let a refreshed observedAt keep resetting the dead-worker clock past first_seen.
    return min(seen, max(valid))


def inspect_state(orca_bin, now, first_seen):
    workers = fetch_workers(orca_bin)
    messages = fetch_inbox(orca_bin)
    worker_by_id = {w["dispatchId"]: w for w in workers}
    replied_threads = replied_thread_ids(messages)

    escalations_by_dispatch = {}
    for msg in messages:
        if msg.get("type") != "escalation" or not is_coordinator_message(msg):
            continue
        dispatch_id = message_dispatch_id(msg)
        if dispatch_id:
            escalations_by_dispatch.setdefault(dispatch_id, []).append(msg)

    findings = []
    active_non_live = set()
    settled_by_show = set()

    for row in workers:
        dispatch_id = row["dispatchId"]
        escs = escalations_by_dispatch.get(dispatch_id, [])
        if is_settled(row, escs):
            continue
        verdict = liveness_verdict(row)
        resume_ts = usage_limit_resume_at(escs)
        if resume_ts is not None and now < resume_ts + GRACE_SECONDS:
            continue
        if verdict == "live":
            continue
        shown = fetch_worker(orca_bin, dispatch_id)
        if (
            is_settled(shown, escs)
            or is_settled(shown.get("projection") or {}, escs)
            or is_settled(shown.get("worker") or {}, escs)
        ):
            settled_by_show.add(dispatch_id)
            continue
        verdict = liveness_verdict(row, shown)
        if verdict == "live":
            continue
        if waiting_for_answer(dispatch_id, messages, replied_threads):
            continue
        active_non_live.add(dispatch_id)
        since = non_live_since(dispatch_id, row, shown, escs, first_seen, now)
        age = int(now - since)
        if age >= GRACE_SECONDS:
            stage = (shown.get("projection") or {}).get("stage") or (row.get("projection") or {}).get("stage") or {}
            detail = stage.get("detail") or (shown.get("worker") or {}).get("stage") or verdict
            findings.append((
                "exited:%s" % dispatch_id,
                "dispatch %s (task=%s run=%s) not live (liveness=%s stage=%s) for %ds"
                % (dispatch_id, row.get("taskId") or "?", row.get("runId") or "?", verdict, detail, age),
            ))

    for stale_id in list(first_seen):
        if stale_id not in active_non_live:
            del first_seen[stale_id]

    for msg in messages:
        msg_type = msg.get("type")
        if msg_type not in WATCHED_MESSAGE_TYPES or not is_coordinator_message(msg):
            continue
        if msg.get("read"):
            continue
        msg_ts = parse_time(msg.get("delivered_at")) or parse_time(msg.get("created_at"))
        age = GRACE_SECONDS if msg_ts is None else int(now - msg_ts)
        if age < GRACE_SECONDS:
            continue
        payload = parse_payload(msg)
        dispatch_id = message_dispatch_id(msg, payload) or "unknown"
        msg_id = msg.get("id") or "unknown"
        row = worker_by_id.get(dispatch_id)
        escs = escalations_by_dispatch.get(dispatch_id, [])

        if msg_type == "worker_done":
            findings.append((
                "worker_done:%s" % msg_id,
                "unread worker_done %s for dispatch %s after %ds" % (msg_id, dispatch_id, age),
            ))
            continue

        if msg_type == "question":
            if msg_id in replied_threads:
                continue
            if dispatch_id in settled_by_show or (row is not None and is_settled(row, escs)):
                continue
            findings.append((
                "question:%s" % msg_id,
                "unread question %s for dispatch %s after %ds" % (msg_id, dispatch_id, age),
            ))
            continue

        # escalation
        if dispatch_id in settled_by_show or (row is not None and is_settled(row, escs)):
            continue
        stop_esc = is_stop_escalation(msg, payload)
        if row is not None and liveness_verdict(row) == "live" and stop_esc:
            continue
        resume_ts = usage_limit_resume_at(escs)
        if stop_esc and resume_ts is not None and now < resume_ts + GRACE_SECONDS:
            continue
        kind = payload.get("failureKind") or payload.get("stopReason") or "escalation"
        findings.append((
            "escalation:%s" % msg_id,
            "unread escalation %s for dispatch %s (kind=%s) after %ds"
            % (msg_id, dispatch_id, kind, age),
        ))

    return workers, findings


def load_state(state_path):
    if not state_path.exists():
        return {}, {}
    data = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("state root must be a JSON object")
    last_woken = data.get("last_woken", {})
    first_seen = data.get("first_seen_non_live", {})
    if not isinstance(last_woken, dict) or not isinstance(first_seen, dict):
        raise ValueError("state fields must be objects")
    return dict(last_woken), dict(first_seen)


def save_state(state_path, last_woken, first_seen):
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps({"last_woken": last_woken, "first_seen_non_live": first_seen},
                   indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def run_report():
    try:
        orca_bin = find_orca()
        workers, findings = inspect_state(orca_bin, time.time(), {})
    except WatchError as error:
        print("worker watch error: %s" % error, file=sys.stderr)
        return 2
    if not findings:
        print("worker watch ok: %d workers checked, no attention needed" % len(workers))
        return 0
    for _, text in findings:
        print("worker watch: " + text)
    return 0


def run_due(state_path):
    now = time.time()
    try:
        last_woken, first_seen = load_state(state_path)
    except (OSError, ValueError) as error:
        print("worker watch due: unreadable state %s (%s)" % (state_path, error))
        return 0
    try:
        orca_bin = find_orca()
        workers, findings = inspect_state(orca_bin, now, first_seen)
    except WatchError as error:
        print("worker watch due: %s" % error)
        return 0

    current_keys = {key for key, _ in findings}
    # Clear resolved stops so a later stop on the same dispatch wakes right away.
    for key in list(last_woken):
        if key not in current_keys:
            del last_woken[key]

    to_wake = []
    for key, text in findings:
        prev = last_woken.get(key)
        if prev is None or now - float(prev) >= REPEAT_SECONDS:
            to_wake.append((key, text))
            last_woken[key] = now

    # Print before saving so a failed save can repeat a wake but never swallow one.
    for _, text in to_wake:
        print("worker watch due: " + text)
    try:
        save_state(state_path, last_woken, first_seen)
    except OSError as error:
        print("worker watch due: could not save state %s (%s)" % (state_path, error))
        return 0
    if to_wake:
        return 0
    print("worker watch not due: %d workers checked, %d suppressed" % (len(workers), len(findings)))
    return 1


def main(argv):
    if not argv or argv[0] not in ("due", "report"):
        print("usage: worker_watch.py due [--state FILE] | report", file=sys.stderr)
        return 2
    mode = argv[0]
    rest = argv[1:]
    if mode == "report":
        if rest:
            print("usage: worker_watch.py report", file=sys.stderr)
            return 2
        return run_report()
    state_path = DEFAULT_STATE
    if rest:
        if len(rest) != 2 or rest[0] != "--state":
            print("usage: worker_watch.py due [--state FILE]", file=sys.stderr)
            return 2
        state_path = Path(rest[1])
    return run_due(state_path)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
