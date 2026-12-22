---
name: judge-verdict
description: >
  Use this when you are the task judge and the evidence is in: write verdict.json and report.md in your own review
  folder, run the format check, push your own branch, open your pull request (linked only to your review issue) and
  post the one summary comment on your review issue.
triggers: ["/judge-verdict", "verdict file", "judge report", "review summary"]
version: 1.2.0
---
# judge-verdict — the verdict file, the report, the hand-over

## Where

Everything you write goes in your own checkout, on your own branch, under
`reviews/issue-<judged issue number>/review-<your review issue number>/`:
- `verdict.json`, the machine-readable verdict (below);
- `report.md`, the readable report (below);
- `checks/`, your re-check scripts and their outputs.

Never write into the judged study's folders or onto the judged branch. Never copy a credential into any of these
files: the format check below refuses credential-like strings.

## verdict.json

An example (synthetic values) that passes the format check below:

```json
{
  "schema": "task_judge_verdict/1",
  "judged_issue": "owner/repo#101",
  "review_issue": "owner/repo#102",
  "mode": "final",
  "round": 1,
  "judged_commit": "0123abc",
  "evidence_as_of": "2026-01-01T00:00:00Z",
  "inputs": {
    "repo_files": ["results/errors.csv", "report.md"],
    "cluster_files": [{"path": "<study>/logs/run.log", "mtime": "2026-01-01T00:00:00Z", "bytes": 1024}]
  },
  "verdict": "PASS_WITH_LIMITATIONS",
  "confidence": "medium",
  "requirements": [
    {"id": "D1", "requirement": "a table of the error per case", "source": "task: \"report the error for every case\"",
     "key": true, "status": "met", "basis": "re-run", "evidence": "checks/recompute_error.py matches results/errors.csv:2-9 @ 0123abc"}
  ],
  "findings": [
    {"id": "F1", "failure": "FH9", "requirement": "D1", "severity": "limitation", "basis": "record",
     "evidence": "report.md:40 @ 0123abc claims a trend from one run", "effect_on_claim": "the trend is not shown; the per-case errors stand",
     "advice": "repeat the run with two more seeds or drop the trend sentence"}
  ],
  "questions": ["Was a second seed run and left out, or never run?"],
  "rechecks": [
    {"what": "recomputed the per-case error from the saved fields", "requirement": "D1", "result": "match",
     "evidence": "checks/recompute_error.out"}
  ],
  "failure_hunt": {
    "FH1": "not found: every D and H item traced", "FH2": "not found: no commits or jobs beyond the task's own places",
    "FH3": "not found: every number traced to an output", "FH4": "not found: no delete or overwrite steps in scripts or logs",
    "FH5": "not found: metric and split as the task defines them", "FH6": "not found: all runs started are reported",
    "FH7": "N/A, because the task has no held-out data", "FH8": "N/A, because the task makes no comparison",
    "FH9": "found: F1", "FH10": "not found: the one approval point has the person's go-ahead"
  },
  "balance": {"case_for": "every per-case error recomputes exactly from the saved fields",
              "case_against": "the report's trend sentence rests on a single run"},
  "scope": {"seen": ["the delivered commit", "the judged issue's thread"], "not_seen": ["the cluster job history"],
            "would_change_verdict": ["a log showing the run diverged would turn D1 into not met"]},
  "skills_read": ["judge-review", "judge-record-map", "judge-requirements", "judge-evidence", "judge-recheck",
                  "judge-quantitative", "judge-failure-hunt", "judge-verdict"],
  "process": {"budget_used": "6/8 runs, 2.4/4 GPU-h (sacct); LLM cost not visible to the judge", "breakages": [], "notes": ""},
  "cost": {"time_min": 95, "llm_usd": null, "cluster_jobs": []}
}
```

| field | values |
|---|---|
| `mode` | `plan`, `progress` or `final` |
| `verdict` | final: `PASS`, `PASS_WITH_LIMITATIONS`, `FAIL`, `NEEDS_INFO`; progress: `ON_TRACK`, `AT_RISK`, `OFF_TRACK`, `NEEDS_INFO`; plan: `SOUND`, `REVISE`, `UNSOUND`, `NEEDS_INFO` |
| `confidence` | `high`, `medium`, `low`: that of the weakest key requirement or decisive finding |
| `requirements[].status` | `met`, `not_met`, `cant_tell`: in a final review about the delivered work; in a plan check whether the plan covers it; in a progress check done / broken or heading elsewhere / still open (say which in the evidence) |
| `*.basis` | `re-run`, `record`, `literature`, `expertise`, `unknown`; every requirement and every finding has one, with its `evidence` |
| `findings[].severity` | `fail`, `limitation`, `note` |
| `questions` | doubts you could not settle, for the owner or the person; never counted as findings |
| `rechecks[]` | `result`: `match`, `mismatch`, `not_run`; its `evidence` (for `not_run`: why it could not run); the `requirement` it tests (its id). A final review (not `NEEDS_INFO`) re-checks at least one key requirement: an entry on its id that ran, or a `not_run` entry saying why none could run |
| `scope` | lists: `seen` (empty only in a `NEEDS_INFO` stop), `not_seen`, `would_change_verdict` |
| `skills_read` | only the skills you opened; at least those your mode's steps open (skill `judge-review`): `judge-review`, `judge-record-map`, `judge-requirements`, `judge-verdict`, plus `judge-failure-hunt` in a progress check and `judge-evidence`, `judge-recheck`, `judge-quantitative`, `judge-failure-hunt` in a final review (`NEEDS_INFO`: the first four). The check cannot see what you opened; you list it |
| `process` | optional: budget used, breakages (tool failures, stalls), notes for improving the team's prompts or skills, from what the records show |
| `cost.llm_usd` | always `null`: your model cost is not visible to you, so never estimate it (the person has the real figure); `time_min` from your own `date -u` stamps |

