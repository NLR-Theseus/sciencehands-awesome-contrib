---
name: task-board
description: >
  Use this before a push (board.py commit-check), and to keep a task board or a record of what people said: open and
  close tasks with return-by times from the clock, record people's instructions and open questions. Any role, any
  domain; it runs in your sandbox, never on the cluster.
triggers: ["/task-board", "board.py", "commit-check"]
version: 1.0.0
---
# task-board — the task board and the commit check (`board.py`), for every role

`board.py` in this directory keeps `tasks.md` (a lead's task board; any owner's record of what people said) and
checks a push before it happens; it runs in your sandbox, never on the cluster. Run `python3 board.py --help`; its
header lists every command. The ones agents use:
- `open <tasks.md> <id> --member <id> --box <min> [--time-left <seconds> | --turn-start <UTC>] [--continues <old id>]`
  — the brief's TASK and time-box lines from the clock (a box over 60 minutes is refused; `--time-left` is what the
  `<runtime_status>` note shows as "Estimated host wait timeout remaining", and the box is cut to fit the turn), the row marked running, and every standing
  instruction from a person, to quote in the brief. `close <tasks.md> <id> <status>` records the result.
- `instruction <tasks.md> --from <who> --link <comment> --text-file - [--supersedes '<clause>']`, the text verbatim on
  standard input from a quoted here-document (`<<'EOF'`: quotes and `$` stay as written); `ask` and `answer` for a
  question waiting on a person (the reply becomes an instruction carrying its question; `--from` when someone else
  replies); `show <tasks.md>` for the instructions, open questions and tasks not done.
- `commit-check <repo>` before a push: FAILs on a file over 5 MB or more than 100 000 added lines (bulk outputs:
  meshes, fields, checkpoints, full logs); commit the recipe, a summary, a log's tail and the bulk file's `sha256sum`.

The study record's other files (skill reads, handoffs, approvals, STATE.json, the lockbox) are written with
`campaign_lib.py` (skill `cfd-campaign-lib`); what each holds is the study record spec (skill `cfd-study-record`).
