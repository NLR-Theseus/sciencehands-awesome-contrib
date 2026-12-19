---
name: hpc-health
description: >
  Use before the first batch job on a cluster (new, unverified, or not yet used in this run) and whenever a job
  fails, dies within seconds, ends early, waits too long or costs more than planned. A preflight of cheap checks
  that catch the usual setup failures before a production job; a triage order for a job that went wrong (the
  scheduler's record, then the job's own output, then one fix tested small); a table of common cluster problems
  with one check each; how to share the cluster with other people; and what to ask a person. Any domain, any
  Slurm site: the site's own facts stay in its site table. An error inside the program itself (a solver FATAL, a
  NaN) belongs to that program's triage skill.
triggers: ["/hpc-health", "sacct", "squeue", "scontrol", "qos", "preflight", "NODE_FAIL", "OUT_OF_MEMORY", "job failed", "new cluster"]
version: 1.0.0
---
# hpc-health — catch cluster problems cheaply, and read a failure before changing anything

## The one rule
**A job that fails before the program prints anything is a setup problem until shown otherwise.** Read what the
scheduler and the job wrote, find the one wrong element, and test the fix with the smallest job that shows it; then
go back to full size. Redesigning the scripts, the plan or the science comes after that, not before. For example, in
one run eleven jobs failed in under a minute each, and every cause was in the job's setup (a vendor setup script
under strict shell mode, the team's own checks misreading `sacct` output, a library mismatch at link time); none was
in the model being tested.