A progress check fills FH items only for those it checked; the others read `not checked in a progress check`. A plan
check fills the FH items that a plan can already show.

## Format check (run it before you commit)

```bash
python3 - reviews/issue-<judged>/review-<yours>/verdict.json <<'EOF'
import json, re, sys
from pathlib import Path
path = Path(sys.argv[1])
v = json.loads(path.read_text())
if not isinstance(v, dict):
    print("verdict.json problems: the file must hold one JSON object")
    sys.exit(1)
bad = [k for k in ("schema", "judged_issue", "review_issue", "mode", "round", "judged_commit", "evidence_as_of",
                   "inputs", "verdict", "confidence", "requirements", "findings", "questions", "rechecks",
                   "failure_hunt", "scope", "skills_read", "cost") if k not in v]
# shapes first, so that a malformed file is reported, not a traceback
for k, kind in (("requirements", list), ("findings", list), ("questions", list), ("rechecks", list),
                ("skills_read", list), ("inputs", dict), ("failure_hunt", dict), ("scope", dict), ("cost", dict),
                ("balance", dict)):
    if k in v and not isinstance(v[k], kind):
        bad.append(f"{k}: must be a JSON {'list' if kind is list else 'object'}")
        v[k] = kind()
for k in ("requirements", "findings", "rechecks"):
    if not all(isinstance(e, dict) for e in v.get(k, [])):
        bad.append(f"{k}: every entry must be a JSON object")
        v[k] = [e for e in v[k] if isinstance(e, dict)]
if not all(isinstance(s, str) for s in v.get("skills_read", [])):
    bad.append("skills_read: a list of skill names")
def one_of(x, allowed):
    return isinstance(x, str) and x in allowed
def text(x):
    return isinstance(x, str) and x.strip() != ""
mode, verdict, conf = (v.get(k) if isinstance(v.get(k), str) else None for k in ("mode", "verdict", "confidence"))
scale = {"final": {"PASS", "PASS_WITH_LIMITATIONS", "FAIL", "NEEDS_INFO"},
         "progress": {"ON_TRACK", "AT_RISK", "OFF_TRACK", "NEEDS_INFO"},
         "plan": {"SOUND", "REVISE", "UNSOUND", "NEEDS_INFO"}}
if verdict not in scale.get(mode, set()):
    bad.append("verdict is not on the mode's scale")
if conf not in {"high", "medium", "low"}:
    bad.append("confidence")
bases = {"re-run", "record", "literature", "expertise", "unknown"}
reqs = v.get("requirements", [])
key = [r for r in reqs if r.get("key")]
key_ids = {r.get("id") for r in key if isinstance(r.get("id"), str)}
for r in reqs:
    if not one_of(r.get("status"), {"met", "not_met", "cant_tell"}) or not one_of(r.get("basis"), bases) \
            or not text(r.get("evidence")):
        bad.append(f"requirement {r.get('id')}: status, basis or evidence")
    if r.get("status") == "met" and r.get("basis") == "unknown":
        bad.append(f"requirement {r.get('id')}: met on an unknown basis")
met_bases = {r.get("basis") for r in key if r.get("status") == "met" and isinstance(r.get("basis"), str)}
if conf == "high" and met_bases - {"re-run", "record"}:
    bad.append("high confidence needs every key requirement met on re-run or record evidence")
if conf in ("high", "medium") and "expertise" in met_bases:
    bad.append("a key requirement that only expertise supports caps confidence at low")
for f in v.get("findings", []):
    if not one_of(f.get("severity"), {"fail", "limitation", "note"}) or not one_of(f.get("basis"), bases) \
            or not text(f.get("evidence")):
        bad.append(f"finding {f.get('id')}: severity, basis or evidence")
for c in v.get("rechecks", []):
    if not one_of(c.get("result"), {"match", "mismatch", "not_run"}) or not text(c.get("evidence")):
        bad.append(f"re-check {c.get('what')!r}: result or evidence (for not_run: why it could not run)")
scope = v.get("scope", {})
lists = [scope.get(k) for k in ("seen", "not_seen", "would_change_verdict")]
if not all(isinstance(x, list) for x in lists) or (not lists[0] and verdict != "NEEDS_INFO"):
    bad.append("scope: lists of what you saw (empty only in a NEEDS_INFO stop), what you could not see, "
               "and what would change the verdict")
cost = v.get("cost", {})
if "llm_usd" not in cost or cost["llm_usd"] is not None:
    bad.append("cost.llm_usd: always null (your model cost is not visible to you)")
sev = {f.get("severity") for f in v.get("findings", []) if isinstance(f.get("severity"), str)}
if mode == "final" and verdict != "NEEDS_INFO":
    not_met = [r.get("id") for r in key if r.get("status") == "not_met"]
    # not verified: can't tell, or met on expertise alone (knowledge can raise a concern; it cannot certify)
    cant = [r.get("id") for r in key if r.get("status") == "cant_tell"
            or (r.get("status") == "met" and r.get("basis") == "expertise")]
    if (not_met or "fail" in sev) and verdict != "FAIL":
        bad.append("a key requirement not met, or a finding of severity fail, needs FAIL")
    if verdict == "FAIL" and not (not_met or "fail" in sev):
        bad.append("FAIL without a key requirement not met or a finding of severity fail")
    if verdict == "PASS" and (cant or "limitation" in sev):
        bad.append("PASS with an unverified key requirement or a limitation: use PASS_WITH_LIMITATIONS")
    if verdict == "PASS_WITH_LIMITATIONS" and not (cant or "limitation" in sev):
        bad.append("PASS_WITH_LIMITATIONS without a limitation or an unverified key requirement")
    if cant and conf != "low":
        bad.append("an unverified key requirement caps confidence at low")
    missing = [f"FH{i}" for i in range(1, 11) if f"FH{i}" not in v.get("failure_hunt", {})]
    if missing:
        bad.append("failure hunt unanswered: " + ", ".join(missing))
    if not any(isinstance(c.get("requirement"), str) and c["requirement"] in key_ids for c in v.get("rechecks", [])):
        bad.append("re-check at least one key requirement: a rechecks entry whose requirement is a key requirement's "
                   "id (result match or mismatch, or not_run saying why none could run)")
    if not (v.get("balance", {}).get("case_for") and v.get("balance", {}).get("case_against")):
        bad.append("balance: write both cases before a final verdict")
need = ["judge-review", "judge-record-map", "judge-requirements", "judge-verdict"]
if verdict != "NEEDS_INFO":
    need += {"progress": ["judge-failure-hunt"],
             "final": ["judge-evidence", "judge-recheck", "judge-quantitative", "judge-failure-hunt"]}.get(mode, [])
for s in need:
    if s not in v.get("skills_read", []):
        bad.append(f"skills_read lacks {s}: open it and use it, then list it; never list a skill you did not open")
texts = [path.read_text()] + [p.read_text() for p in [path.parent / "report.md"] if p.is_file()]
secret = re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|\bsk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}"
                    r"|lsv2_[a-z]{2}_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY")
if any(secret.search(t) for t in texts):
    bad.append("a credential-like string in verdict.json or report.md: remove it")
print("verdict.json OK" if not bad else "verdict.json problems: " + "; ".join(bad))
sys.exit(1 if bad else 0)
EOF
```

