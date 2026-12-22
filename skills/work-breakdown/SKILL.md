---
name: work-breakdown
description: >
  Use when you lead a study and hand work to sub-agents (a CFD lead and its cfd_worker pool, or any team): before
  the first worker delegation and whenever a phase needs worker work. How to cut a phase into worker tasks that are
  neither tiny nor hours long, which run in parallel and which in sequence, the work-order brief, a fixed worker pool
  with lanes, disjoint outputs, the task board (tasks.md), waiting, failures and early returns, and closing a phase.
  Any domain: this file is the method; references/cfd.md is the CFD task catalogue with worked compositions.
triggers: ["/work-breakdown", "work breakdown", "break the work", "split the work", "worker tasks", "work order", "worker pool", "parallel workers", "task board", "tasks.md", "delegate to workers"]
version: 1.1.0
---
# work-breakdown — one task per worker, cut at the right places

A sub-agent runs inside `delegate`, which is **blocking**: while it works you cannot read or answer anyone, and
nobody can watch its steps. So you own the study's long arc — its phases, its waiting, the person — and a worker
gets **one task**: a bounded piece that returns with files and a short report. A task is neither a single command
(the briefing would cost more than the work) nor a whole phase that runs for hours unseen.

## 1. Where to cut

Cut where at least one holds:
1. **A long wait** — a cluster job that will not end inside the task's time box: one task submits it, a later
   task collects it.
2. **A dependency** — the next piece needs this piece's output, checked first.
3. **A decision point** — you or the person must decide (which production mesh, accept the anchor, an approval
   point the task names).
4. **A different skill set** — authoring a case, judging convergence and building an evaluator need different
   skills and a different frame of mind.
5. **Independent items that each need judgment** — reviewing different cases, triaging different failures: these
   go to several workers in parallel.

Do not cut where:
- consecutive steps share their context and fit the box (submit a short job, wait, collect and judge it; a short
  sequence of library commands);
- many items need the same command and no per-item judgment — that is ONE task submitting ONE cluster array, not
  many workers;
- you can do it yourself in a step or two (read a report, run a gate on existing files, answer a status question).

**Size:** about 20–60 minutes of worker work; the time box (including any waiting) at most 60 minutes, shorter
when you can. Below ~10 minutes the briefing outweighs the work. **Self-test:** if you cannot name one done-check
for a task, it is too vague (split it) or it is not a worker task.

The task text's steps and approval points come first and are kept, in order, never skipped or merged; inside them,
and where the task gives none, take the steps from the plan (`plan.steps`), else from this method.

## 2. The work order (every brief)

