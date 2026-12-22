---
name: judge-recheck
description: >
  Use this when you are the task judge and must establish a result yourself: recompute a number from the raw
  outputs, re-run the team's own check or the official scorer on a copy, or test an output against what the task
  requires, in your own space and within the request's caps.
triggers: ["/judge-recheck", "re-check a result", "recompute", "independent check"]
version: 1.2.0
---
# judge-recheck — establish it yourself

A comparison you execute beats a judgment you read: a reader accepts a plausible result, a recomputation does not.
A final review re-checks at least one key result; start with the claim the task's conclusion rests on.

## Kinds of re-check, strongest first

1. **Recompute** a reported number from the raw outputs it came from: a metric from the saved predictions and the
   reference, an average from the per-case values, an error from the two fields. Write a short script of your own.
   Do not re-run the agent's analysis script unless you have read it line by line: the same code repeats the same
   mistake.
2. **Re-run the official scorer**, when the task names one (a benchmark's or challenge's evaluation script), on the
   delivered predictions: it defines the metric the task is judged by.
3. **Test against the requirement.** Work out from the task what must exist and what its values must satisfy (shape,
   format, ranges, a stated tolerance), then test the delivered output against that. This catches missing work,
   which reading the agent's changes cannot: an omission leaves nothing wrong to read.
4. **Walk one item through by hand**: take one input (one case, one sample) through the agent's pipeline yourself and
   check that the reported number follows.
5. **Re-run the team's own check** on a copy (skill `judge-record-map` §4). It is the cheapest and the weakest: the
   agent ran the same check and worked to pass it. A check that ran before the agent's last change, or never ran,
   proves nothing about what was delivered.

For claims that rest on a comparison, a spread or a resolution, use skill `judge-quantitative` as well.

## Where and how

- **In your sandbox** by default: copy what you need (`git show`, `hpc_hpc_download_file`), and keep your scripts and
  their outputs under your own review folder (`checks/`, skill `judge-verdict`); they go into your pull request.
  Missing a package: install it in your sandbox only (skill `environment`), never on the cluster.
- **On the cluster** only when the request's compute cap covers it: one small job, in your own scratch folder
  (for example `<the cluster's scratch space>/task_judge/review-<your review issue number>/`), never in the judged
  study: write its script there (`hpc_hpc_upload_file`), submit it with `hpc_slurm_submit` and record the job id. A
  team check on a case copy there: skill `judge-record-map`, references/cfd.md "Team checks".
- **Never modify a judged file**, not even to make a check run. If the check cannot run without a change, that is a
  finding.

## Reading the result

- **Match**: the basis of what you tested (the requirement, or a finding) is `re-run`; quote both numbers.
- **Mismatch**: find out which side is wrong before writing it up, your script or theirs; re-derive by a second route
  if it is cheap. A confirmed mismatch on a key result is a FAIL candidate.
- **Could not run**: say why (raw outputs missing, environment missing, cap too small) and fall back to `record`
  evidence with lower confidence.
- **Record each re-check** in `rechecks` (skill `judge-verdict`): what you re-ran, the `requirement` it tests (its
  id), the result and its evidence. A final review re-checks at least one key requirement, or records why none could
  run.