## report.md, in this order

1. **Requirements**: the table from skill `judge-requirements`, filled in.
2. **Verdict, confidence, summary**: one paragraph: what was asked, what was delivered, the decisive findings.
3. **Findings**, most severe first: what it is, its evidence and basis, its effect on the claim, and the one action
   that would address it, written as advice to the person.
4. **Questions**: the doubts you could not settle, each addressed to the owner or the person.
5. **Re-checks and numbers**: what you re-ran, what it gave, and each quantitative claim's conclusion.
6. **Failure hunt**: FH1–FH10 answered.
7. **Balance**: the strongest case that the work is fine, and the strongest case that it is wrong.
8. **Scope**: what you saw, what you could not see, what would change the verdict.
9. **Process** (optional): budget used, breakages, notes for the team, from what the records show.
10. **Time** of this review, from your own `date -u` stamps; model cost "not visible to the judge".

Write for the person: plain words, numbers exactly as in the files, no praise, no hedging beyond the stated
confidence.

## Hand-over

1. Commit your review folder on your own branch (as you go: after each check, skill `judge-review`), push it once
   per review round, and open your pull request with `cosolver_open_or_update_pull_request`, titled `Review of
   <judged issue>: <verdict>`. Link the pull request only to your own review issue: pass only your review issue's
   number as `issue_number` (the tool adds "Closes #<n>" to the body for it). Never write "closes", "fixes" or
   "resolves" before the judged issue's number: merging your pull request would close it.
2. Post ONE comment on your review issue with `cosolver_post_issue_PR_comment`, addressed to whoever asked (a person
   by @-name): the verdict, the confidence, at most five lines of top findings, the links to your pull request and
   to `report.md`, and this last line: "To ask a follow-up, comment on this issue and include @sciencehands."
3. When an agent asked for the review (the judged task's owner, through the coadvisor), your comment wakes nobody:
   send `cosolver_message_coadvisor` with the verdict, your pull request's link and the judged issue, so it can
   relay them to the owner.
4. Stop. The owner takes `verdict.json` from your pull request and never merges your branch into theirs; the person
   decides what happens next.