Where the rest lives, so this skill does not repeat it: the active site's facts (launcher, environment lines, queue
lines, billing) are in its row of the site table, `HPC_SITES.md`, installed beside this file; the site skill that
turns them into a script is `cfd-hpc-site` for the CFD worker (`hpc-site-profile`, the ML and tuning agents');
installing packages is `environment`; an error inside the program is that program's triage skill (for OpenFOAM,
the worker's `cfd-error-triage`: a lead hands it to a worker as a triage task). The full problem table is
`references/problems.md`, beside this file.

## PREFLIGHT — before the first production job on a cluster
Once per run and site, by the role that submits the first job, and again when the recipe changes (a new module, a
new build, a new queue). Skip a step that your notes, the study record or a teammate's report already shows for this
site in this run. Each step is cheap; together they take minutes and catch most of what otherwise fails in the
queue.

1. **The site row.** Match the site (`hpc_user_info`: the scratch path, or `hostname`) to its row in `HPC_SITES.md`.
   No row: stop and ask. A value marked `must_verify`, or a row not yet verified: one probe for that value first
   (the table's rule 4).
2. **The queue and the budget.** For each kind of job (a test, a job under one node, full nodes, a training job),
   the queue is the one the task or the person names for it, else the default: the row's line where the row gives
   one, else the tool's (`HPC_SITES.md` rule 2). A row that forbids a queue change (`queues: none`, or its `never`
   lists the queue flag) keeps the tool's queue: a queue named for such a site is a question, never a line to add.
   On a row whose `queues` are `must_verify`, a named queue is used after one check (step 3). A queue costlier than
   the default (premium, for example) is used only when the task or the person names it.
   When the task names no queue, the lead, or the agent that owns the task, asks the person once, with the compute
   plan: the defaults and one or two alternatives, each with its charge and a rough wait (`sbatch --test-only
   <script>` estimates a start; `squeue` and `sinfo` show how full the queues are). For example: "tests on debug;
   production on regular, about 40 node-hours; premium would start sooner at twice the charge". Nothing waits on the
   answer longer than the tests take: they run on the default test queue meanwhile, and if no answer has come when
   they pass, production starts on the defaults; a later answer applies to the jobs not yet started (pending ones are
   moved, for example cancelled and resubmitted on the new queue). When the task names the queues, or says to proceed
   without approvals, nothing is asked or posted: record the queue plan in your notes and follow it (the task's
   queues, else the defaults). Ask again only when the charge or the deadline is at risk, or a new kind of job comes
   up (a GPU or a large-memory job), and never under proceed-without-approvals. A sub-agent takes the queue its brief
   names, else the default; only a queue the row forbids, or a costlier one its brief does not name, is a question
   for its lead (NEEDS_INFO).
3. **The live limits.** For the queue you will use, one `sacctmgr show qos <queue>
   format=Name,MaxWall,MaxTRESPU,MaxJobsPU,MaxSubmitPU` (or the site's equivalent), and your quota. The docs can be
   out of date; the scheduler is not. Each task of a job array counts as one job toward the per-user limits, so an
   array larger than a queue's submit limit is refused at submit.
4. **The environment, as the job will see it.** In a normal login shell (not `env -i`, which removes the `module`
   command on many sites), run the row's environment lines, then `command -v` each tool the job calls. In a job
   script that runs in strict mode (`set -eu`), load a vendor setup script (an OpenFOAM `etc/bashrc`, a conda
   `activate`) outside it, `set +eu; source <script>; set -eu`, and then check that it worked: many such scripts
   return non-zero harmlessly, and `set -e` turns that into a dead job.
5. **Your own checks, on real output.** A script of yours that parses `sacct`, `scontrol` or a log gets one run on
   real output, on the login node, before any job depends on it: a finished job of yours on this site
   (`sacct -u $USER -S now-7days`), else the tiny job of step 6. Formats differ by site and version: memory as `4G`,
   empty fields, local time instead of UTC, array IDs such as `123_4`, and steps under about 30 s with no memory
   sample.
6. **One tiny job with the proven recipe.** The smallest job that exercises the whole path (environment, launcher,
   one short step) on the test queue, built from the row's recipe or a script that already ran on this site. Change
   one thing at a time from a working script; a new wrapper written from scratch is where setup failures hide. For
   the CFD worker this job is the dry-run gate (`cfd-experiment` Step 3): one job, not two.

Record what each step showed (the command and the result) in your notes and your report, so the next job and the
next run start from known facts.

## TRIAGE — a job failed, ended early, or did not do what it should
1. **The scheduler's record:** `sacct -j <id> -P -o JobID,JobName,State,ExitCode,Elapsed,MaxRSS,NodeList,Reason`.
   The job's own line carries the state and the exit code (`code:signal`); its step lines (`.batch`, `.0`) carry
   `MaxRSS`, so leave out `-X` here. Read `State` first: a step killed by a signal often shows `0:9` or `0:15`, and a
   timed-out job's own line `0:0`.
2. **The job's own output:** the last lines of `.out` and `.err`. The last line printed shows where it stopped; a
   script that prints a marker before and after each stage (`BEGIN load`, `OK load`) makes this exact.
3. **Classify** with the table below (the full one: `references/problems.md`) and run its one check.
4. **Fix the one element** and test it with the smallest job that shows the failure, not the full job. A job that
   ended `COMPLETED` gets checked too: count its outputs against what it should have produced.
5. **When to stop.** When the same failure survives two fixes, stop: write down what you tried and what each
   showed, and ask (a sub-agent: NEEDS_INFO to its lead; a lead: the person). A job that never reached its program
   is a setup problem, not a failed case: for the CFD worker, no FoamAgent consult, no repair record and no `failed`
   status; `cfd-error-triage` and its repair budget are for errors inside the solver. Never resubmit an unchanged
   job, with one exception: a job ended by `NODE_FAIL` or `PREEMPTED` (the hardware or the queue, not your inputs)
   is resubmitted unchanged once.

| Symptom | Usually | One check |
|---|---|---|
| Fails within seconds, before the program's output | a setup script under strict mode; modules or environment not loaded; a wrong path or permission; a check of your own rejecting a valid run | the last lines of `.err`; run the setup part on the login node |
| Exit 127 or 126 | command not found, or not executable | `command -v` and `ls -l` in the job's environment |
| `OUT_OF_MEMORY` (a shell sees 137) | too little memory per node or rank | `MaxRSS` on the step lines (sampled: a short step may show 0) and the OOM line in `.err` |
| `TIMEOUT` (a shell sees 143) | the wall time too short, or a hang | elapsed time against the limit; the time of the last log line |
| `NODE_FAIL`, `PREEMPTED` | hardware, or a preemptible queue | the `sacct` state; resubmit unchanged once (step 5), report it if it repeats |
| Pending for long | a full queue, a limit, maintenance, the allocation used up | `squeue -j <id> -o %r`, `sinfo`, `scontrol show res` |
| `cannot open shared object`, undefined symbol | a module or build mismatch | `ldd <binary>` on the login node |
| `COMPLETED`, results missing or partial | a wrong directory, a partial run, unflushed output | count the expected outputs |
| Works on the login node, fails in the job | login shell vs batch shell, `--export`, a conda base environment | print `env` and `module list` inside the job |
| The submit call timed out | the job may exist anyway | `squeue -u $USER` before submitting again |

## Sharing the cluster
Other people's work runs on the same machine; keep your footprint small and predictable.
- Login nodes take light work only (skill `environment`, "On a cluster").
- Check a job every few minutes, not in a tight loop on `squeue` or `sacct`; one bounded wait beats many calls.
- Many small cases go into one job array or are packed per node, not hundreds of separate jobs.
- Stay inside the per-user limits and the task's cap. Remove only your own temporary files, never a case, a result
  or anything the study record or a gate points to.
- Never print or write a key or a token into a script, a log or a report.

## What to ask a person
Only what a probe cannot settle: an expired credential (for example an SFAPI key, or MFA), the account when neither
the task nor `hpc_user_info` gives one (or the two disagree), the queue plan when the task names no queue (once,
with the compute plan), a quota increase, a `must_verify` value no probe shows, and a failure that survived two
fixes. Ask with the evidence: the job id, its state, the last log lines and what you tried.

## Report back what you learned
A fact you verified about the site (a limit, a module that works, a format quirk) goes into your notes and your
report (the ML and tuning agents: their handoff too), with the command that showed it. The manifest's
`plan.environment` is written by the manifest's owner: the architect for a CFD study, the ML or tuning agent for its
own (skill `hpc-site-profile`). The people who maintain the site table add the fact there.
