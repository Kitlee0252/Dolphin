#!/usr/bin/env python3
"""Continue Dolphin's turn after it ended on an API error (Claude Code StopFailure).

Installed to <bot home>/.claude/hooks/ and registered under StopFailure with
"asyncRewake": true: exit 2 wakes the session with stderr as its next prompt.

  - A lost connection or server error (error "unknown" or "server_error") wakes
    Dolphin to continue from where it stopped.
  - A quota or rate limit ("rate_limit") waits QUOTA_WAIT first; if the limit
    still holds, that turn fails again and this hook runs again.
  - Errors a person must fix (sign-in, billing, bad request, model) never wake.
  - Storm bound, as in FirstMate: one wake per COOLDOWN window. A firing inside
    the window waits out the rest and then wakes; it is delayed, never dropped,
    because after an error end it is the only thing that brings Dolphin back.
"""
import json
import os
import sys
import time
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
LAST_WAKE = HOOKS_DIR.parent / "state" / "last-error-wake"
COOLDOWN = int(os.environ.get("DOLPHIN_RESUME_COOLDOWN", "300"))
QUOTA_WAIT = int(os.environ.get("DOLPHIN_QUOTA_WAIT", "600"))
RESUMABLE = {"unknown", "server_error", "rate_limit"}


def cooldown_left():
    if not LAST_WAKE.exists():
        return 0
    return max(0, LAST_WAKE.stat().st_mtime + COOLDOWN - time.time())


def wake_message(error, waited):
    if error == "rate_limit":
        cause = "额度或限流用完（已等 %d 分钟）" % (waited // 60)
    else:
        cause = "API 错误或断线（%s）" % error
    return (
        "海豚上一轮因%s中断，这是自动续接。先核对已经做完的部分（事项、回执、文件、worker 状态），"
        "再从断点继续原来的任务；不重做已完成的写操作。没有未完成的任务就一句话说明后停下。" % cause
    )


def main():
    try:
        event = json.loads(sys.stdin.read())
    except ValueError:
        print("resume_after_error: unreadable hook input", file=sys.stderr)
        return 1
    error = event.get("error")
    if error not in RESUMABLE:
        return 0
    wait = cooldown_left()
    if error == "rate_limit":
        wait = max(wait, QUOTA_WAIT)
    time.sleep(wait)
    LAST_WAKE.parent.mkdir(parents=True, exist_ok=True)
    LAST_WAKE.touch()
    print(wake_message(error, int(wait)), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
