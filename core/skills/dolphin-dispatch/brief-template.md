# <Short task title>

Item: #<n>

## Captain's intent

<The captain's own words for this task, quoted verbatim with the date. Never paraphrase, never widen. Later captain words are appended here with their dates.>

## Dolphin spec

The captain's words above outrank everything in this spec, including Goal.
Before starting, state in your own words what a correct result looks like. If the captain's words allow two readings that lead to different results, ask Dolphin with an example of each; otherwise go on without waiting.

Kind: <ship | scout | ops>
Project: <project or domain, from data/projects.md>
Goal: <what must be true when this is done, in one or two sentences>
Deliverable: <ship: the change and its PR or landed commit; scout: a self-contained report; ops: the draft or result named here>
Done means: <the observable check that proves the deliverable, with the command or page that shows it>
Delivery: <no-mistakes | direct-PR | local-only | report-only | draft-only | send-allowed>
Autonomy: <what the worker decides alone; what must come back to Dolphin as a question>
Boundaries: <what the worker must never do in this task: e.g. no merge, no production data, no outward send, no secrets printed>

Stop only processes you started, by PID; never run pkill or killall.

<For a ship brief with code delivery, paste the captain's coding principles block from data/coding-principles.md here verbatim.>

## Definition of done

<For a ship brief: copy the section for this Delivery from definition-of-done.md in this skill's directory, verbatim, without its heading. Other kinds: delete this section.>

## Report

- Report through Orca when done (worker_done); ask Dolphin through Orca when blocked. Never contact the captain directly.
- Open the report with your statement of a correct result; a ship report keeps the first line and `Head:` line its Definition of done requires, and the statement follows them.
- The final report must stand alone: what changed or what was found, evidence for every claim as the exact command and its verbatim output, anything unverified marked UNVERIFIED, failed reads reported as failures, never as empty or passing.
- Dolphin re-checks every claim in your report mechanically before relaying it; a claim that does not hold sends the task back.
- New requirements discovered mid-task come back as a question or a follow-up suggestion; they are not added to this task.