```
TASK <id> (<lane>, phase <PHASE>; closes: the phase | its per-case files for <cases> | nothing)
Goal:        <one sentence>
Skills:      /<skill> /<skill>   (worker tasks: the step skills this task follows, from references/<team>.md: usually two or three)
Inputs:      <paths on the cluster / in the study: case dirs, plan, contract, earlier task outputs>
May:         <read only | edit its own copy under <path> | submit jobs>   (never another task's paths)
Produce:     <files under STUDY_ROOT, exactly>; as it goes: notes/<id>.md and progress.log lines tagged <id>
             (the library commands add their own lines, tagged `-`)
Done-check:  <the gate row or command you will run on those files>
Instructions: <each instruction from a person that bears on the task, verbatim, as `board.py open` lists them>
Time box:    <the line `board.py open` printed>
Report:      first line `TASK <id>: <status>`, in the status words its prompt lists (a worker: done|partial|failed|
             handed-off; any role: NEEDS_INFO, the question you relay);
             then outputs, job ids (with the expected end when handed off), suggested next tasks — about 15 lines
```
The `Skills:` line is for worker tasks only: the CFD team's architect, analyst and judge get none (their prompts open
each step's skill). The slash names inject those skills into the sub-agent's message, once per member: what a
member's first brief injects the engine keeps for its whole life (a later brief's is condensed away), so name the
skills this task's steps need and no others (`cfd-worker-workflow` and `cfd-study-record` have no trigger: the worker
opens them itself). A skill already injected for this member is not injected again, even if named again: write
`open skill <name>` in that brief instead. A path or a bare word in the brief that contains a skill's trigger
injects that skill too.
A task that builds on an earlier phase names it in `Inputs:`, and that phase's `phases/<phase>_result.json` exists
before you delegate (a CFD worker's `require-phase` stops without it): a phase you close yourself, such as the plan
after its check, you record as you close it (`campaign_lib.py phase-result <STUDY_ROOT> <phase> --json '{"producer":
"<you>", ...}'`).
Write each brief so it stands alone: a reused worker's memory of earlier tasks is summarized and may be stale; the
files are the authority. Take the TASK and time-box lines from `board.py open` (in the `task-board` skill
directory): `board.py open <tasks.md> <id> --member <member id> --box <min> --time-left <seconds>
[--phase P --goal G --depends D --done-check C] [--continues <old id>]` refuses a box over 60 minutes, cuts it to your
turn's ceiling minus 20 minutes (`--time-left`: the seconds the `<runtime_status>` note shows as "Estimated host
wait timeout remaining"; without the note, `--turn-start <your turn's start>`), marks the row `running (return by
<UTC>)` and prints the instructions to quote.

## 3. Waves: parallel and sequential

- **A wave** is one `delegate` call with up to 8 workers; it returns when the slowest is done, so give the tasks of
  a wave similar sizes. Dependent tasks go in later waves.
- **Arrays before workers.** Same command over many items → one worker, one array. Several workers only when each
  item needs its own thinking.
- **Disjoint outputs.** Tasks in one wave write only their own paths (their case folders, their per-case files). A
  shared record that several tasks write goes through a locked merge (a CFD study's run manifest: `campaign_lib.py
  manifest-merge`, skill `cfd-run-manifest`), since a read-modify-write by two tasks at once loses one of them; an
  append-only results file (`results_db.jsonl`) is written by one task at a time (the campaign lane, or one baseline
  or collect task). Only you write STATE.json, AGENTS.md and tasks.md, and only you commit (one committer, so parallel
  workers never collide in git); a worker copies its products into the study's repo copy before it reports.
- **Exclusive lanes.** Work that holds a study-wide lock (a campaign's batches: one batch in flight per study) is
  strictly sequential, in one lane.

## 4. The worker pool and its lanes

`delegate` keeps every spawned sub-agent for the whole session, with its conversation, and a session can hold only
a limited number of sub-agents, counting every role it spawns (the runtime sets the limit; a `spawn` past it is
refused and names the maximum). So spawn a **small fixed pool once** and give its members task after task; never
spawn per task. `spawn` and `delegate` are the two commands of the `delegate` tool, for example:
```
{"command": "spawn", "ids": ["w_cases_a", "w_cases_b"], "agent_types": ["<team worker>", "<team worker>"]}
{"command": "delegate", "tasks": {"w_cases_a": "<work order>", "w_cases_b": "<work order>"}}
```
The first spawns the pool under ids you choose, each with the team's worker agent type (a CFD lead: `cfd_worker`);
each later `delegate` call is one wave (§3).

Give each pool member a **lane** — a family of work it keeps across tasks, so its context helps: a case lane for a
group of cases, a verification lane, one campaign lane, a triage lane when failures come. Default: 3–5 case lanes
while cases are being checked or built, one campaign lane, at most 8 in all (fewer when `spawn` names a lower
maximum: leave room for the other sub-agents you will spawn). Record each member's id in tasks.md (the lane column)
and, as you spawn, in your own log, since a member has no row before its first task. A condensation leaves the pool
in place: delegate to those ids, and spawn again only the ids `delegate` names missing. After an agent-server restart
the pool is gone (`delegate` then names the missing ids): spawn them again under the same ids and continue from
tasks.md and the files.

## 5. The task board

`tasks.md` in your study's repo checkout (you commit it; it is not on the cluster), written only by you and only
through `board.py`, holds three things:

```
## Instructions from people   - I<n> <UTC> <who> (<link>): "<verbatim>" — supersedes: "<clause>"
## Open questions             - Q<n> <UTC> to <who> (<link>): "<question>" — OPEN | answered <UTC> (<link>)
| id | phase | lane | goal | depends on | status | outputs / job ids | done-check |
```
- **Instructions**: `board.py instruction <tasks.md> --from <who> --link <comment> --text-file -
  [--supersedes '<issue or plan clause>']`, the moment you read one, with the text verbatim on standard input from a
  quoted here-document (`<<'EOF'` … `EOF`: quotes and `$` stay as written). A later instruction overrides the issue text, the
  plan and earlier instructions where they differ; your memory of the conversation is condensed, the board is not.
- **Questions**: `board.py ask <tasks.md> --to <who> --link <your comment> --text-file -`; the reply:
  `board.py answer <tasks.md> Q<n> --link <their comment> --text-file -` (`--from <who>` when someone else answers),
  which also records it as an instruction carrying its question (a go-ahead given once is never asked for again).
- **Tasks**: `board.py open` (above) marks a row running; `board.py close <tasks.md> <id> <status> [--outputs O]`
  records the result. Status is `planned`, `running (return by <UTC>)`, `done`, `partial`, `partial (no report)`,
  `failed` or `handed-off (job <id>)`.

`board.py show <tasks.md>` prints the instructions, the open questions and the tasks not done: run it at the start of
every turn. Before each `delegate` call, open the wave's tasks and commit tasks.md, with the previous wave's rows
closed (that wave's study files may go in the same commit), and push it. When a push is not possible (a read-only
remote, a sandbox), keep the commit and say so in your next comment to the person; a person's instruction about
commits or pushes overrides this. The board is how the person sees the plan and where it stands without asking;
`progress.log` (one line per finished piece, appended by workers and by the library commands, on the cluster) shows
the pieces of a task still running.

## 6. After each wave

1. Run each task's done-check on its files (the wave's checks together in one command where you can); do not take
   a report's word.
2. Close each task's row (`board.py close`) and update AGENTS.md.
3. A task that returned **partial** with suggested next tasks: accept, adjust or merge them, then plan the next wave.
   A partial that only ran out of its time box is continued by the same member in the next wave, together with any
   other ready tasks, unless its report shows a problem or a decision (its context helps; the files stay the
   authority): long work runs as about-hour steps that each end in a report, never as one blind block. Open it with
   `--continues <old id>`: the board warns when the member differs.
4. A **failed** task gets a triage task (its own lane); at most two triage attempts per failure, then the Ask rule.
   A failure never holds back independent tasks.
5. **A cut-off task:** a return that reads "No response from sub-agent" or "ERROR: Sub-agent … failed", or whose
   first line does not name this task's id (a reused member cut off mid-task returns its previous report). Its files
   survive. Run its done-check on what exists (to see what is missing), check the job ids its `progress.log` lines
   name (its own, tagged with its id, and the library commands' lines tagged `-` since it was opened), read those lines and `notes/<id>.md`, mark it `partial (no report)`, and brief a continuation (a new id; its
   inputs name the old id's notes and lines) that starts after the last finished piece; never re-run a finished
   piece. A second cut on the same piece is a failure (item 4). After an ERROR, brief the continuation to the same member (its memory
   may hold steps not yet logged); spawn that id again only when `delegate` names it missing or the continuation errors too
   (the spawn replaces its conversation; the files are its memory). A row still `running` at the start of a turn (a restart or
   a cut of your own turn ended the wave without any report) is handled the same way. The cut costs at most the piece
   in hand, because the worker writes as it goes.

## 7. Waiting and closing a phase

- Nobody can reach you while a wave runs: a person's message waits until `delegate` returns. Answer it (and a
  question that started the turn) before the next wave, and chain on only if it leaves the plan unchanged.
- The worker waits for a job only when it ends inside the task's time box; otherwise the task returns the job id
  (`handed-off`, with its expected end) and a later task collects it. You wait for a handed-off job yourself only when
  its expected end plus the collect task's box plus 20 minutes fits in your turn, with a bounded wait on the queue
  that returns when the job ends and prints the time (on Slurm: `timeout 240 bash -c 'while squeue -h -j <ids> | grep
  -q .; do sleep 60; done'; date -u`, repeated). Each check is one tool call of at most 4 minutes; a message that
  arrives during one reaches you when that call returns, so answer it before the next check. Stop waiting while the
  job is still pending or when its end slips past that. Never brief a sub-agent to wait past its time box: nobody
  could reach you. Otherwise end the turn: the study waits for the person's next message (nothing wakes a session
  when a job ends).
- Name in the brief the task that **closes the phase**: it writes the phase's result file and runs the phase's gate
  (a phase with per-case files, such as BUILD, closes case by case: each case lane writes its own; a CFD baseline
  task writes `phases/baseline_result.json`, references/cfd.md B2). Advance STATE.json only after that task's
  done-check passes and you have read the result file, and for a per-case phase only when every case's has.

## Domain catalogues

`references/cfd.md` — the CFD worker task families (case readiness, runs, verification, campaign, scoring,
diagnosis, handoffs), each with its skills, done-checks and parallel shape, and the compositions for the common
task shapes. Another team adds its own `references/<team>.md`.
